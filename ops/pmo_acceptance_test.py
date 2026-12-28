"""PMO intake, independent runner receipts and fail-closed completion on the synthetic HTTPS stack."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from unittest.mock import patch


def exercise_terminology_retry(call, base, owner, post, ident, suite, config):
    """A held #93 stays in history and only a fresh, complete receipt can release it."""
    from justice_runner import once, verified_log

    def api(route, data=None, status=200, method=None):
        return call(owner,base+'/'+route,data,status,method)

    doc=api('constitution')
    api('constitution',dict(revision=doc['latest'],reason='synthetic',principles='PMO',quorum=2,
        requiredYes=1,separateAuthor=False,policyRevision=doc['policy']['revision'],
        mandatory=doc['policy']['mandatory'],pmoAcceptance=True),method='PUT')
    root='issues/'+ident
    for revision,action in enumerate(('start','review'),1):
        api(root+'/transition',dict(revision=revision,action=action))
    history=root+'/rechecks'
    def enroll(sequence,artifact):
        target=dict(issue=ident,number=93,revision=3,entries=0,sequence=sequence)
        data=dict(artifact=artifact,targets=[target],charterRevision=api('constitution')['latest'],
                  flowRevision=api('issue-flow')['revision'],controlRevision=api('automation')['revision'])
        assert api('pmo/intake',data)['count']==1
        api('pmo/intake',data,409)
    keys=['IPA labels','IPA history','IPA vocabulary','assessment']
    prior='a'*64
    enroll(0,prior)
    job=post(dict(action='claim'))
    assert job['issue']==ident and [c['key'] for c in job['criteria']]==keys
    findings=[dict(key=k,status='pass' if k!='assessment' else 'inconclusive',evidence='合成の旧回答') for k in keys]
    post(dict(action='answer',requestId=job['requestId'],issue=ident,artifact=prior,
              report='合成の旧回答。定型文の根拠不足',outcome='inconclusive',findings=findings))
    before=api(history)['request']
    assert before['result']['state']=='inconclusive' and api(root)['item']['state']=='review'
    assert not post(dict(action='claim'))['available']
    enroll(1,config['sha256'])
    with patch('justice_ai.codex',return_value=dict(outcome='pass',summary='合成総合評価')) as model:
        assert once(post,suite,config)=='pass'
        model.assert_called_once()
    latest=api(history)
    request=latest['request']
    answer=request['response']
    assert latest['total']==2 and latest['state']=='accepted' and request['id']!=before['id']
    assert api(history+'?sequence=1')['request']==before
    assert request['name']=='demiglace-pmo' and answer['account']=='demiglace-justice'
    assert [f['key'] for f in answer['findings']]==keys and all(f['status']=='pass' for f in answer['findings'])
    proof=verified_log(suite,93,request['id'],config['sha256'],answer['report'])
    assert proof and proof==request['result']['evidence']
    raw=(suite.parent/'evidence'/(proof+'.log')).read_text(encoding='utf8')
    def observations(text):
        return [line for line in text.splitlines() if line.startswith('PASS ')]
    facts=model.call_args.args[1]
    lines=observations(facts)
    assert lines==observations(raw) and len(lines)==7 and lines[-1]=='PASS review scope 93'
    assert 'PASS 7行' in answer['report'] and '未分類0行' in facts
    assert '期待「' in facts and '画面「' in facts and '出力「' in facts
    item=api(root)['item']
    assert item['resolution']=='accepted' and item['revision']==4 and item['fields']['remainingHours']==0
    assert not post(dict(action='claim'))['available']
    print('PASS #93 held 3/4 preserved, seven observations match verified log, simulated reassessment 4/4 accepted once',flush=True)


