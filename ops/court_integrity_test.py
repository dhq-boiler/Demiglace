"""A damaged sealed file must invalidate the decision even after an earlier pass."""
import base64
import hashlib
import json
import urllib.error
import urllib.request
import uuid


def court_integrity(call,compose,owner,key,project,path,issue,judge,port,tls,legislator,mandate):
    auditor=key('court_audit')
    call(owner,project+'/members/court_audit','PUT',dict(roles=['audit'],sensitive=[],revision=9),204)
    call(auditor,project+'/accept?revision=10','POST',expect=204)
    def court(action,expected=200,**fields):
        req=urllib.request.Request(f'https://127.0.0.1:{port}/api/integration/judiciary',
            json.dumps(dict(issue=issue,action=action,**fields)).encode(),
            {'Authorization':'Bearer '+judge['token'],'Content-Type':'application/json'})
        try:
            result=urllib.request.urlopen(req,context=tls,timeout=10)
        except urllib.error.HTTPError as error:
            result=error
        with result:
            assert result.status==expected,(action,result.status,expected)
            return json.load(result)

    basis=court('basis')['basis']
    categories='unit integration system regression ux accessibility performance security device'.split()
    checks=[dict(category=c,required=False,reason='合成試験の対象外') for c in categories]
    court('lock',422,basis=basis,checks=checks)
    checks[0].update(required=True,procedure='入力を確認',expected='updated',reason='')
    court('lock',403,basis=basis,checks=checks)
    checks[2].update(required=True,procedure='出力を確認',environment='local',expected='updated',reason='')
    court('lock',400,basis=basis,checks=checks[:-1]+[checks[0]])
    plan=court('lock',basis=basis,checks=checks)['id']
    assert court('decide',plan=plan)['status']=='判定不能'
    delivery=court('inspect',plan=plan)
    assert delivery['files']==[{'path':'src/a.txt','content':'updated'}]
    assert 'selfTest' not in delivery
    trial=dict(plan=plan,artifact=delivery['artifact'],category='system',trial=str(uuid.uuid4()),
               environment='local',observation='updated',counterexample='no old text',outcome='pass')
    def submit(content,expected=200):
        return court('record',expected,**trial,evidence=base64.b64encode(content).decode(),
                     digest=hashlib.sha256(content).hexdigest())
    trial['environment']='wrong'
    submit(b'wrong environment',409)
    trial['environment']='local'
    first=submit(b'system output')
    call(owner,project+'/attachments/'+first['file'],expect=403)
    trial['category']='unit'
    submit(b'same trial',409)
    trial['trial']=str(uuid.uuid4())
    submit(b'unit output')
    passed=court('decide',plan=plan)
    assert passed['status']=='合格'
    from cycle_test import cycle_test
    damaged=cycle_test(call,owner,legislator,auditor,project,path,issue,passed,delivery,mandate,port)
    target='/attachments/'+str(uuid.UUID(project[1:]))+'-'+str(uuid.UUID(first['file']))
    compose('exec','-T','web','sh','-ec','cp "$1" "$1.test"; printf invalid > "$1"','test',target)
    try:
        damaged(first['file'])
        broken=court('decide',plan=plan)
        assert broken['status']=='判定不能' and broken['missing']==['system']
    finally:
        compose('exec','-T','web','mv',target+'.test',target)
    history=call(auditor,path+'/findings')
    assert [item['status'] for item in history['items']]==['判定不能','合格','判定不能']
    assert 'updated' not in json.dumps(history)
    assert call(owner,path)['item']['state']=='review'
    policy=project+'/issues/court-policy'
    call(auditor,policy,expect=403)
    call(owner,policy,'PUT',dict(revision=0,mandatory=['security']),400)
    call(owner,policy,'PUT',dict(revision=0,mandatory=['system','security']))
    assert court('decide',plan=plan)['status']=='判定不能'
    revised=court('lock',basis=court('basis')['basis'],checks=[
        dict(c,required=True,procedure='確認',expected='正常') if c['category']=='security' else c for c in checks])
    court('inspect',409,plan=revised['id'])
    assert court('decide',plan=revised['id'])['status']=='判定不能'
    print('PASS G04/G05 mandatory coverage, unique trials, sealed corruption, policy change and auditor history')
    def persisted():
        history=call(auditor,path+'/findings')
        assert history['historical'] and history['total']==8
        assert history['items'][0]['status']=='再審議' and history['items'][4]['reason']=='policy_changed'
        assert history['items'][6]['status']=='合格'
        rows=call(auditor,project+'/journal/export','POST')['rows']
        assert all(a['entry']['previous']==b['digest'] for a,b in zip(rows,rows[1:]))
        actions={row['entry']['action'] for row in rows}
        assert {'court.policy','court.lock','court.inspect','court.record','court.decide'}<=actions
        encoded=json.dumps(rows,ensure_ascii=False)
        for private in (judge['token'],'unit failed','no old text','出力を確認','updated'):
            assert private not in encoded
        print('PASS G05 immutable historical findings and private audit chain after restart')
    def replacement():
        plan_id=revised['id']
        data=court('inspect',plan=plan_id)
        assert data['artifact']!=delivery['artifact']
        trial.update(plan=plan_id,trial=str(uuid.uuid4()))
        submit(b'old result',409)
        trial.update(artifact=data['artifact'],outcome='fail')
        submit(b'unit failed')
        partial=court('decide',plan=plan_id)
        assert partial['status']=='判定不能' and partial['failed']==['unit']
        assert set(partial['missing'])=={'system','security'}
        for category in ['system','security']:
            trial.update(trial=str(uuid.uuid4()),category=category,outcome='pass')
            submit(category.encode())
        failed=court('decide',plan=plan_id)
        cycle=call(owner,path+'/improvements')
        assert cycle['items'][0]['kind']=='fix' and not cycle['current']['eligible']
        assert failed['status']=='不合格' and failed['failed']==['unit']
        assert call(owner,path)['item']['state']=='review'
        return lambda: court('decide',plan=plan_id)
    return persisted,replacement

