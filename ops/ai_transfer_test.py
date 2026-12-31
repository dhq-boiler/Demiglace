"""#193. Disposable TLS workspace, real policies and runners, synthetic inputs only."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from secrets import token_hex
import ssl
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from public_directory_test import compose, env, files, project_api, proxy, root


def exercise(folder, ui):
    compose('up', '--build', '--wait', 'web')
    port = compose('port', 'silverhamu', '8443').rsplit(':', 1)[1]
    url = 'https://127.0.0.1:' + port
    ca = compose('exec', '-T', 'web', 'cat', '/vault/server.pem')
    tls = ssl.create_default_context(cadata=ca)
    key, call = project_api(compose, port, tls)
    owner, po, reader, second = (key(n) for n in ('owner', 'lead', 'reader', 'second'))
    base, other = ['/' + call(owner, '', 'POST', dict(name=label))['id'] for label in ('公開課題の送信', 'Other')]
    judge = 'dj1.' + token_hex(32)
    binding = dict(project=base[1:], actor=str(uuid4()), digest=sha256(judge.encode()).hexdigest())
    config = dict(DG_PUBLIC_DOGFOODING_PROJECT=base[1:], DG_JUDGE_PROJECTS=json.dumps([binding]))
    override = folder / 'override.json'
    files.extend(['-f', str(override)])
    services = {}
    if ui:
        services['front'] = proxy(folder, ca, True)
        override.write_text(json.dumps(dict(services=services)), encoding='utf8')
        compose('up', '--no-deps', '--wait', 'front')
        config['DG_PUBLIC_POSTING_ORIGIN'] = 'https://localhost:' + compose('port', 'front', '443').rsplit(':', 1)[1]
    services['web'] = dict(environment=config)
    override.write_text(json.dumps(dict(services=services)), encoding='utf8')
    compose('up', '--no-build', '--no-deps', '--wait', 'web')

    def api(path, data=None, expect=200, *, user=po, method=None, project=base):
        return call(user, project + '/' + path, method or ('POST' if data is not None else 'GET'), data, expect)

    def grant(name, account, roles, project=base, invite=True):
        rev = api('members', user=owner, project=project)['revision']
        api('members/' + name, dict(revision=rev, roles=roles, sensitive=[]), 204,
            user=owner, method='PUT', project=project)
        if invite:
            api('accept?revision=' + str(rev + 1), expect=204, user=account, method='POST', project=project)

    roles = ['manage', 'po', 'write', 'read']
    grant('lead', po, roles)
    grant('lead', po, roles, other)
    grant('second', second, ['po', 'read', 'write'])
    grant('reader', reader, ['read'])
    person = api('issues')['viewer']
    policy = 'ai-transfer'
    preview = policy + '/preview'

    def create(title, body='操作と表示を確認する', visible=False, **fields):
        edit = dict(fields=dict(title=title, body=body, type='task', **fields))
        if visible:
            edit.update(audience='public', guestRevision=api('guest')['revision'])
        return api('issues', edit)

    def publish(visible, private_body=(), approved=()):
        current = api('guest')
        rows = [dict(id=r['id'], revision=r['revision'], listed=r['id'] in visible,
                     body=r['id'] in visible and r['id'] not in private_body,
                     history=False, comments=[], ai=r['id'] in approved) for r in current['items']]
        plan = dict(revision=current['revision'], publishers=[person], items=rows)
        token = api('guest/preview', plan)['id']
        api('guest/publish', dict(revision=plan['revision'], preview=token))

    def public():
        with urlopen(url + '/public/dogfooding', context=tls, timeout=10) as response:
            return response.read().split(b'<script id="guest-data" type="application/json">')[1].split(b'</script>')[0]

    def current(mode, denied=()):
        return dict(revision=api(policy)['revision'], mode=mode, excluded=list(denied))

    def confirm(edit, proposed):
        return dict(edit, confirmed=True, preview=proposed['preview'])

    def change(mode, denied=()):
        edit = current(mode, denied)
        proposed = api(preview, edit)
        result = api(policy, confirm(edit, proposed))
        assert proposed['items'] == result['items'] and result['revision'] == edit['revision'] + 1
        return result

    def row(status, item):
        return next(r for r in status['items'] if r['id'] == item['id'])

    def blocked(item):
        return api('issues/' + item['id'] + '/rechecks')['transferBlocked']

    def integration(suffix='', expect=200):
        request = Request(url + '/api/integration/issues' + suffix, headers={'Authorization': 'Bearer ' + client})
        try:
            response = urlopen(request, context=tls, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            assert response.status == expect, (suffix, response.status, expect)
            if expect == 200:
                return json.load(response)

    def mcp(name, args, expect=200):
        body = dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name=name, arguments=args))
        request = Request(url + '/mcp', json.dumps(body).encode(), headers={'Authorization': 'Bearer ' + client,
            'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
            'MCP-Protocol-Version': '2025-06-18'})
        try:
            response = urlopen(request, context=tls, timeout=10)
        except HTTPError as error:
            assert error.code == expect and expect != 200
            return
        with response:
            raw = response.read().decode()
            result = json.loads(next((s[6:] for s in raw.splitlines() if s.startswith('data: ')), raw))['result']
            text = json.loads(result['content'][0]['text'])
            assert bool(result.get('isError')) == (expect != 200)
            if expect != 200:
                assert text['status'] == expect
            return text

    def agent(name, scope):
        api('issue-agents', dict(name=name, owner=person, permissions=[scope],
            revision=api('issue-agents')['revision']), method='PUT')

    def job(endpoint, credential, action='claim', expect=200, **args):
        return api(endpoint, dict(action=action, **args), expect, user=credential)

    assert api(policy)['mode'] == 'current' and not api(policy)['items']
    other_item = api('issues', dict(fields=dict(title='Private')), project=other)
    assert api(policy, project=other)['allowed'] == 1
    api(preview, current('public'), 409)
    private = create('非公開', 'Hidden private')
    safe = create('一覧の絞り込み', '- [ ] 画面の幅を調整する', environment='Hidden environment')
    partial = create('件名のみ', 'Hidden details')
    extra = create('詳細あり', steps='Hidden steps')
    warning = create('安全検査の対象', '外部AIへの送信')
    manual = create('個別に許可', 'Separate grant')
    listed = [r['id'] for r in (safe, partial, extra, warning)]
    publish(listed, [partial['id']], [manual['id']])
    state = api(policy)
    assert state['mode'] == 'current' and state['allowed'] == 1 and state['bulk'] == 0
    assert blocked(safe) and not blocked(manual) and blocked(private)
    assert api('guest')['items'][safe['number']-1]['publicNumber'] != safe['number']
    assert row(state, extra)['eligibility'] == row(state, partial)['eligibility'] == 'partial'
    assert row(state, warning)['eligibility'] == 'unsafe'
    initial = public()
    assert all(s not in initial for s in (b'Hidden', b'Separate grant', b'ai-transfer', b'aiRestricted'))
    print('PASS G1 legacy permissions, private and publication IDs, independent project, anonymous boundary')

    for actor in (owner, reader):
        assert 'items' not in api(policy, user=actor)
        api(preview, current('blocked'), 403, user=actor)
        api(policy + '/history/1', expect=403, user=actor)
    for bad in (current('invalid'), current('public', [other_item['id']]),
                current('public', [safe['id']]*2), dict(current('public'), other=True)):
        api(preview, bad, 400)
    edit = current('public', [manual['id']])
    plan = api(preview, edit)
    assert plan['allowed'] == plan['bulk'] == 1 and row(plan, manual)['reason'] == 'excluded'
    assert blocked(safe) and not blocked(manual)
    save = confirm(edit, plan)
    api(policy, edit, 400)
    api(policy, save, 409, user=second)
    api(policy, dict(save, excluded=[]), 409)
    api(policy, dict(save, mode='blocked'), 409)
    api(policy, dict(save, confirmed=False), 400)
    create('承認前に増えた課題')
    api(policy, save, 409)
    confirmed = confirm(edit, api(preview, edit))

    def race(_):
        try:
            api(policy, confirmed)
            return True
        except AssertionError as error:
            assert error.args[0][2] == 409, error
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(race, range(2))) == [False, True]
    audit = api(policy + '/history/1')
    assert audit['policy']['owner'] == person and audit['policy']['excluded'] == [manual['id']]
    assert audit['allowed'] == 1 and audit['public'] == 1 and audit['reason'] == 'po'
    assert public() == initial and not blocked(safe) and blocked(manual)
    assert api(policy, project=other)['revision'] == 0
    compose('restart', 'web')
    compose('up', '--no-build', '--no-deps', '--wait', 'web')
    assert api(policy)['active'] and blocked(manual) and api(policy + '/history/1') == audit
    print('PASS G2 PO authority, confirmation, stale and concurrent edits, audit, persistence')

    client = api('clients', dict(name='reader-api', minutes=15, scopes=['read']))['token']
    assert [r['id'] for r in integration()['items']] == [safe['id']]
    for item in (private, extra, partial, warning, manual):
        integration('/' + item['id'], 403)
    assert mcp('list_issues', {})['items'] == integration()['items']
    mcp('get_issue', dict(issue=manual['id']), 403)
    details = integration('/' + safe['id'])['item']
    assert mcp('get_issue', dict(issue=safe['id']))['item'] == details
    assert 'Hidden' not in str(details) and details['fields']['body'] == safe['fields']['body']
    changed = api('issues/' + safe['id'], dict(revision=safe['revision'], audience='public',
        guestRevision=api('guest')['revision'], fields=dict(safe['fields'], actual='Private result')), method='PUT')
    assert blocked(changed) and not integration()['items']
    created = create('公開後の課題', visible=True)
    assert not blocked(created)
    assert row(api(policy), created)['reason'] == 'public'
    exclusions = [manual['id'], created['id']]
    change('public', exclusions)
    assert blocked(created) and not integration()['items']
    api('guest/preview', dict(revision=api('guest')['revision'], publishers=[], items=[],
        grantAi=dict(id=created['id'], revision=created['revision'])), 409)
    assert api('issues/' + created['id'] + '/timeline')['transferRestriction'] == 'excluded'
    change('public', [manual['id']])
    assert not blocked(created) and blocked(manual)
    print('PASS G3 REST integration, revocation after edit, safe new issues and explicit denial above individual grants')

    agent('triage-test', 'read')
    agent('translator-test', 'translate')
    api('tags', dict(revision=0, label='testing', color='#175d4e'))
    bot = 'ai:' + person + ':triage-test'
    tag = api('tags/triage')
    api('tags/triage', dict(revision=tag['current']['revision'], enabled=True, targets=[bot],
        projectRevision=tag['projectRevision'], directory=tag['directory']), method='PUT')
    triage = api('tags/triage/automatic', dict(action='enroll', target=bot, revision=0, policy=1, consent=True))['token']
    locale = 'guest/locales/en'
    setup = api(locale)
    translation = api(locale + '/automatic', dict(action='enroll', consent=True, agent=setup['agent'],
        book=setup['revision'], revision=setup['automatic']['revision']))['token']
    review = created
    for action in ('start', 'review'):
        review = api('issues/' + created['id'] + '/transition', dict(revision=review['revision'], action=action, reason='Fixture'))
    check = 'issues/' + review['id'] + '/rechecks'
    state = api(check)
    api(check, dict(revision=review['revision'], action='request', sequence=state['total'], entries=state['entries']))
    reviewing = job('review-runner', judge)
    assert reviewing['issue'] == review['id']
    task = create('一括許可中の新規課題', visible=True)
    translating = job('translation-runner', translation)
    tagging = job('triage-runner', triage)
    assert tagging['issue'] == task['id'] and translating['available']
    change('public', [manual['id'], task['id']])
    assert job('triage-runner', triage, 'check', request=tagging['request'], issue=task['id'])['state'] == 'stopped'
    assert job('translation-runner', translation, 'answer', request=translating['request'],
               translations=['Original', 'Test'])['state'] == 'stopped'
    source = next(r for r in api(locale)['items'] if r.get('title') == task['fields']['title'])
    assert not source['allowed'] and not source['canConsent']
    assert api(check)['state'] == 'running'
    pending = create('停止の前に作成', visible=True)
    def locale_command(action, keys, **params):
        page = api(locale)
        return api(locale, dict(action=action, version=page['version'], revision=page['revision'],
            confirmed=True, keys=keys, **params))

    def rows_by_key():
        return {r['key']: r for r in api(locale)['items']}

    sources = {r.get('title'): r['key'] for r in api(locale)['items']}
    external, local = (sources[t['fields']['title']] for t in (created, warning))
    locale_command('request', [external], agent=setup['agent'])
    locale_command('draft', [local], drafts={local: ['Review safety checks', 'Transfers']})
    assert rows_by_key()[external]['status'] == 'queued' and rows_by_key()[local]['status'] == 'review'
    change('blocked', [manual['id']])
    assert rows_by_key()[external]['status'] == 'stopped' and rows_by_key()[local]['status'] == 'review'
    assert api('automation')['stopped'] is False and api(check)['state'] == 'cancelled'
    for path, credential in [('triage-runner', triage), ('translation-runner', translation), ('review-runner', judge)]:
        assert not job(path, credential)['available']
    integration(expect=403)
    mcp('list_issues', {}, 403)
    assert not api('issues')['guest']['publicAi'] and not api('issues')['guest']['automaticTranslation']
    api('clients', dict(name='reader-api', minutes=15, scopes=['read']), 409)
    assert api(locale)['stopped'] and api('tags/triage')['automatic']['stopped']
    assert api('issues/' + pending['id'] + '/timeline')['transferRestriction'] == 'blocked'
    assert not api('issues/' + other_item['id'] + '/rechecks', project=other)['transferBlocked']
    while_paused = create('停止中の人間の編集', visible=True)
    assert blocked(while_paused)
    change('public', [manual['id']])
    assert api(check)['state'] == 'cancelled'
    assert not job('triage-runner', triage)['available']
    assert not job('translation-runner', translation)['available']
    assert not job('review-runner', judge)['available']
    assert api('issues')['guest']['publicAi'] and api('issues')['guest']['automaticTranslation']
    assert not blocked(while_paused) and not blocked(pending) and blocked(manual)
    assert rows_by_key()[external]['status'] == 'stopped' and rows_by_key()[local]['status'] == 'review'
    locale_command('cancel', [external, local])
    future = create('再開後の新規課題', visible=True)
    assert job('triage-runner', triage)['issue'] == future['id']
    assert job('translation-runner', translation)['available']
    assert integration()['items']
    print('PASS G4 explicit denial and all-stop override triage, translation, key access and pending reviews without replay')

    if ui:
        fixture = dict(port=port, project=base[1:], key=po, reader=reader, public=config['DG_PUBLIC_POSTING_ORIGIN'],
                       issue=created['number'], other=other[1:], excluded=manual['number'])
        subprocess.run(['node', root / 'ops/ai_transfer_ux.cjs'], cwd=root, check=True, timeout=160,
                       input=json.dumps(fixture), text=True, env=env)
    assert api(policy)['mode'] == 'public'
    api('guest/stop', dict(revision=api('guest')['revision']))
    assert api(policy)['mode'] == 'current' and blocked(created)
    publish([created['id']])
    assert blocked(created)
    assert row(api(policy), manual)['excluded']
    change('public', [manual['id']])
    assert not blocked(created)
    grant('lead', po, ['manage', 'read', 'write'], invite=False)
    assert 'items' not in api(policy) and blocked(created)
    assert not api(policy, user=second)['active']
    print('PASS G5 Private retires bulk permission, republishing does not restore it, loss of PO access fails closed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as temp:
        try:
            exercise(Path(temp), '--ui' in sys.argv)
        except Exception:
            for line in compose('logs', '--tail=50', 'web').splitlines():
                if 'Project request failed' in line:
                    print(line)
            raise
        finally:
            compose('down', '-v', '--rmi', 'local')
