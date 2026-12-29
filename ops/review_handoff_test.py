"""Review handoff and acceptance against a disposable HTTPS Compose stack."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
from secrets import token_hex
import ssl
import subprocess
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4


ROOT = Path(__file__).resolve().parents[1]
BUILDER = 'demiglace-builder'
PMO = 'demiglace-pmo'
ARTIFACT = 'a' * 64
PROOF = 'd' * 64
CONFLICT = (403, 409, 422)


def exercise(call, project, other_project, owner, writer, runner, other_runner):
    def api(path, body=None, *, method=None, code=200, token=owner):
        return call(token, f'/{project}/{path}', body, method=method, code=code)

    def path(item, action=''):
        return f"issues/{item['id']}" + ('/' + action if action else '')

    def transition(item, action, *, token=owner, code=200):
        return api(path(item, 'transition'),
                   dict(revision=item['revision'], action=action, reason='Synthetic transition'),
                   code=code, token=token)

    def issue(item):
        return api(path(item))['item']

    def review(item):
        return api(path(item, 'rechecks'))

    def timeline(item):
        return api(path(item, 'timeline'))

    uid = api('issue-agents')['owners'][0]['id']
    assert api('assignee-flow')['current']['reviewHandoff'] is False
    assert api('assignee-flow')['current']['startReview'] is False
    revision = api('members')['revision']
    api('members/handoff_writer', dict(revision=revision, roles=['write'], sensitive=[]),
        method='PUT', code=204)
    api(f'accept?revision={revision + 1}', {}, code=204, token=writer)

    for revision, name in enumerate([BUILDER, PMO]):
        api('issue-agents', dict(revision=revision, owner=uid, name=name, permissions=[]),
            method='PUT')

    def create(label, agent=BUILDER, kind='feature'):
        return api('issues', dict(handoffRevision=api('assignee-flow')['current']['revision'],
                                  fields=dict(title=label, type=kind, assignee=uid, agentName=agent,
                                              body='- [ ] Synthetic check A\n- [ ] Synthetic check B',
                                              remainingHours=3)))

    # A current implementer assignment alone must not erase prior PMO implementation.
    previous_pmo = transition(create('Previously implemented by PMO', PMO), 'start')
    previous_pmo = api(path(previous_pmo), dict(revision=previous_pmo['revision'],
                       fields=dict(previous_pmo['fields'], agentName=BUILDER)), method='PUT')
    previous_pmo = transition(previous_pmo, 'review')
    own_pmo = transition(transition(create('Currently implemented by PMO', PMO), 'start'), 'review')

    api('assignment-routes', dict(revision=0, directory=2, pmo=dict(owner=uid, name=PMO), targets={}),
        method='PUT')
    foreign = call(owner, f'/{other_project}/issues',
                   dict(fields=dict(title='Synthetic issue in the independent project')))
    foreign_path = f"/{other_project}/issues/{foreign['id']}"
    builder = f'ai:{uid}:{BUILDER}'
    pmo = f'ai:{uid}:{PMO}'

    def edge(source, target, state='open'):
        return dict(type='feature', state=state, **{'from': source, 'to': target})

    edges = [edge('', builder), edge(builder, pmo, 'working')]

    def settings(**changes):
        flow = api('assignee-flow')
        return {**dict(revision=flow['current']['revision'], flowRevision=flow['flowRevision'],
                       directory=flow['directory'], edges=edges), **changes}

    def save_flow(enabled, start=False):
        policy = api('assignee-flow', settings(reviewHandoff=enabled, startReview=start), method='PUT')['current']
        assert policy['reviewHandoff'] is enabled and policy['startReview'] is start
        return policy['revision']

    def handoff(item, workflow, *, token=owner, code=200):
        return api(path(item, 'review-handoff'),
                   dict(revision=item['revision'], workflowRevision=workflow),
                   code=code, token=token)

    def summary(item):
        return next(row for row in api('issues')['items'] if row['id'] == item['id'])

    def assert_implementer(item):
        assert (item['fields']['assignee'], item['fields']['agentName']) == (uid, BUILDER)
        assert item.get('reviewTransfer') is None and summary(item).get('reviewTransfer') is None

    def assert_transferred(item, prior, workflow):
        assert item['revision'] == prior['revision'] + 1 and item['state'] == 'review'
        assert (item['fields']['assignee'], item['fields']['agentName']) == (uid, PMO)
        transfer = item['reviewTransfer']
        name = transfer['implementerName']
        assert isinstance(name, str) and name.strip()
        assert transfer == dict(implementer=uid, implementerAgent=BUILDER, implementerName=name,
                                coordinator=uid, workflowRevision=workflow)
        row = summary(item)
        assert (row['assignee'], row['agentName'], row['revision']) == (uid, PMO, item['revision'])
        assert row['reviewTransfer'] == transfer and issue(item) == item

    policy = api('assignee-flow', settings(), method='PUT')['current']
    assert policy['reviewHandoff'] is False and policy['startReview'] is False
    api('assignee-flow', settings(reviewHandoff=False, startReview=True), method='PUT',
        code=(400, 409, 422))
    assert api('assignee-flow')['current'] == policy

    legacy = transition(transition(create('Existing review'), 'start'), 'review')
    assert_implementer(legacy)
    handoff(legacy, policy['revision'], code=CONFLICT)
    api('assignee-flow', settings(reviewHandoff=True, edges=edges + [edge(builder, uid, 'working')]),
        method='PUT', code=(400, 409, 422))
    assert api('assignee-flow')['current'] == policy
    enabled = save_flow(True)
    assert issue(legacy) == legacy and review(legacy)['total'] == 0

    working = transition(create('Automatic review handoff'), 'start')
    handoff(working, enabled, code=CONFLICT)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda token: handoff(legacy, enabled, token=token, code=(200, 409)),
                                [owner, owner]))
    manual, = [reply for reply in replies if reply is not None]
    assert_transferred(manual, legacy, enabled)
    assert review(manual)['total'] == 0
    no_route = transition(transition(create('No route for this issue type', kind='task'), 'start'), 'review')
    assert_implementer(no_route)
    print('PASS G1 default off, enabled policy leaves old review unchanged, one explicit transfer', flush=True)

    automatic = transition(working, 'review')
    assert_transferred(automatic, working, enabled)
    returned = transition(automatic, 'return')
    assert returned['revision'] == automatic['revision'] + 1 and returned['state'] == 'working'
    assert_implementer(returned)
    retry = transition(returned, 'review')
    assert_transferred(retry, returned, enabled)
    rows = timeline(retry)['items']
    for item, action, agent in [(automatic, 'review', PMO), (returned, 'return', BUILDER),
                                (retry, 'review', PMO)]:
        label = f"第{item['revision']}版"
        row, = [row for row in rows if row['kind'] == action and label in row['text']]
        assert row['stateChanged'] and agent in row['text'], row
        change, = [change for change in row['changes'] if change['field'] == 'agentName']
        assert change['after'] == agent
    print('PASS G2 acquire, return, request again and preserve assignee history by version', flush=True)

    for item, workflow, token in [(legacy, enabled, owner), (manual, enabled, owner),
                                  (previous_pmo, enabled, owner), (own_pmo, enabled, owner)]:
        before = issue(item)
        handoff(item, workflow, token=token, code=CONFLICT)
        assert issue(item) == before
    transition(retry, 'complete', code=CONFLICT)
    assert issue(retry) == retry
    disabled = save_flow(False)
    eligible = transition(transition(create('Authorization and versions'), 'start'), 'review')
    enabled = save_flow(True)
    for item, workflow, token in [(eligible, enabled, writer), (eligible, disabled, owner),
                                  (dict(eligible, revision=eligible['revision'] - 1), enabled, owner)]:
        handoff(item, workflow, token=token, code=CONFLICT)
        assert issue(eligible) == eligible and review(eligible)['total'] == 0
    api('review-runner', dict(action='claim'), token=owner, code=401)
    revision = api('issue-agents')['revision']
    api('issue-agents', dict(revision=revision, owner=uid, name=PMO, permissions=[], remove=True), method='PUT')
    assert api('assignee-flow')['stale']
    handoff(eligible, enabled, code=CONFLICT)
    assert issue(eligible) == eligible
    api('issue-agents', dict(revision=revision + 1, owner=uid, name=PMO, permissions=[]), method='PUT')
    enabled = save_flow(True)
    print('PASS G3 duplicate, stale revision, writer escalation, PMO work history and self-review credentials denied', flush=True)

    charter = api('constitution')
    api('constitution', dict(revision=charter['latest'], reason='Synthetic charter',
        principles='Synthetic PMO acceptance', quorum=2, requiredYes=1, separateAuthor=False,
        policyRevision=charter['policy']['revision'], mandatory=charter['policy']['mandatory'],
        pmoAcceptance=True), method='PUT')

    def plan_for(item):
        history = review(item)
        target_revision = item['revision'] + (item['state'] == 'working')
        target = dict(issue=item['id'], number=item['number'], revision=target_revision,
                      entries=history['entries'], sequence=history['total'])
        return dict(artifact=ARTIFACT, targets=[target], charterRevision=api('constitution')['latest'],
                    flowRevision=api('issue-flow')['revision'], controlRevision=api('automation')['revision'])

    def enroll(item):
        plan = plan_for(item)
        assert api('pmo/intake', plan)['count'] == 1
        api('pmo/intake', plan, code=409)

    def claim(token=runner):
        return api('review-runner', dict(action='claim'), token=token)

    def answer(job, proof):
        report = 'Synthetic review'
        if proof:
            report += '\n検証ログ SHA-256 ' + proof
        return dict(action='answer', requestId=job['requestId'], issue=job['issue'],
                    artifact=ARTIFACT, evidence=proof, outcome='pass', report=report,
                    findings=[dict(key=row['key'], status='pass', evidence='Synthetic observation')
                              for row in job['criteria']])

    for item in [previous_pmo, own_pmo]:
        api('pmo/intake', plan_for(item), code=CONFLICT)
        assert review(item)['total'] == 0
    paused = transition(create('Reserved review with automatic start disabled'), 'start')
    enroll(paused)
    quiet = transition(paused, 'review')
    assert_transferred(quiet, paused, enabled)
    assert review(quiet)['total'] == 0 and not claim()['available']
    enroll(quiet)
    assert review(quiet)['total'] == 1 and review(quiet)['state'] == 'pending'
    explicit = claim()
    assert explicit['issue'] == quiet['id'] and not claim()['available']
    api('review-runner', answer(explicit, PROOF), token=runner)
    assert issue(quiet)['state'] == 'done' and review(quiet)['total'] == 1
    print('PASS held enrollment explicitly started only once')

    enabled = save_flow(True, start=True)
    unregistered = transition(create('No registered review'), 'start')
    transferred = transition(unregistered, 'review')
    assert_transferred(transferred, unregistered, enabled)
    assert review(transferred)['total'] == 0 and not claim()['available']

    stale = transition(create('Changed since review registration'), 'start')
    enroll(stale)
    api(path(stale, 'comments'), dict(text='Synthetic material changed'))
    changed = transition(stale, 'review')
    assert_transferred(changed, stale, enabled)
    assert review(changed)['total'] == 0 and not claim()['available']

    def start_review(label):
        registered = transition(create(label), 'start')
        enroll(registered)
        assert review(registered)['total'] == 0 and not claim()['available']
        ready = transition(registered, 'review')
        assert_transferred(ready, registered, enabled)
        history = review(ready)
        assert history['total'] == 1 and history['state'] == 'pending'
        assert history['request']['revision'] == ready['revision'] and history['request']['name'] == PMO
        assert not call(other_runner, f'/{other_project}/review-runner', dict(action='claim'))['available']
        api('review-runner', dict(action='claim'), token=other_runner, code=401)
        job = claim()
        assert job['project'] == project and job['issue'] == ready['id']
        assert job['requestId'] == history['request']['id'] and job['acceptanceArtifact'] == ARTIFACT
        assert job['revision'] == ready['revision'] and not claim()['available']
        return ready, job

    held, job = start_review('Synthetic pass without evidence')
    api('review-runner', answer(job, None), token=runner)
    assert issue(held) == held and review(held)['request']['result']['state'] == 'inconclusive'

    accepted, job = start_review('Synthetic pass with evidence')
    api('review-runner', answer(job, PROOF), token=runner)
    api('review-runner', answer(job, PROOF), token=runner, code=409)
    done = issue(accepted)
    assert (done['state'], done['resolution'], done['revision']) == ('done', 'accepted', accepted['revision'] + 1)
    assert done['fields']['remainingHours'] == 0
    history = review(done)
    assert history['total'] == 1 and history['state'] == 'accepted'
    assert history['request']['response']['account'] == 'demiglace-justice'
    assert history['request']['result']['evidence'] == PROOF and not claim()['available']
    reopened = transition(done, 'reopen')
    assert reopened['state'] == 'working' and reopened['revision'] == done['revision'] + 1
    assert_implementer(reopened)
    assert review(reopened)['request'] == history['request']
    assert issue(eligible) == eligible and review(transferred)['total'] == 0
    assert call(owner, foreign_path)['item'] == foreign
    assert call(owner, foreign_path + '/rechecks')['total'] == 0
    assert call(owner, f'/{other_project}/assignee-flow')['current']['reviewHandoff'] is False
    api(path(foreign, 'review-handoff'), dict(revision=foreign['revision'], workflowRevision=enabled), code=404)
    print('PASS G4 only valid registered work starts, proof gates completion, reopen restores implementer, projects isolated',
          flush=True)
    ui_issue = handoff(eligible, enabled)
    assert_transferred(ui_issue, eligible, enabled)
    assert review(ui_issue)['total'] == 0
    return ui_issue


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ui', action='store_true')
    parser.add_argument('--scope', action='store_true')
    args = parser.parse_args()
    name = 'dgtest' + UUID(os.environ['DG_TEST_UUID']).hex if args.scope else 'dgreviewhandoff' + uuid4().hex
    env = dict(os.environ, DEMIGLACE_PORT='0')
    with TemporaryDirectory() as temp:
        override = Path(temp) / 'review-runners.json'

        def compose(*args):
            files = ['-f', 'compose.yaml']
            if override.exists():
                files.extend(['-f', str(override)])
            result = subprocess.run(['docker', 'compose', '-p', name, *files, *args],
                                    cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True, check=True)
            return result.stdout.strip()

        def call(token, path='', body=None, *, method=None, code=200):
            req = Request(f'https://127.0.0.1:{port}/api/projects{path}',
                          json.dumps(body).encode() if body is not None else None,
                          {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token},
                          method=method)
            try:
                response = urlopen(req, timeout=15, context=tls)
            except HTTPError as error:
                response = error
            with response:
                expected = (code,) if isinstance(code, int) else code
                assert response.status in expected, (req.get_method(), path, response.status, expected)
                data = response.read()
                if response.status == 200 and data:
                    return json.loads(data)

        try:
            compose('up', '--wait', '--build', 'web')
            port = compose('port', 'silverhamu', '8443').rsplit(':', 1)[1]
            tls = ssl.create_default_context(cadata=compose('exec', '-T', 'web', 'cat', '/vault/server.pem'))
            owner = compose('exec', '-T', 'web', 'dotnet', 'Demiglace.dll', 'user', 'create-admin', 'owner')
            writer = compose('exec', '-T', 'web', 'dotnet', 'Demiglace.dll', 'user', 'create', 'handoff_writer')
            project = call(owner, body=dict(name='Synthetic review handoff'))['id']
            other = call(owner, body=dict(name='Synthetic independent project'))['id']
            runner, other_runner = ['dj1.' + token_hex(32) for _ in range(2)]
            bindings = [dict(project=guid, actor=str(uuid4()), digest=sha256(token.encode()).hexdigest())
                        for guid, token in [(project, runner), (other, other_runner)]]
            override.write_text(json.dumps({'services': {'web': {'environment': {
                'DG_JUDGE_PROJECTS': json.dumps(bindings)}}}}), encoding='utf-8')
            compose('up', '--wait', '--no-build', '--no-deps', 'web')
            manual = exercise(call, project, other, owner, writer, runner, other_runner)
            if args.ui:
                # Saving screenshots inside the installed suite would invalidate its fingerprint.
                output = temp if args.scope else ROOT
                subprocess.run(['node', ROOT / 'ops/review_handoff_ux.cjs'], cwd=output, check=True, timeout=90,
                               input=json.dumps(dict(port=port, key=owner, project=project, issue=manual['number'])),
                               text=True, env=dict(env, NODE_PATH=str(ROOT / 'artifacts/ui/node_modules')))
        finally:
            compose('down', '-v', '--rmi', 'local')


if __name__ == '__main__':
    main()
