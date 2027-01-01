"""#200 Deployment compatibility, permission boundaries and the real member workspace."""
import argparse
import json
from pathlib import Path
import ssl
import subprocess as sp
import tempfile

from public_directory_test import compose, env, files, project_api, root


# A tag can be reassigned between staging and review. Use the local 28b67fb image by ID.
REVIEW_BASE = 'sha256:6445f848c89243d206a40978ce995ab9eff6048850083231345785dd7823268b'


def exercise(folder, legacy, ui):
    compose('build', 'silverhamu', 'web')

    def connect():
        port = compose('port', 'silverhamu', '8443').rsplit(':', 1)[1]
        tls = ssl.create_default_context(cadata=compose('exec', '-T', 'web', 'cat', '/vault/server.pem'))
        return port, *project_api(compose, port, tls)

    old = None
    if legacy:
        sp.run(['docker', 'image', 'inspect', legacy], stdout=sp.DEVNULL, check=True)
        spec = folder / 'old.yaml'
        spec.write_text('services:\n  web:\n    build: !reset null\n    image: ' + json.dumps(legacy) + '\n')
        files.extend(['-f', str(spec)])
        compose('up', '--no-build', '--pull', 'never', '--wait', 'web')
        _, key, call = connect()
        owner = key('owner')
        old = '/' + call(owner, '', 'POST', dict(name='Earlier workspace'))['id']
        assert 'workspaceDisplay' not in call(owner)['projects'][0]
        del files[-2:]
    compose('up', '--no-build', '--wait', 'web')
    port, key, call = connect()
    if not old:
        owner = key('owner')
    keys = dict(owner=owner, reader=key('reader'), auditor=key('auditor'), admin=key('admin', 'create-admin'),
                manager=key('manager'), invited=key('invited'), foreign=key('foreign'))
    first, second = ['/' + call(owner, '', 'POST', dict(name=name))['id'] for name in ('Notes', 'Independent')]
    path = first + '/workspace-display'

    def view(user, project):
        return next(row for row in call(keys[user])['projects'] if row['id'] == project[1:])['workspaceDisplay']

    initial = dict(revision=0, level=0, extras=[])
    assert view('owner', first) == call(owner, path) == view('owner', second) == initial
    if old:
        assert view('owner', old) == dict(initial, level=3)
        print('PASS G1 project created on the previous Web release remains fully visible')
    print('PASS G1 new projects default to light')
    groups = [[], ['verification', 'replay'], ['documents', 'decisions', 'records', 'pulls', 'operations', 'tools'],
              ['charter', 'chamber', 'audit', 'cloud']]
    assert call(owner)['displayLevels'] == groups

    def member(name, roles, accept=True):
        rev = call(owner, first + '/members')['revision']
        call(owner, first + '/members/' + name, 'PUT', dict(revision=rev, roles=roles, sensitive=[]), 204)
        if accept:
            call(keys[name], first + '/accept?revision=' + str(rev + 1), 'POST', expect=204)

    member('reader', ['read'])
    member('auditor', ['audit'])
    member('manager', ['manage'])
    member('invited', ['read'], False)
    before = call(owner, first + '/members')
    issue = call(owner, first + '/issues', 'POST', dict(fields=dict(title='Visible work', body='Unchanged body')))
    issue_path = first + '/issues/' + issue['id']
    original = call(owner, issue_path)['item']
    flow = call(owner, first + '/issue-flow')
    pending = call(owner, first + '/issues', 'POST', dict(fields=dict(title='Needs a review')))
    pending_path = first + '/issues/' + pending['id']
    for rev, step in enumerate(['start', 'review'], 1):
        call(owner, pending_path + '/transition', 'POST', dict(revision=rev, action=step))

    def review_access():
        return [call(keys[name], pending_path + '/rechecks') for name in ('owner', 'reader')]

    review = review_access()
    assert all(item['eligible'] and item['total'] == 0 for item in review)
    assert review[0]['canRequest'] and not review[1]['canRequest']
    for name, status in [('reader', 403), ('auditor', 403), ('invited', 404), ('foreign', 404), ('admin', 404)]:
        call(keys[name], path, expect=200 if status == 403 else 404)
        call(keys[name], path, 'PUT', dict(initial, level=3), status)
    call(None, path, 'PUT', initial, 401)
    assert view('invited', first) is None
    assert view('owner', first) == initial
    print('PASS G3 membership, invitation, administrator and role boundaries')
    for invalid in [dict(level=-1), dict(level=4), dict(level=None), dict(revision=-1), dict(revision=None),
                    dict(extras=None), dict(extras=['unknown']), dict(extras=[None]), dict(level=1, extras=['replay']),
                    dict(extras=['cloud', 'cloud']), dict(level=3, extras=['documents']), dict(roles=['manage'])]:
        call(owner, path, 'PUT', initial | invalid, 400)
    for field in initial:
        call(owner, path, 'PUT', {k:v for k,v in initial.items() if k != field}, 400)
    actual = initial
    for level in (3, 1, 2, 0):
        extras = sum(groups[level + 1:], [])
        request = dict(revision=actual['revision'], level=level, extras=extras[::-1])
        actual = call(keys['manager'], path, 'PUT', request)
        assert actual == dict(revision=request['revision'] + 1, level=level, extras=extras)
        assert call(owner, path, 'PUT', actual) == view('reader', first) == actual
        call(owner, path, 'PUT', request, 409)
        assert view('owner', second) == initial
        assert review_access() == review
    print('PASS G3 owner and reader review conditions unchanged on all four levels')
    print('PASS G2 four levels, every additional feature, malformed settings and stale edits')
    assert call(owner, first + '/members') == before
    assert call(owner, issue_path)['item'] == original and call(owner, first + '/issue-flow') == flow
    events = [row['entry'] for row in call(keys['auditor'], first + '/journal')['rows']
              if row['entry']['action'] == 'project.display']
    assert len(events) == 4 and all(e['name'] == 'manager' for e in events)
    call(keys['invited'], first + '/accept?revision=' + str(before['revision']), 'POST', expect=204)
    member('manager', ['read'], False)
    call(keys['manager'], path, 'PUT', dict(actual, extras=[]), 403)
    assert call(owner, path) == actual
    print('PASS G3 changes logged once, prior invitation valid, issue and workflow untouched, revoked manager denied')
    saved = call(owner, path, 'PUT', dict(actual, extras=['documents']))
    compose('restart', 'web')
    compose('up', '--no-build', '--wait', 'web')
    port, key, call = connect()
    assert view('reader', first) == saved and view('owner', second) == initial
    if old:
        assert view('owner', old)['level'] == 3
    print('PASS G4 shared setting persisted after restart, other projects unchanged')
    if ui:
        call(owner, second + '/documents', 'POST', dict(origin='basic', latest=0, reason='Synthetic proposal',
             changes=[dict(kind='basic', body='# Test proposal')]))
        assert call(owner, second + '/documents/notifications')['task']['number'] == 1
        sp.run(['node', str(root / 'ops/workspace_display_ux.cjs')], cwd=root, env=env, check=True, timeout=220,
               input=json.dumps(dict(url='https://127.0.0.1:' + port, first=first, second=second, old=old,
                                     keys=keys, issue=issue['number'], pending=pending['number'])), text=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--legacy-image', help='Trusted local pre-feature Web image for upgrade coverage')
    cli.add_argument('--api-only', action='store_true')
    args = cli.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        try:
            exercise(Path(tmp), args.legacy_image, not args.api_only)
        finally:
            del files[2:]
            compose('down', '-v', '--rmi', 'local')
