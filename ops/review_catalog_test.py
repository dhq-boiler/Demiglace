"""Synthetic review catalog checks against a disposable HTTPS Compose stack."""

import argparse
from base64 import b64encode
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
from secrets import token_hex
import ssl
import subprocess
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener
from uuid import UUID, uuid4


ROOT = Path(__file__).resolve().parents[1]
CATALOG_ROUTE = 'pmo/catalog'
ARTIFACT = 'a' * 64
PROOF = 'd' * 64
INVALID = (400, 409, 422)
ASSESSMENT = dict(key='assessment', label='独立したAIによる証拠の評価')


def catalog_bytes(document):
    return json.dumps(document, ensure_ascii=False).encode('utf-8')


def catalog_update(current, content):
    return dict(revision=current['revision'], sha256=sha256(content).hexdigest(),
                content=b64encode(content).decode('ascii'))


def exercise(call, compose, web_start, owner, project, product, self_runner, product_runner,
             project_manager, system_writer):
    def api(route, data=None, *, method=None, status=200, token=owner, target=project):
        return call(token, f'/{target}/{route}', data, method=method, status=status)

    def invite(name, token, roles):
        revision = api('members')['revision']
        api(f'members/{name}', dict(revision=revision, roles=roles, sensitive=[]),
            method='PUT', status=204)
        api(f'accept?revision={revision + 1}', {}, token=token, status=204)

    def issue_route(item):
        return f"issues/{item['id']}"

    def history(item, *, sequence=None, target=project):
        query = '' if sequence is None else f'?sequence={sequence}'
        return api(issue_route(item) + '/rechecks' + query, target=target)

    def request_review(item, *, target=project):
        previous = history(item, target=target)
        return api(issue_route(item) + '/rechecks',
                   dict(action='request', revision=item['revision'], entries=previous['entries'],
                        sequence=previous['total']), target=target)['request']

    def create(number, body='', *, target=project, review=True):
        item = api('issues', dict(fields=dict(title=f'Synthetic review #{number}', body=body,
                                             remainingHours=2)), target=target)
        assert item['number'] == number
        if review:
            for action in ('start', 'review'):
                item = api(issue_route(item) + '/transition', dict(action=action, revision=item['revision']),
                           target=target)
            assert item['state'] == 'review'
        return item

    def claim(*, target=project, token=self_runner):
        data = dict(action='claim')
        if target == project:
            data['catalogDigest'] = api(CATALOG_ROUTE)['sha256']
        return api('review-runner', data, target=target, token=token)

    def answer(job, *, target=project, token=self_runner, formal=False):
        findings = [dict(key=row['key'], status='pass', evidence='Synthetic observation')
                    for row in job['criteria']]
        command = dict(action='answer', requestId=job['requestId'], issue=job['issue'],
                       artifact=ARTIFACT, outcome='pass', report='Synthetic assessment', findings=findings)
        if formal:
            command.update(evidence=PROOF, report=command['report'] + '\n検証ログ SHA-256 ' + PROOF)
            api('review-runner', dict(command, findings=findings[:-1]), token=token, target=target, status=400)
            assert history({'id': job['issue']}, target=target)['state'] == 'running'
        api('review-runner', command, token=token, target=target)
        return findings

    def register(item, digest, *, status=200, token=owner):
        previous = history(item)
        target = dict(issue=item['id'], number=item['number'], revision=item['revision'],
                      entries=previous['entries'], sequence=previous['total'])
        release = dict(artifact=ARTIFACT, targets=[target], catalogDigest=digest,
                       charterRevision=api('constitution')['latest'], flowRevision=api('issue-flow')['revision'],
                       controlRevision=api('automation')['revision'])
        return api('pmo/intake', release, status=status, token=token)

    def update(body, *, status=200, token=owner, target=project):
        return api(CATALOG_ROUTE, body, method='PUT', status=status, token=token, target=target)

    original = (ROOT / 'src/ReviewCatalog.json').read_bytes()
    document = json.loads(original)
    from justice_ai import CATALOG, CATALOG_DIGEST, SUITES
    assert CATALOG_DIGEST == sha256(original).hexdigest()
    # Freeze the 80 pre-migration definitions, including ordering, labels and assessment scope.
    legacy = json.dumps(document['items'][:80], sort_keys=True).encode()
    assert sha256(legacy).hexdigest() == '827e678bbf63a9b6b742a6ddd3a275e841fa866b5ffff5c69d1209a9a0ecd1ee'
    definitions = {entry['number']: entry for entry in document['items']}
    assert CATALOG == definitions
    for n, row in definitions.items():
        assert SUITES[n][1] == ([] if n <= 3 else [c['key'] for c in row['checks']])
    initial = api(CATALOG_ROUTE)
    assert initial['revision'] == 0 and initial['sha256'] == sha256(original).hexdigest()
    assert sorted(initial['numbers']) == sorted(definitions)
    number = next(n for n in range(5, 10000) if n not in definitions)
    new_criterion = dict(key=f'#{number} check1', label='Synthetic check')
    new_definition = dict(number=number, mode='development', scope='Synthetic', checks=[new_criterion])
    extended = dict(document, items=[*document['items'], new_definition])
    addition = catalog_update(initial, catalog_bytes(extended))
    expected_plan = [new_criterion, ASSESSMENT]

    invite('project_manager', project_manager, ['manage', 'approve', 'write'])
    invite('system_writer', system_writer, ['write'])
    charter = api('constitution')
    api('constitution', dict(revision=charter['latest'], reason='Synthetic charter',
                             principles='Synthetic PMO acceptance', quorum=2, requiredYes=1,
                             separateAuthor=False, policyRevision=charter['policy']['revision'],
                             mandatory=charter['policy']['mandatory'], pmoAcceptance=True), method='PUT')

    old_issues = [create(n) for n in range(1, 5)]
    assert not claim()['available']
    old_requests = []
    for item in old_issues:
        previous = request_review(item)
        job = claim()
        assert (job['issue'], job['requestId'], job['criteria']) == (item['id'], previous['id'], previous['criteria'])
        if item['number'] <= 3:
            assert [row['key'] for row in job['criteria']] == ['offline', 'assessment']
        else:
            assert [row['key'] for row in job['criteria']] == [
                'generation 1', 'generation 2', 'isolated encrypted recovery', 'assessment']
        findings = answer(job)
        snapshot = history(item)['request']
        assert snapshot['response']['findings'] == findings
        assert history(item)['state'] == 'answered'
        old_requests.append(snapshot)

    product_issue = create(1, '- [ ] Synthetic product check', target=product)
    product_request = request_review(product_issue, target=product)
    product_job = claim(target=product, token=product_runner)
    assert product_job['issue'] == product_issue['id']
    assert product_job['criteria'] == [dict(key='item-1', label='Synthetic product check'), ASSESSMENT]
    assert product_request['criteria'] == product_job['criteria']
    answer(product_job, target=product, token=product_runner)
    product_snapshot = history(product_issue, target=product)['request']
    print('PASS G1 existing #1-3 offline and #4 criteria, review findings and product checklist routing', flush=True)

    for token in (project_manager, system_writer):
        api(CATALOG_ROUTE, token=token, status=403)
        update(addition, token=token, status=403)
    api(CATALOG_ROUTE, target=product, status=403)
    update(addition, target=product, status=403)
    assert api(CATALOG_ROUTE) == initial
    print('PASS G2 system administrator and project roles both required, product catalog access denied', flush=True)

    for invalid in (
        dict(addition, content='!invalid base64!'),
        dict(addition, sha256='0' * 64),
        catalog_update(initial, b'{'),
        catalog_update(initial, catalog_bytes(extended).replace(b'"schema": 1', b'"schema": 1,"schema": 1')),
        catalog_update(initial, catalog_bytes(dict(extended, command='example'))),
        catalog_update(initial, catalog_bytes(dict(extended, schema=999))),
        catalog_update(initial, catalog_bytes(dict(extended, items=[*extended['items'], new_definition]))),
        catalog_update(initial, catalog_bytes(dict(document, items=[
            *document['items'], dict(new_definition, checks=[new_criterion, new_criterion])
        ]))),
    ):
        update(invalid, status=INVALID)
        assert api(CATALOG_ROUTE) == initial

    register(old_issues[3], initial['sha256'], status=403)
    uid = api('issue-agents')['owners'][0]['id']
    api('issue-agents', dict(revision=api('issue-agents')['revision'], owner=uid,
                            name='demiglace-pmo', permissions=[]), method='PUT')
    for n in range(5, number):
        create(n, review=False)
    added_issue = create(number)
    register(added_issue, initial['sha256'], status=409)
    assert history(added_issue)['total'] == 0 and not claim()['available']

    active = update(addition)
    assert active == api(CATALOG_ROUTE)
    assert (active['revision'], active['sha256'], sorted(active['numbers'])) == (
        1, addition['sha256'], sorted([*definitions, number]))
    for item, snapshot in zip(old_issues, old_requests):
        assert history(item, sequence=1)['request'] == snapshot
    assert history(product_issue, target=product)['request'] == product_snapshot
    update(addition, status=409)
    for wrong in (dict(action='claim'), dict(action='claim', catalogDigest=initial['sha256'])):
        api('review-runner', wrong, token=self_runner, status=409)
    register(added_issue, initial['sha256'], status=INVALID)
    assert api(CATALOG_ROUTE) == active
    assert history(added_issue)['total'] == 0 and not claim()['available']
    print('PASS G3 invalid content, duplicate numbers and keys, stale revision, unregistered PMO and digest mismatch rejected',
          flush=True)

    extra_numbers = [n for n in range(number + 1, number + 10000) if n not in definitions]
    extras = [dict(number=n, mode='development', scope='Synthetic',
                   checks=[dict(key=f'#{n} check1', label='Another synthetic check')])
              for n in extra_numbers[:2]]
    assert len(extras) == 2
    edited = deepcopy(dict(extended, items=[*extended['items'], extras[0]]))
    existing = next(entry for entry in edited['items'] if entry['number'] == 4)
    existing['checks'][0]['label'] += ' changed'
    deleted = dict(extended, items=[entry for entry in [*extended['items'], *extras] if entry['number'] != 4])
    for changed in (edited, deleted):
        update(catalog_update(active, catalog_bytes(changed)), status=INVALID)
        assert api(CATALOG_ROUTE) == active

    pending = request_review(added_issue)
    assert pending['criteria'] == expected_plan
    restored = update(dict(revision=active['revision'], sha256=initial['sha256'], restore=0))
    assert restored == dict(initial, revision=active['revision'] + 1)
    rewritten = dict(document, items=[*document['items'], dict(new_definition, checks=[
        dict(new_criterion, label='Changed after rollback')
    ])])
    update(catalog_update(restored, catalog_bytes(rewritten)), status=INVALID)
    assert api(CATALOG_ROUTE) == restored
    assert history(added_issue)['request'] == pending
    job = claim()
    assert (job['requestId'], job['criteria']) == (pending['id'], expected_plan)
    findings = answer(job)
    answered = history(added_issue)['request']
    assert answered['response']['findings'] == findings

    compose('restart', '--no-deps', '--timeout', '10', 'web')
    compose('up', '--wait', '--no-build', '--no-deps', 'web')
    assert api(CATALOG_ROUTE) == restored
    assert history(added_issue, sequence=1)['request'] == answered
    for item, snapshot in zip(old_issues, old_requests):
        assert history(item, sequence=1)['request'] == snapshot
    assert history(product_issue, target=product)['request'] == product_snapshot
    print('PASS G4 existing definitions immutable, rollback and restart preserve requested criteria and verdict history',
          flush=True)

    start = web_start()
    latest = update(dict(addition, revision=restored['revision']))
    assert latest == dict(active, revision=restored['revision'] + 1)
    assert register(added_issue, latest['sha256'])['count'] == 1
    formal = history(added_issue)
    assert formal['total'] == 2 and formal['state'] == 'pending'
    assert formal['request']['name'] == 'demiglace-pmo' and formal['request']['criteria'] == expected_plan
    assert not claim(target=product, token=product_runner)['available']
    job = claim()
    assert (job['project'], job['issue'], job['requestId'], job['criteria'], job['acceptanceArtifact']) == (
        project, added_issue['id'], formal['request']['id'], expected_plan, ARTIFACT)
    findings = answer(job, formal=True)
    accepted = history(added_issue)
    assert accepted['total'] == 2 and accepted['state'] == 'accepted'
    assert accepted['request']['response']['findings'] == findings
    assert accepted['request']['result']['evidence'] == PROOF
    assert history(added_issue, sequence=1)['request'] == answered
    done = api(issue_route(added_issue))['item']
    assert (done['state'], done['resolution'], done['revision'], done['fields']['remainingHours']) == (
        'done', 'accepted', added_issue['revision'] + 1, 0)
    assert not claim()['available'] and web_start() == start
    print('PASS G5 live catalog addition followed by PMO registration, full synthetic verdict and completion', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', action='store_true')
    args = parser.parse_args()
    name = 'dgtest' + UUID(os.environ['DG_TEST_UUID']).hex if args.scope else 'dgcatalog' + uuid4().hex
    env = dict(os.environ, DEMIGLACE_PORT='0')
    with TemporaryDirectory() as temp:
        override = Path(temp) / 'catalog-runners.json'

        def docker(*args):
            return subprocess.check_output(['docker', *args], cwd=ROOT, env=env, text=True).strip()

        def compose(*args):
            files = ['-f', 'compose.yaml']
            if override.exists():
                files.extend(['-f', str(override)])
            return docker('compose', '-p', name, *files, *args)

        def web_start():
            container = compose('ps', '-q', 'web')
            assert container
            return container, docker('inspect', '--format', '{{.State.StartedAt}}', container)

        def call(token, path='', body=None, *, method=None, status=200):
            request = Request(
                f'https://127.0.0.1:{port}/api/projects{path}',
                json.dumps(body).encode() if body is not None else None,
                {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token},
                method=method)
            try:
                response = client.open(request, timeout=15)
            except HTTPError as error:
                response = error
            with response:
                expected = (status,) if isinstance(status, int) else status
                data = response.read()
                assert response.status in expected, (
                    request.get_method(), path, response.status, expected, data[:500])
                if response.status == 200 and data:
                    return json.loads(data)

        def account(command, username):
            return compose('exec', '-T', 'web', 'dotnet', 'Demiglace.dll', 'user', command, username)

        try:
            compose('up', '--wait', '--build', 'web')
            port = compose('port', 'silverhamu', '8443').rsplit(':', 1)[1]
            tls = ssl.create_default_context(cadata=compose('exec', '-T', 'web', 'cat', '/vault/server.pem'))
            client = build_opener(ProxyHandler({}), HTTPSHandler(context=tls))
            owner = account('create-admin', 'owner')
            project_manager = account('create', 'project_manager')
            system_writer = account('create-admin', 'system_writer')
            project = call(owner, body=dict(name='Synthetic self development'))['id']
            product = call(owner, body=dict(name='Synthetic product'))['id']
            self_runner, product_runner = ('dj1.' + token_hex(32) for _ in range(2))
            product_binding = dict(project=product, actor=str(uuid4()),
                                   digest=sha256(product_runner.encode()).hexdigest())
            bindings = dict(DG_JUDGE_PROJECT=project, DG_JUDGE_ACTOR=str(uuid4()),
                            DG_JUDGE_DIGEST=sha256(self_runner.encode()).hexdigest(),
                            DG_JUDGE_PROJECTS=json.dumps([product_binding]))
            override.write_text(json.dumps({'services': {'web': {'environment': bindings}}}), encoding='utf-8')
            compose('up', '--wait', '--no-build', '--no-deps', 'web')
            exercise(call, compose, web_start, owner, project, product, self_runner, product_runner,
                     project_manager, system_writer)
        finally:
            compose('down', '-v', '--rmi', 'local')


if __name__ == '__main__':
    main()
