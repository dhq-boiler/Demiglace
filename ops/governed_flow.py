"""One isolated Windows fixture with synthetic principals and a simulated release."""
import base64
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def sha(data):
    return hashlib.sha256(data).hexdigest()


def prepare(f, title, body, acceptance, *, video=False, models=None):
    api, root, path = f.api, f.root, f.issue
    issue = path.split('/')[-1]
    people, clients = {}, {}
    if video:
        members = api(root + '/members')
        owner, = members['members'].values()
        api(root + '/members/' + owner['name'], dict(roles=owner['roles'], sensitive=['video'],
            revision=members['revision']), 'PUT', 204)
    for role, grant in [('builder', 'write'), ('supervisor', 'write'), ('judge', 'approve'),
                        ('one', 'legislate'), ('two', 'legislate'), ('audit', 'audit')]:
        name = 'fixture_' + role
        people[role] = f.compose('exec', '-T', 'web', 'dotnet', 'Demiglace.dll', 'user', 'create', name)
        rev = api(root + '/members')['revision']
        api(root + '/members/' + name, dict(roles=[grant], sensitive=[], revision=rev), 'PUT', 204)
        api(root + f'/accept?revision={rev+1}', {}, status=204, token=people[role])
        if role in ('builder', 'supervisor', 'judge'):
            clients[role] = api(root + '/clients', dict(name=role, model=models[role] if models else 'fixture-v1', minutes=30,
                                scopes=['govern'], issue=issue), token=people[role])
    seats = {role: c['client']['id'] for role,c in clients.items()}
    api(path + '/governance', dict(seats, revision=1), 'PUT')
    bills = root + '/requirements'
    voters = [v['id'] for v in api(bills, token=people['one'])['voters']]
    proposal = dict(title=title, body=body, acceptance=acceptance,
                    reason=title, issues=[issue], voters=voters, vetoes=[], quorum=2,
                    requiredYes=2, conflict=False, revision=0)
    bill = api(bills, proposal, token=people['one'])['id']
    mandate = bills + '/' + bill
    for role in ('one','two'):
        vote = api(mandate + '/votes', dict(revision=1, choice='yes', reason='試験票'), token=people[role])
    assert vote['status'] == 'approved'

    def agent(role, route, action, status=200, **args):
        return api('/' + route, dict(issue=issue, action=action, **args), status=status,
                   token=clients[role]['token'], integration=True)

    def court(action, **args):
        return agent('judge', 'judiciary', action, **args)

    def change(role, action):
        agent(role, 'governance', action, revision=api(path)['item']['revision'], reason=title)

    return people, clients, seats, proposal, bill, mandate, agent, court, change


