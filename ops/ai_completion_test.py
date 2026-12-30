"""#187. Verify progress and workflow settings through a disposable HTTPS workspace."""
from concurrent.futures import ThreadPoolExecutor
import json
import re
from urllib.request import Request, urlopen
from pathlib import Path
import ssl
import subprocess as sp
import sys
import tempfile

from public_directory_test import compose, files, env, project_api, root

BUILDER = 'demiglace-builder'
PMO = 'demiglace-pmo'
STEP = 's000000000187'
END = 's000000000188'


def route(source='working', target='review', **extra):
    return {'from': source, 'to': target, **extra}


def settings(flow, *routes):
    return dict(flow, aiCompletion=dict(revision=flow.get('aiCompletion', {}).get('revision', 0),
                                        routes=list(routes)))


def exercise(folder):
    compose('up', '--build', '--wait', 'web')
    port = compose('port', 'silverhamu', '8443').rsplit(':', 1)[1]
    tls = ssl.create_default_context(cadata=compose('exec', '-T', 'web', 'cat', '/vault/server.pem'))
    key, call = project_api(compose, port, tls)
    owner, reader, po, auditor = key('owner'), key('observer'), key('project-po'), key('log-reader')

    def create_project(name):
        return '/' + call(owner, '', 'POST', dict(name=name))['id']

    base, other = create_project('Automation'), create_project('Manual')
    override = folder / 'override.json'
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(
        DG_PUBLIC_DOGFOODING_PROJECT=base[1:]))))), encoding='utf8')
    files.extend(['-f', str(override)])
    compose('up', '--no-build', '--no-deps', '--wait', 'web')

    def api(path, method='GET', body=None, expect=200, user=owner, project=base):
        return call(user, project + '/' + path, method, body, expect)

    def invite(name, token, roles):
        rev = api('members')['revision']
        api('members/' + name, 'PUT', dict(roles=roles, revision=rev, sensitive=[]), 204)
        api('accept?revision=' + str(rev + 1), 'POST', None, 204, token)

    invite('observer', reader, ['read'])
    invite('project-po', po, ['manage', 'po', 'read', 'write', 'approve'])
    invite('log-reader', auditor, ['audit'])
    uid = api('issues')['viewer']

    def agent(name, remove=False, project=base):
        revision = api('issue-agents', project=project)['revision']
        api('issue-agents', 'PUT', dict(revision=revision, owner=uid, name=name, permissions=[],
                                       remove=remove), project=project)

    agent(BUILDER)
    agent(PMO)
    agent(BUILDER, project=other)

    def create(name, assignee=BUILDER, hours=2, project=base, kind='task'):
        fields = dict(title=name, type=kind, remainingHours=hours)
        if assignee:
            fields.update(assignee=uid, agentName=None if assignee == 'person' else assignee)
        return api('issues', 'POST', dict(fields=fields,
                   handoffRevision=api('assignee-flow', project=project)['current']['revision']), project=project)

    def path(item, tail=''):
        return 'issues/' + item['id'] + tail

    def move(item, action='start', project=base, **kwargs):
        return api(path(item, '/transition'), 'POST',
                   dict(revision=item['revision'], action=action, reason='Synthetic',
                        flowRevision=api('issue-flow', project=project)['revision']), project=project, **kwargs)

    def report(item, hours=0, text='Internal progress 187', expect=200, project=base, user=owner, **extra):
        return api(path(item, '/progress'), 'POST', dict(revision=item['revision'], text=text,
                                                       remainingHours=hours, **extra), expect, user, project)

    def flow():
        return api('issue-flow')

    def save(value, status=200, user=owner):
        return api('issue-flow', 'PUT', value, status, user)

    # G1. Changing only the automation rules must not expire public content or handoffs.
    prior = report(move(create('Finished before enabling')))
    assert prior['state'] == 'working' and prior['fields']['remainingHours'] == 0
    guest = api('guest', user=po)
    item = dict(id=prior['id'], revision=prior['revision'], listed=True, body=False,
                history=True, comments=[], ai=False)
    preview = api('guest/preview', 'POST', dict(revision=guest['revision'], publishers=[], items=[item]), user=po)
    api('guest/publish', 'POST', dict(revision=guest['revision'], preview=preview['id']), user=po)
    def public_ticket():
        with urlopen('https://127.0.0.1:' + port + '/public/dogfooding', context=tls, timeout=15) as response:
            raw = re.search(r'<script id="guest-data" type="application/json">([^<]*)</script>',
                            response.read().decode('utf8'))[1]
        assert all(term not in raw for term in ['Internal progress', 'This note must remain internal',
                                                 'aiCompletion', uid, prior['id']])
        ticket, = json.loads(raw)['items']
        return ticket

    original = public_ticket()
    snapshot = api('guest', user=po)
    assert snapshot['mode'] == 'live'
    handoff = api('assignee-flow')
    def who(name):
        return f'ai:{uid}:{name}'

    edges = [route('', who(BUILDER), type='feature', state='open'),
             route(who(BUILDER), who(PMO), type='feature', state='working')]
    policy = dict(revision=0, flowRevision=handoff['flowRevision'], directory=handoff['directory'],
                  edges=edges, reviewHandoff=True, startReview=True)
    api('assignee-flow', 'PUT', policy)
    initial = flow()
    assert 'aiCompletion' not in initial
    save(settings(initial, route()), 403, reader)
    for invalid in [[route(), route()], [route('review', 'done')], [route('review', 'working')],
                    [route('done', 'working')], [route('working', 'working')], [route('open', 'review')],
                    [route('unknown', 'review')], [None], [dict()]]:
        save(settings(initial, *invalid), 400)
    enabled = save(settings(initial, route()))
    assert enabled == dict(initial, aiCompletion=dict(revision=1, routes=[route()]))
    assert flow() == enabled and api('guest', user=po) == snapshot
    assert not api('assignee-flow')['stale'] and public_ticket() == original
    assert api(path(prior))['item'] == prior
    save(initial, 409)
    save(settings(initial), 409)
    assert flow() == enabled
    print('PASS G1 initial off, only managers, single valid edge, no backfill or invalidated publication or handoff')

    # G2. Only a new, explicit zero-hour progress report counts.
    for name in [None, 'person', PMO]:
        unchanged = report(move(create('Not an active implementer ' + str(name), name)))
        assert unchanged['state'] == 'working' and unchanged['fields']['remainingHours'] == 0
    zero = create('Opened with no work remaining', hours=0)
    assert zero['state'] == 'open'
    zero = move(zero)
    zero = api(path(zero), 'PUT', dict(revision=zero['revision'], fields=dict(zero['fields'], remainingHours=0)))
    api(path(zero, '/comments'), 'POST', dict(text='Completed. 0 hours remaining.'))
    assert api(path(zero))['item']['state'] == 'working'
    for hours in [None, -0.01, 0.001, 100000.01]:
        report(zero, hours, expect=400)
    report(zero, text=' ', expect=400)
    report(zero, user=reader, expect=403)
    report(zero, flowRevision=1, expect=409)
    report(zero, aiCompletionRevision=0, expect=409)
    assert api(path(zero))['item'] == zero and len(api(path(zero))['entries']) == 1
    for hours in [100000, 0.01]:
        zero = report(zero, hours)
        assert zero['state'] == 'working' and zero['fields']['remainingHours'] == hours
    manual = move(create('Other project', project=other), project=other)
    assert report(manual, project=other)['state'] == 'working'
    report(manual, project=base, expect=404)
    public = report(prior, text='This note must remain internal')
    assert public['state'] == 'review'
    assert api('guest', user=po)['mode'] == 'live'
    ticket = public_ticket()
    assert ticket['state'] == 'review' and ticket['events'][:-1] == original['events']
    assert ticket['events'][-1]['kind'] == 'step'
    print('PASS G2 zero boundary, ordinary edits, comments, humans, unassigned, PMO and separate projects')

    # G2. A dispatcher's initial plan is not a progress report, even when the estimate was zero.
    dispatch = dict(owner=uid, name='worker')
    directory = api('issue-agents', project=other)['revision']
    api('issue-agents', 'PUT', dict(dispatch, revision=directory, permissions=['dispatch']), project=other)
    api('assignment-routes', 'PUT', dict(revision=0, directory=directory + 1, targets=dict(task=dispatch)),
        project=other)
    api('issue-flow', 'PUT', settings(api('issue-flow', project=other), route()), project=other)
    token = api('clients', 'POST', dict(name='worker', agentName='worker', scopes=['dispatch'], minutes=10),
                project=other)['token']

    def job(action, body):
        req = Request(f'https://127.0.0.1:{port}/api/integration/assignment/{action}', json.dumps(body).encode(),
                      {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        with urlopen(req, timeout=12, context=tls) as response:
            return json.load(response)

    draft = create('Initial plan', 'worker', hours=0, project=other)
    claim = job('claim', {})
    assert claim['available'] and claim['issue'] == draft['id']
    started = api(path(draft), project=other)['item']
    report(started, expect=409, project=other)
    job('report', dict(issue=draft['id'], requestId=claim['requestId'], report='First check the reproduction.'))
    assert api(path(draft), project=other)['item'] == started and started['state'] == 'working'
    assert report(started, project=other)['state'] == 'review'
    print('PASS G2 active job protected, initial plan never advances, explicit zero advances')

    # G3. Neither the stop switch nor the first-tag prerequisite can be bypassed.
    api('automation', 'POST', dict(revision=0, action='stop'))
    held = report(move(create('Paused')))
    api('automation', 'POST', dict(revision=1, action='resume'))
    assert api(path(held))['item']['state'] == 'working'

    def tags(active):
        current = api('tags/triage')
        api('tags/triage', 'PUT', dict(revision=current['current']['revision'], enabled=active,
            targets=[uid] if active else [], state='review' if active else None,
            **{k: current[k] for k in ['directory', 'projectRevision', 'flowRevision']}))

    tags(True)
    blocked = move(create('Must be classified'))
    before = api(path(blocked))
    report(blocked, expect=422)
    assert api(path(blocked)) == before
    assert not any(e['kind'] == 'progress' for e in api(path(blocked, '/timeline'))['items'])
    tags(False)
    print('PASS G3 stop, denied reader, stale settings and mandatory classification roll back safely')

    # G4. One complete report, one step, one handoff. Reusing the issue revision cannot advance again.
    active = move(create('Ready for review', kind='feature'))

    def race(_):
        try:
            return report(active, aiCompletionRevision=1, flowRevision=0)
        except AssertionError as err:
            assert err.args[0] == ('POST', base + '/' + path(active, '/progress'), 409, 200), err
            return None

    with ThreadPoolExecutor(2) as pool:
        moved, = [item for item in pool.map(race, range(2)) if item]
    assert moved['state'] == 'review' and moved['revision'] == active['revision'] + 2
    assert moved['fields']['agentName'] == PMO and moved['reviewTransfer']['implementerAgent'] == BUILDER
    assert api(path(moved, '/rechecks'))['total'] == 0
    assert len(api(path(moved))['entries']) == 1
    history = api(path(moved, '/timeline'))['items']
    assert [r['kind'] for r in history] == ['created', 'start', 'progress', 'comment', 'review']
    assert [r.get('aiCompletionRevision') for r in history] == [None, None, None, None, 1]
    assert history[-1]['stateChanged'] and '対応中 → 確認待ち' in history[-1]['text']
    move(moved, 'complete', expect=403)
    returned = move(moved, 'return')
    assert returned['fields']['agentName'] == BUILDER and not returned.get('reviewTransfer')
    second = report(returned, text='Changes after review')
    assert second['state'] == 'review' and api(path(second, '/rechecks'))['total'] == 0
    assert api('assignee-flow')['current']['revision'] == 1
    actions = []
    journal = api('journal', user=auditor)
    while True:
        actions.extend(r['entry']['action'] for r in journal['rows'])
        if not journal.get('next'):
            break
        journal = api('journal?before=' + str(journal['next']), user=auditor)
    assert actions.count('workflow.ai-completion') == 1 and actions.count('issue.auto-transition') == 3
    compose('up', '--no-build', '--no-deps', '--force-recreate', '--wait', 'web')
    assert flow() == enabled and api(path(second))['item'] == second
    assert len(api(path(second))['entries']) == 2
    assert api('guest', user=po)['mode'] == 'live'
    print('PASS G4 concurrent zero, two distinct versions, registered handoff, return, no self-completion or replays')

    if '--ui' in sys.argv:
        sp.run(['node', str(root / 'ops/ai_completion_ux.cjs')], cwd=root, env=env, check=True, timeout=115,
               input=json.dumps(dict(url='https://127.0.0.1:' + port, base=base, key=owner,
                                     reader=reader, issue=second['number'])), text=True)
        assert flow()['aiCompletion']['routes'] == [route()] and not api('assignee-flow')['stale']
        assert api('guest', user=po)['mode'] == 'live'

    # G1/G3. A new route may point to the first approver, but can never act for that person.
    source = flow()
    gate = 's000000000189'
    source['nodes'].append(dict(id=gate, label='窓口確認', approver=uid))
    next(e for e in source['edges'] if e['from'] == 'working')['to'] = gate
    source['edges'].extend([route(gate, 'review'), route(gate, 'working')])
    save(source, 400)
    save(settings(source, route(gate, 'review')), 400)
    gated = save(settings(source, route('working', gate)))
    pending = report(move(create('Check before approval')))
    assert pending['state'] == gate
    report(pending, expect=403)
    assert api(path(pending))['item'] == pending
    assert move(pending, 'authorize')['state'] == 'review'
    print('PASS G3 moving into approval does not approve; old automatic targets cannot survive rerouting')

    # G1/G2. Choosing by status ID must survive renames and alternative outgoing branches.
    custom = dict(initial, revision=gated['revision'], aiCompletion=gated['aiCompletion'])
    custom['nodes'].extend([dict(id=STEP, label='変更点の確認'), dict(id=END, label='取下げ', terminal=True)])
    next(n for n in custom['nodes'] if n['id'] == 'working')['label'] = '製造'
    next(n for n in custom['nodes'] if n['id'] == 'review')['label'] = '査読'
    custom['edges'].extend([route('working', STEP), route(STEP, 'review'), route('working', END)])
    for edges in [[route('working', END)], [route(), route('working', STEP)]]:
        save(settings(custom, *edges), 400)
    for restricted in [dict(role='run'), dict(role='approve'), dict(requireReason=True)]:
        save(settings(dict(custom, edges=[dict(e, **restricted) if e['to'] == STEP else e
                                          for e in custom['edges']]), route('working', STEP)), 400)
    configured = save(settings(custom, route('working', STEP), route(STEP, 'review')))
    first = report(move(create('Renamed stages')))
    report(dict(first, revision=first['revision'] - 2), expect=409)
    assert first['state'] == STEP and not first.get('resolution')
    assert api(path(first))['item'] == first
    next(n for n in configured['nodes'] if n['id'] == STEP)['label'] = '独立検証'
    updated = save(configured)
    assert updated['aiCompletion'] == configured['aiCompletion']
    next_step = report(first, text='Phase two')
    assert next_step['state'] == 'review'
    events = api(path(next_step, '/timeline'))['items']
    assert [e['text'].splitlines()[0] for e in events if e.get('aiCompletionRevision')] == [
        '製造 → 変更点の確認', '独立検証 → 査読']
    manual_only = save(settings(updated))
    assert manual_only['revision'] == updated['revision']
    still = report(move(create('Off again')))
    assert still['state'] == 'working'
    save(settings(manual_only, route()))
    agent(BUILDER, remove=True)
    assert report(still, text='Agent was removed')['state'] == 'working'
    print('PASS G1–G4 custom states and historical names, no chaining, restricted edges, disabled and inactive agents')

if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as temp:
        try:
            exercise(Path(temp))
        finally:
            compose('down', '-v', '--rmi', 'local')
