"""#189 exercises review stages only against a disposable HTTPS workspace."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import re
from pathlib import Path
from secrets import token_hex
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from uuid import uuid4

from public_directory_test import compose, env, files, project_api, root

BUILDER, PMO = 'demiglace-builder', 'demiglace-pmo'
ARTIFACT, LOG = 'a' * 64, 'd' * 64


def exercise(folder, ui):
    compose('up', '--build', '--wait', 'web')
    port = compose('port', 'silverhamu', '8443').rsplit(':', 1)[1]
    tls = ssl.create_default_context(cadata=compose('exec', '-T', 'web', 'cat', '/vault/server.pem'))
    key, call = project_api(compose, port, tls)
    owner, po, judge, reader = (key(name) for name in ('owner', 'project-po', 'judge', 'observer'))
    base = '/' + call(owner, '', 'POST', dict(name='Review stages'))['id']
    other = '/' + call(owner, '', 'POST', dict(name='Separate project'))['id']
    token = 'dj1.' + token_hex(32)
    binding = dict(project=base[1:], actor=str(uuid4()), digest=sha256(token.encode()).hexdigest())
    config = dict(DG_PUBLIC_DOGFOODING_PROJECT=base[1:], DG_JUDGE_PROJECTS=json.dumps([binding]))
    override = folder / 'override.json'
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=config)))), encoding='utf8')
    files.extend(['-f', str(override)])
    compose('up', '--no-build', '--no-deps', '--wait', 'web')

    def api(route, body=None, *, user=owner, method=None, expect=200):
        return call(user, base + '/' + route, method or ('POST' if body is not None else 'GET'), body, expect)

    def roles(name, permissions, invite=None):
        rev = api('members')['revision']
        api('members/' + name, dict(roles=permissions, revision=rev, sensitive=[]), method='PUT', expect=204)
        if invite:
            api('accept?revision=' + str(rev + 1), method='POST', user=invite, expect=204)

    roles('project-po', ['po', 'write', 'manage', 'approve'], po)
    roles('judge', ['approve'], judge)
    roles('observer', ['read'], reader)
    uid = api('issues')['viewer']
    for index, name in enumerate((BUILDER, PMO)):
        api('issue-agents', dict(revision=index, owner=uid, name=name, permissions=[]), method='PUT')
    api('assignment-routes', dict(revision=0, directory=2, pmo=dict(owner=uid, name=PMO), targets={}), method='PUT')
    charter = api('constitution')
    api('constitution', dict(revision=charter['latest'], reason='Synthetic', principles='Acceptance',
        quorum=2, requiredYes=1, separateAuthor=False, policyRevision=charter['policy']['revision'],
        mandatory=charter['policy']['mandatory'], pmoAcceptance=True), method='PUT')

    def path(item, suffix=''):
        return 'issues/' + item['id'] + suffix

    def step(item, action, user=owner, expect=200, review=None):
        return api(path(item, '/transition'), dict(revision=item['revision'], action=action,
                   reason='Synthetic reason', reviewId=review), user=user, expect=expect)

    def create(label):
        fields = dict(title=label, type='feature', assignee=uid, agentName=BUILDER, remainingHours=1,
                      body='- [ ] Synthetic criterion A\n- [ ] Synthetic criterion B')
        created = api('issues', dict(fields=fields, handoffRevision=api('assignee-flow')['current']['revision']))
        return step(step(created, 'start'), 'review')

    def read(item):
        return api(path(item))['item']

    def checks(item, user=owner):
        return api(path(item, '/rechecks'), user=user)

    def act(item, action, user=owner, expect=200, review=None):
        status = checks(item, user)
        return api(path(item, '/rechecks'), dict(action=action, revision=item['revision'], sequence=status['total'],
                   entries=status['entries'], reviewId=review), user=user, expect=expect)

    def publish(only=None):
        guest = api('guest', user=po)
        rows = [dict(id=row['id'], revision=row['revision'], listed=True, body=False,
                     history=True, comments=[], ai=row['id'] == (only or {}).get('id')) for row in guest['items']]
        preview = api('guest/preview', dict(revision=guest['revision'], publishers=[], items=rows), user=po)
        api('guest/publish', dict(revision=guest['revision'], preview=preview['id']), user=po)

    def public(item):
        with urlopen('https://127.0.0.1:' + port + '/public/dogfooding', context=tls, timeout=10) as response:
            raw = re.search(r'<script id="guest-data" type="application/json">([^<]*)</script>',
                            response.read().decode('utf8'))[1]
        for secret in ('project-po', 'demiglace-justice', 'Synthetic criterion', 'Synthetic reason',
                       'SHA-256', '検証対象が一致しません', item['id']):
            assert secret not in raw, secret
        return next(x for x in json.loads(raw)['items'] if x['title'] == item['fields']['title'])

    def timeline(item):
        return [row['text'].splitlines()[0] for row in api(path(item, '/timeline'))['items'] if row['stateChanged']]

    def enroll(item, expect=200):
        record = checks(item)
        target = dict(issue=item['id'], number=item['number'], revision=item['revision'],
                      entries=record['entries'], sequence=record['total'])
        payload = dict(artifact=ARTIFACT, targets=[target], charterRevision=api('constitution')['latest'],
                       flowRevision=api('issue-flow')['revision'], controlRevision=api('automation')['revision'])
        return api('pmo/intake', payload, expect=expect)

    def claim():
        return api('review-runner', dict(action='claim'), user=token)

    def answer(job, outcome='pass', proof=LOG, expect=200):
        report = 'Synthetic report' + ('\n検証ログ SHA-256 ' + proof if proof else '')
        response = dict(action='answer', requestId=job['requestId'], issue=job['issue'],
                        artifact=ARTIFACT, evidence=proof, outcome=outcome, report=report,
                        findings=[dict(key=row['key'], status=outcome, evidence='Synthetic finding')
                                  for row in job['criteria']])
        api('review-runner', response, user=token, expect=expect)

    initial = api('issue-flow')
    assert 'reviewStages' not in initial
    before = create('Default manual flow')
    act(before, 'take', judge, 409)
    assert step(before, 'complete', judge)['state'] == 'done'
    for node in initial['nodes']:
        if node['id'] == 'review':
            node['label'] = '査読待ち'
    custom = api('issue-flow', initial, method='PUT')
    guide = api('assignee-flow')
    builder, pmo = 'ai:' + uid + ':' + BUILDER, 'ai:' + uid + ':' + PMO
    edges = [dict(type='feature', state=state, **{'from': source, 'to': target})
             for state, source, target in [('open', '', builder), ('working', builder, pmo)]]
    api('assignee-flow', dict(revision=0, flowRevision=guide['flowRevision'], directory=guide['directory'],
                              reviewHandoff=True, startReview=True, edges=edges), method='PUT')
    work = create('AI review')
    publish(work)
    options = dict(custom, reviewStages=dict(enabled=True, revision=0))
    api('issue-flow', options, user=judge, method='PUT', expect=403)
    act(work, 'request')
    legacy = claim()
    assert legacy['issue'] == work['id'] and 'reviewStage' not in read(work)
    api('issue-flow', options, method='PUT', expect=409)
    answer(legacy)
    saved = api('issue-flow', options, method='PUT')
    assert saved['revision'] == custom['revision'] and saved['reviewStages'] == dict(enabled=True, revision=1)
    api('issue-flow', options, method='PUT', expect=409)
    assert 'reviewStages' not in call(owner, other + '/issue-flow')
    assert public(work)['state'] == 'review'
    print('PASS G1 off by default, custom workflow, project scope, manager only, no new workflow revision')

    stamp = api('issues')['listStamp']
    assert enroll(work)['count'] == 1
    assert 'reviewStage' not in read(work)
    act(work, 'take', judge, 409)
    job = claim()
    assert job['issue'] == work['id'] and not claim()['available']
    active = read(work)
    assert active['reviewStage']['state'] == 'review-ai' and active['revision'] == work['revision']
    listing = api('issues')
    assert listing['listStamp'] != stamp
    assert next(x for x in listing['items'] if x['id'] == work['id'])['reviewStage'] == active['reviewStage']
    act(work, 'take', judge, 409)
    step(work, 'complete', judge, 409)
    step(work, 'return', judge, 409)
    assert public(work)['state'] == 'review-ai'
    assert timeline(work)[-1] == '査読待ち → レビュー中（AI）'
    off = dict(saved, reviewStages=dict(revision=1, enabled=False))
    api('issue-flow', off, method='PUT', expect=409)
    assert api('issue-flow', custom, method='PUT') == saved
    compose('restart', 'web')
    compose('up', '--no-build', '--no-deps', '--wait', 'web')
    assert read(work) == active
    if '--expiry' in sys.argv:
        from datetime import datetime, timezone
        until = datetime.fromisoformat(job['until'].replace('Z', '+00:00'))
        remaining = (until - datetime.now(timezone.utc)).total_seconds()
        assert 1150 < remaining <= 1201, remaining
        print('Testing unmodified twenty-minute lease until', until.isoformat())
        time.sleep(remaining - 10)
        assert read(work) == active and checks(work)['state'] == 'running'
        for _ in range(50):
            if read(work)['state'] == 'working':
                break
            time.sleep(.5)
        expired = read(work)
        assert expired['revision'] == work['revision'] + 1 and expired['fields']['agentName'] == BUILDER
        assert expired['state'] == 'working' and '制限時間' in expired['reason']
        assert checks(work)['state'] == 'returned'
        assert timeline(work)[-1] == 'レビュー中（AI） → 対応中'
        assert not claim()['available'] and public(work)['state'] == 'working'
        answer(job, expect=409)
        print('PASS G4 expired lease returns to implementer once, late answers are rejected')
        return
    answer(job)
    answer(job, expect=409)
    accepted = read(work)
    assert accepted['state'] == 'done' and accepted['resolution'] == 'accepted'
    assert accepted['revision'] == work['revision'] + 1 and 'reviewStage' not in accepted
    assert checks(work)['state'] == 'accepted'
    assert timeline(work)[-1] == 'レビュー中（AI） → 完了'
    assert public(work)['events'][-1]['before'] == 'レビュー中（AI）'
    print('PASS G2 queued vs claimed, real list stamp, restart, immutable pins and one PMO acceptance')

    manual = create('Human review')
    publish(manual)
    assert not checks(manual)['canTake'] and not checks(manual, reader)['canTake']
    assert checks(manual, judge)['canTake']
    act(manual, 'take', owner, 403)
    act(manual, 'take', reader, 403)

    def race(user):
        try:
            return user, act(manual, 'take', user)
        except AssertionError as problem:
            assert problem.args[0][2] == 409, problem
            return user, None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(race, (po, judge)))
    (winner, taken), = [(user, state) for user, state in results if state]
    loser = judge if winner == po else po
    stage = taken['reviewStage']
    assert stage['state'] == 'review-human' and taken['canRelease']
    assert public(manual)['state'] == 'review-human'
    assert 'reviewer' not in public(manual)
    step(manual, 'complete', winner, 409)
    step(manual, 'return', loser, 403, stage['id'])
    step(manual, 'complete', loser, 403, stage['id'])
    act(manual, 'release', loser, 403, stage['id'])
    enroll(manual, 409)
    act(manual, 'request', owner, 409)
    act(manual, 'release', winner, review=stage['id'])
    assert public(manual)['state'] == 'review'
    renewed = act(manual, 'take', judge)['reviewStage']
    step(manual, 'complete', judge, 409, stage['id'])
    roles('judge', ['read'])
    roles('judge', ['approve'])
    assert not checks(manual, judge)['canRelease']
    try:
        step(manual, 'complete', judge, 403, renewed['id'])
    except AssertionError as error:
        # The cleanup worker can release a revoked claim before this request reaches the server.
        assert error.args[0][2:] == (409, 403), error
    for _ in range(50):
        if 'reviewStage' not in read(manual):
            break
        time.sleep(.2)
    assert 'reviewStage' not in read(manual)
    latest = act(manual, 'take', judge)['reviewStage']
    done = step(manual, 'complete', judge, review=latest['id'])
    assert done['state'] == 'done' and timeline(manual)[-1] == 'レビュー中（人間） → 完了'
    assert public(manual)['state'] == 'done'
    giveback = create('Human return')
    held = act(giveback, 'take', judge)['reviewStage']
    returned = step(giveback, 'return', judge, review=held['id'])
    assert returned['state'] == 'working' and returned['fields']['agentName'] == BUILDER
    print('PASS G3 explicit human claim, race, PMO exclusion, loss of role, stale claim, sole reviewer and handback')

    def running(label, registered=True):
        issue = create(label)
        publish(issue)
        if registered:
            enroll(issue)
        else:
            act(issue, 'request')
        job = claim()
        assert job['available'] and job['issue'] == issue['id']
        assert api('issues')['items'][issue['number'] - 1]['reviewStage']['state'] == 'review-ai'
        return issue, job

    for action, why in [('fail', '未達'), ('inconclusive', '証拠'), ('missing', '証拠'),
                        ('cancel', '取消'), ('stop', '緊急停止'), ('withdraw', '中断')]:
        issue, job = running('Report ' + action)
        if action == 'stop':
            api('automation', dict(revision=api('automation')['revision'], action='stop'))
            api('automation', dict(revision=api('automation')['revision'], action='resume'))
        elif action == 'cancel':
            act(issue, 'cancel')
        elif action == 'withdraw':
            publish()
            for _ in range(50):
                if read(issue)['state'] != 'review':
                    break
                time.sleep(.2)
        elif action == 'missing':
            answer(job, proof=None)
        else:
            answer(job, action)
        result = read(issue)
        assert result['state'] == 'working' and result['revision'] == issue['revision'] + 1, (action, result)
        assert why in result['reason'] and not result.get('reviewTransfer') and 'reviewStage' not in result
        assert result['fields']['agentName'] == BUILDER and result['fields']['assignee'] == uid
        assert checks(issue)['state'] == 'returned'
        assert timeline(issue)[-1] == 'レビュー中（AI） → 対応中'
        assert public(issue)['state'] == 'working' and why not in str(public(issue)['events'])
        answer(job, expect=409)
        assert not claim()['available']
    reference, check = running('Reference only', False)
    answer(check)
    assert read(reference)['state'] == 'review' and 'reviewStage' not in read(reference)
    assert checks(reference, judge)['canTake']
    assert timeline(reference)[-1] == 'レビュー中（AI） → 査読待ち'
    assert timeline(work) == [e['before'] + ' → ' + e['after'] for e in public(work)['events'] if e['kind'] == 'step']
    grant = dict(revision=api('guest', user=po)['revision'], items=[], publishers=[],
                 grantAi=dict(id=manual['id'], revision=read(manual)['revision']))
    api('guest/preview', grant, user=reader, expect=403)
    api('guest/preview', dict(grant, publishers=[uid]), user=po, expect=400)
    api('guest/preview', dict(grant, grantAi=dict(id=manual['id'], revision=0)), user=po, expect=409)
    roles('judge', ['approve', 'po'])
    prior = public(manual)
    token_id = api('guest/preview', grant, user=judge)['id']
    assert checks(manual)['transferBlocked']
    approval = dict(preview=token_id, revision=grant['revision'])
    api('guest/publish', approval, user=reader, expect=403)
    api('guest/publish', approval, user=po, expect=409)
    api('guest/publish', approval, user=judge)
    api('guest/publish', approval, user=judge, expect=409)
    assert not checks(manual)['transferBlocked'] and prior == public(manual)
    assert not checks(reference)['transferBlocked']
    roles('judge', ['approve'])
    roles('judge', ['approve', 'po'])
    assert checks(manual)['transferBlocked'] and public(manual) == prior
    assert not checks(reference)['transferBlocked']
    roles('judge', ['approve'])
    print('PASS G4 failure, missing proof, cancellation, stop, withdrawal, replay, original implementer, reference only')
    if ui:
        target, active = running('Automated review')
        waiting = create('Permission settings')
        publish(target)
        snapshot = api('guest', user=po)
        assert not snapshot['items'][-1]['ai']
        config = dict(port=port, project=base[1:], key=po, observer=reader, issue=waiting['number'],
                      active=target['number'])
        subprocess.run(['node', root / 'ops/review_stages_ux.cjs'], cwd=root, check=True, timeout=130,
                       input=json.dumps(config), text=True, env=env)
        after = api('guest', user=po)
        assert after['revision'] == snapshot['revision'] + 5
        snapshot['items'][-1]['ai'] = True
        assert dict(after, revision=snapshot['revision']) == snapshot
        assert not checks(waiting)['transferBlocked'] and not checks(waiting)['total']
        assert read(target)['reviewStage']['state'] == 'review-ai'
        answer(active)
    assert api('issue-flow', off, method='PUT')['reviewStages'] == dict(enabled=False, revision=2)
    assert not checks(reference, judge)['canTake']
    assert step(reference, 'complete', judge)['state'] == 'done'
    print('PASS G5 disable preserves review history and the standard workflow')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as temp:
        try:
            exercise(Path(temp), '--ui' in sys.argv)
        finally:
            compose('down', '-v', '--rmi', 'local')