def exercise(f):
    api, root, path = f.api, f.root, f.issue
    issue = path.split('/')[-1]
    people, clients, seats, proposal, bill, mandate, agent, court, change = prepare(
        f, '保存の実機受入', '空タイトルで保存できる', '例外なく保存済みになる', video=True)

    def claim():
        order = agent('supervisor','work','plan', revision=api(path)['item']['revision'],
                      wbs='gov-acceptance', tasks=['保存'], allowed=['src/'], denied=['src/private/'],
                      seconds=300, maxAttempts=1, maxCalls=5, maxTokens=100, maxYen=10)
        return agent('builder','work','claim',order=order['id'], version=order['version'])

    change('builder','start')
    checks = [dict(category='system', required=True, procedure='空のタイトルで保存', expected='保存済み')]
    for cat in ['unit','integration','regression','ux','accessibility','performance','security','device']:
        checks.append(dict(category=cat, required=False, reason='この試験は保存結果の照合のみ'))
    plan = court('lock', basis=court('basis')['basis'], checks=checks)['id']
    order = claim()
    stopped = agent('supervisor','work','cancel',order=order['id'],version=order['version'],reason='中断確認')
    closed = agent('builder','work','stopped',order=order['id'],version=stopped['version'])
    assert closed['state'] == 'cancelled'
    agent('builder','work','claim',409,order=order['id'],version=closed['version'])
    print('PASS governed order cancelled and latest claim refused', flush=True)

    clients['builder'] = api(root + '/clients', dict(name='replacement', model='fixture-v1',
        minutes=30, scopes=['govern'], issue=issue), token=people['builder'])
    seats['builder'] = clients['builder']['client']['id']
    api(path+'/governance',dict(seats, revision=api(path)['item']['revision']), 'PUT')
    trace = root + '/trace'
    def test_build(v, source, build, execute):
        raw = (Path('experiments/agent-poc') / source).read_bytes()
        assert sha(raw) == build
        order = claim()
        files = [dict(path='src/Program.cs', content=raw.decode('utf-8'))]
        agent('builder','work','submit', order=order['id'], version=order['version'], files=files,
              selfTest='固定ソースのハッシュ照合', tokens=0, yen=0, done=1)
        change('supervisor','review')
        delivery = court('inspect', plan=plan)
        assert sha(delivery['files'][0]['content'].encode()) == build
        protection = root + '/protection'
        if v == 2:
            policy = api(protection)['policy']
            temporary = api(protection, dict(policy, retentionSeconds=60), 'PUT')
        try:
            run = execute()
        finally:
            if v == 2:
                api(protection, dict(policy, revision=temporary['revision']), 'PUT')
        batch = api(f.queue(v))
        movie, = batch['movies']
        assert bool(movie['expires']) == (v == 2)
        assert run['deviceId'] == f.state['device'] and run['id'] == movie['id'] and movie['available']
        url = f.queue(v) + '/' + batch['batch']['id'] + '/runs/' + run['id'] + '/video'
        digest = sha(api(url))
        recipe = api(f.base + '/' + str(v))
        assert recipe['recipe']['environment']['buildHash'] == build
        trial = str(uuid4())
        evidence = json.dumps(dict(run=run['id'], recipe=recipe['digest'], build=build,
                              video=digest, verdict=run['verdict'], gap=movie['reason'])).encode()
        court('record', plan=plan, artifact=delivery['artifact'], category='system', trial=trial,
              environment='Windows VS Exp', observation=run['verdict'], counterexample='空タイトル',
              outcome='pass' if run['verdict']=='notReproduced' else 'fail',
              evidence=base64.b64encode(evidence).decode(), digest=sha(evidence))
        api(trace + '/links', {'from':dict(type='replay_run',id=run['id']),
                              'to':dict(type='trial',id=trial),'relation':'tests'})
        verdict = court('decide',plan=plan)
        assert verdict['trials'] == [trial]
        return verdict, run['id'], movie['file'], url, digest, movie['reason']

    failed = test_build(1,'Fixture/Program.cs',f.ORIGINAL,f.before)
    assert failed[0]['status'] == '不合格'
    request, = api(path + '/improvements')['items']
    change('judge','return')
    passed = test_build(2,'variants/fixed.cs',f.FIXED,f.fixed)
    assert passed[0]['status'] == '合格'
    api(path + '/improvements/' + request['id'] + '/resolve',
        dict(finding=passed[0]['id'],reason='実機で再確認'))
    assert api(root+'/dashboard')['percent']==100
    print('PASS same issue Windows failure, return, replacement and verification',flush=True)

    def journal():
        report = api(root+'/journal/export',{},token=people['audit'])
        rows = report['rows']
        assert rows[0]['digest'] == report['head']['digest']
        assert len(rows) == report['head']['sequence']
        assert all(a['entry']['previous']==b['digest'] for a,b in zip(rows,rows[1:]))
        assert not rows[-1]['entry']['previous']
        assert not any(c['token'] in json.dumps(report) for c in clients.values())
        return [row['entry'] for row in rows]

    assert not any(e['action']=='trace.release' for e in journal())
    release_data = dict(issue=issue, verdict=passed[0]['id'], tag='fixture-1.0',
                        approvalDigest=sha(b'simulated approval only'))
    release = api(trace+'/releases',release_data)
    assert release['artifact'] == passed[0]['artifact']
    bug = api(root+'/issues',dict(fields=dict(type='bug',title='試験用障害・空白だけのタイトル',
                                           foundVersion=release['tag'])))['id']
    incident = dict(issue=bug,release=release['id'],requirement=bill,revision=1)
    api(trace+'/incidents',dict(incident,revision=2),status=409)
    api(trace+'/incidents',incident)
    revised = api(mandate,dict(proposal,revision=1,issues=[issue,bug],body='空白のみの場合も例外なく保存する',
                          reason='障害 '+bug+' の受入条件追加', acceptance='空と空白だけの入力で保存済みになる'),
                  'PUT',token=people['two'])
    assert revised['status']=='pending' and not revised['ballots']
    assert api(root+'/dashboard')['percent'] is None
    api(trace+'/releases',dict(release_data,tag='fixture-2.0'),status=409)
    assert court('decide',plan=plan)['status']=='再審議'

    def edge(left,relation,right):
        for start,direction in [(left,'out'),(right,'in')]:
            graph = api(f'{trace}/{start[0]}/{start[1]}?direction={direction}&depth=1')
            assert any(e['from']==dict(type=left[0],id=left[1]) and e['relation']==relation
                       and e['to']==dict(type=right[0],id=right[1]) for e in graph['links']), (left,relation,right)

    published = ('release',release['id'])

    def verify():
        for v,(decision,run,file,url,digest,gap) in enumerate([failed,passed],1):
            trial = ('trial',decision['trials'][0])
            replay = ('replay_run',run)
            edge(('recipe_version',f'{issue}.{v}'),'executed_as',replay)
            edge(replay,'captures',('video',file))
            edge(replay,'tests',trial)
            edge(trial,'supports',('verdict',decision['id']))
            assert sha(api(url))==digest
        old = ('requirement_version',bill+'.1')
        new = ('requirement_version',bill+'.2')
        edge(('verdict',passed[0]['id']),'released',published)
        edge(published,'incident',('incident',bug))
        edge(('incident',bug),'affects',old)
        edge(old,'amended',new)
        edge(new,'specifies',('issue',bug))
        assert [e['target'] for e in journal() if e['action']=='trace.release']==[release['id']]
        assert not api(path+'/improvements')['current']['eligible']
    verify()
    f.compose('down')
    f.compose('up','--no-build','--wait','--wait-timeout','90')
    verify()
    print('PASS A18 A20 device to simulated release, incident and amendment both ways after restart',
          'recording flags:',failed[-1],passed[-1],flush=True)

    def recording(file, actor):
        graph = api(trace+'/video/'+file+'?direction=in&depth=1', token=actor)
        node, = [n for n in graph['nodes'] if n['type']=='video']
        return node

    expires = datetime.fromisoformat(api(f.queue(2))['movies'][0]['expires'])
    remaining = (expires - datetime.now(timezone.utc)).total_seconds()
    assert 0 < remaining <= 65
    reason = '隔離試験の録画削除'
    api(root+'/protection/'+failed[2], dict(reason=reason), status=204)
    time.sleep(remaining + 1)
    for record, expected, explanation in [(failed,'deleted',reason),(passed,'expired','保存期限満了')]:
        _,run,file,url,_,_ = record
        api(url,status=410)
        visible = recording(file,f.key)
        assert visible['availability']==expected and visible['reason']==explanation
        restricted = recording(file,people['audit'])
        assert restricted['availability']=='restricted' and not restricted.get('reason') and not restricted.get('version')
        edge(('replay_run',run),'captures',('video',file))
    edge(('verdict',passed[0]['id']),'released',published)
    assert not api(path+'/improvements')['current']['eligible']
    log = list(reversed(journal()))
    votes = [e for e in log if e['action']=='requirement.vote' and e['target']==bill]
    assert len(votes)==2 and len({v['actor'] for v in votes})==2
    assert {v['name'] for v in votes}=={'fixture_one','fixture_two'}
    decisions = [e for e in log if e['action']=='court.decide']
    assert [e['target'] for e in decisions[:2]]==[failed[0]['id'],passed[0]['id']]
    assert {e['name'] for e in decisions}=={'fixture_judge'}
    assert not {v['actor'] for v in votes} & {d['actor'] for d in decisions}
    actions = [e['action'] for e in log]
    expected = ['requirement.propose','requirement.vote','requirement.vote','work.cancel','work.stopped',
                'court.decide','governance.return','court.decide','cycle.resolve','trace.release',
                'trace.incident','requirement.amend','court.decide']
    assert [a for a in actions if a in expected]==expected
    api(mandate+'/votes',dict(revision=2,choice='yes',reason='禁止'),status=403,token=people['audit'])
    print('PASS A21 audit-only principal reconstructed votes, cancellation, decisions, release and amendment')
    print('PASS A18 archived graph retains links and distinguishes deleted, expired and restricted recordings',flush=True)