def exercise_acceptance(call, base, compose, post, owner, issue, extra, port, folder):
    from justice_runner import once, fingerprint

    def api(route, data=None, status=200, method=None, user=owner):
        return call(user, base + '/' + route, data, status, method)

    def claim():
        return post(dict(action='claim'))

    root = 'issues/' + issue
    audit = compose('exec','-T','web','dotnet','Demiglace.dll','user','create','auditor')
    api('members/auditor', dict(revision=1, roles=['audit'], sensitive=[]), 204, 'PUT')
    api('accept?revision=2', {}, 204, user=audit)
    agent = api('issue-agents')['owners'][0]['id']
    api('issue-agents',dict(revision=0,owner=agent,name='demiglace-pmo',permissions=[]),method='PUT')
    first = api('constitution')
    def amend():
        doc=api('constitution')
        api('constitution',dict(revision=doc['latest'],reason='synthetic',principles='PMO',quorum=2,
            requiredYes=1,separateAuthor=False,policyRevision=doc['policy']['revision'],
            mandatory=doc['policy']['mandatory'],pmoAcceptance=True),method='PUT')
    suite=folder/'acceptance'/'suite'
    shutil.copytree('experiments/governance',suite/'experiments/governance',ignore=shutil.ignore_patterns('__pycache__'))
    digest=fingerprint(suite)
    def target(ident):
        path='issues/'+ident
        item=api(path)['item']
        review=api(path+'/rechecks')
        return dict(issue=ident,number=item['number'],revision=item['revision']+(item['state']=='working'),
                    entries=review['entries'],sequence=review['total'])
    def release(*targets):
        return dict(artifact=digest,targets=targets,controlRevision=api('automation')['revision'],
                    flowRevision=api('issue-flow')['revision'],charterRevision=api('constitution')['latest'])
    def enroll(ident):
        data=release(target(ident))
        assert api('pmo/intake',data)['count']==1
        api('pmo/intake',data,409)
    def respond(job,outcome='pass',**extra_fields):
        body=dict(action='answer',requestId=job['requestId'],issue=job['issue'],artifact=digest,
                  evidence='d'*64,report='検証ログ SHA-256 '+'d'*64,outcome=outcome,
                  findings=[dict(key=c['key'],status=outcome,evidence='fixture') for c in job['criteria']])
        post({**body,**extra_fields})
        return body
    assert first['document']['pmoAcceptance'] is False
    api('pmo/intake',release(target(issue)),409)
    amend()
    before=api(root+'/rechecks')
    assert before['total']==4 and before['state']=='answered' and not claim()['available']
    fresh=target(issue)
    api('pmo/intake',release(fresh),403,user=audit)
    api('pmo/intake',release(fresh,fresh),400)
    api('pmo/intake',release(fresh,target(extra)),409)
    for field in ('revision','sequence','number','entries'):
        api('pmo/intake',release({**fresh,field:fresh[field]+1}),409)
    assert api(root+'/rechecks')==before and not claim()['available']
    print('PASS opt-in, old answers unchanged, auditor, unmapped check and stale or mixed intake denied',flush=True)

    for result,override in [('fail',{}),('inconclusive',{}),('pass',dict(evidence=None)),('pass',dict(artifact='f'*64))]:
        enroll(issue)
        job=claim()
        assert job['acceptanceArtifact']==digest
        respond(job,result,**override)
        assert api(root)['item']['state']=='review'
        assert api(root+'/rechecks')['request']['result']['state']==('fail' if result=='fail' else 'inconclusive')
    print('PASS failure, inconclusive, missing proof and changed artifact cannot close',flush=True)
    enroll(issue)
    live=claim()
    api(root+'/comments',dict(text='new material'))
    assert api(root+'/rechecks')['state']=='outdated' and not claim()['available']
    call_invalid=dict(action='check',issue=issue,requestId=live['requestId'])
    try:
        post(call_invalid)
    except Exception as e:
        from justice_runner import ReviewCancelled
        assert isinstance(e,ReviewCancelled)
    else:
        raise AssertionError('stale acceptance')
    enroll(issue)
    claim()
    amend()
    assert api(root+'/rechecks')['state']=='outdated' and not claim()['available']
    enroll(issue)
    claim()
    api('automation',dict(action='stop',revision=0))
    assert api(root+'/rechecks')['state']=='cancelled'
    api('pmo/intake',release(target(issue)),409)
    api('automation',dict(action='resume',revision=1))
    assert not claim()['available'] and api(root)['item']['state']=='review'
    print('PASS comments, charter amendment and emergency stop invalidate each outstanding PMO request',flush=True)

    def ticket(deps):
        ident=api('issues',dict(fields=dict(title='PMO',dependencies=deps,remainingHours=4)))['id']
        api('issues/'+ident+'/transition',dict(action='start',revision=1))
        enroll(ident)
        assert not claim()['available']
        api('issues/'+ident+'/transition',dict(action='review',revision=2))
        return 'issues/'+ident
    blocked=ticket([issue])
    respond(claim())
    assert api(blocked+'/rechecks')['request']['result']['state']=='dependency'
    assert api(blocked)['item']['state']=='review'
    registered=ticket([])
    job=claim()
    respond(job)
    check=api(registered)['item']
    assert check['state']=='done' and check['resolution']=='accepted' and check['fields']['remainingHours']==0
    assert api(registered+'/rechecks')['state']=='accepted' and not claim()['available']
    print('PASS a pre-registered review triggers once, dependencies hold, successful release sets zero hours',flush=True)

    def start(**fields):
        ident=api('issues',dict(fields=dict(title='Reserved',**fields)))['id']
        api('issues/'+ident+'/transition',dict(action='start',revision=1))
        return ident
    own=start(assignee=agent,agentName='demiglace-pmo')
    api('pmo/intake',release(target(own)),409)
    for drift in ('comment','edit'):
        ident=start()
        path='issues/'+ident
        enroll(ident)
        if drift=='edit':
            api(path,dict(revision=2,fields=dict(title='Changed')),method='PUT')
        else:
            api(path+'/comments',dict(text='New timeline entry'))
        api(path+'/transition',dict(action='review',revision=3 if drift=='edit' else 2))
        assert api(path+'/rechecks')['total']==0 and not claim()['available']
    print('PASS PMO self-assignment refused, edited issue or new comment prevents a reserved request',flush=True)

    enroll(issue)
    config=dict(versions={issue:[2,3]},sha256=digest)
    with patch('justice_ai.codex',return_value={'outcome':'pass','summary':'合成評価'}) as model:
        assert once(post,suite,config)=='pass'
        model.assert_called_once()
    latest=api(root+'/rechecks')
    saved=latest['request']
    assert saved['name']=='demiglace-pmo' and saved['response']['account']=='demiglace-justice'
    assert latest['state']=='accepted' and saved['result']['completedRevision']==4
    assert api(root+'/rechecks?sequence=4')['request']==before['request']
    assert api(root)['item']['resolution']=='accepted' and not claim()['available']
    assert api(blocked)['item']['state']=='review'
    from justice_runner import verified_log
    answer=saved['response']
    proof=saved['result']['evidence']
    assert verified_log(suite,2,saved['id'],digest,answer['report'])==proof
    assert verified_log(suite,2,job['requestId'],digest,answer['report']) is None
    assert verified_log(suite,1,saved['id'],digest,answer['report']) is None
    log=suite.parent/'evidence'/(proof+'.log')
    original=log.read_bytes()
    log.write_bytes(original+b'changed')
    assert verified_log(suite,2,saved['id'],digest,answer['report']) is None
    log.write_bytes(original)
    print('PASS replay from another request, wrong ticket and modified log refused',flush=True)
    actions=[r['entry'] for r in api('journal/export',{},user=audit)['rows'] if r['entry']['target']==issue]
    assert len([x for x in actions if x['action']=='pmo.accept'])==1
    assert any(x['action']=='pmo.assess' and saved['result']['evidence'] in x['outcome'] for x in actions)
    assert any(x['action']=='pmo.enroll' and x['actor']==agent for x in actions)
    assert any(x['action']=='pmo.request' and x['actor'] is None for x in actions)
    print('PASS independent offline tests, proof digest, simulated AI, old history, PMO receipt and audit chain',flush=True)
    subprocess.run(['node','ops/justice_ux.cjs'],input=json.dumps(dict(port=port,key=owner,issue=issue,acceptance=True)).encode(),
                   env=dict(os.environ,NODE_PATH=str(Path('artifacts/ui/node_modules').resolve())),check=True,timeout=55)
