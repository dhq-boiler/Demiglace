import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess as sp
import sys
import tempfile
import uuid
from urllib.error import HTTPError
from urllib.request import Request,urlopen


name='dgtest'+uuid.UUID(os.environ['DG_TEST_UUID']).hex if '--scope' in sys.argv else 'dgagent'+uuid.uuid4().hex
env=dict(os.environ,DEMIGLACE_PORT='0')
root=Path(__file__).resolve().parents[1]
override=None

def compose(*args):
    files=['-f','compose.yaml']
    if override: files+=['-f',str(override)]
    return sp.check_output(['docker','compose','-p',name,*files,*args],env=env,text=True,cwd=root).strip()


def call(key,path,body=None,status=200,method=None):
    headers={'Content-Type':'application/json'}
    if key:headers['Authorization']='Bearer '+key
    req=Request(url+path, json.dumps(body).encode() if body is not None else None,headers,method=method)
    try:
        res=urlopen(req,context=tls,timeout=15)
    except HTTPError as e:
        res=e
    with res:
        assert res.status==status,(path,res.status,status)
        return json.load(res) if status==200 else None


try:
    compose('up','--build','--wait','web')
    port=compose('port','silverhamu','8443').rsplit(':',1)[1]
    url='https://127.0.0.1:'+port+'/api/projects'
    tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
    owner=compose('exec','-T','web','dotnet','Demiglace.dll','user','create-admin','owner')
    project=call(owner,'',{'name':'Synthetic'})['id']
    base='/'+project
    other=compose('exec','-T','web','dotnet','Demiglace.dll','user','create','other')
    call(owner,base+'/members/other',dict(roles=['read'],revision=1,sensitive=[]),204,'PUT')
    call(other,base+'/accept?revision=2',{},204)
    if '--replay-stop' in sys.argv:
        import time
        from device_test import enroll
        def api(token,path,method='GET',body=None,expect=200):
            return call(token,path,body,expect,method)
        device,sign=enroll(api,owner,base)
        lease=str(uuid.uuid4())
        run=str(uuid.UUID(int=0))
        def send(action,sequence=0,**fields):
            command=dict(action=action,lease=lease,run=run,sequence=sequence,**fields)
            return call(None,'/runner/probe',sign('fixture',command=command))
        agent=dict(id=str(uuid.uuid4()),model='local:test',digest='b'*64)
        send('registerAI',agent=agent)
        issue=call(owner,base+'/issues',dict(fields=dict(title='停止確認')))
        recipes=base+'/issues/'+issue['id']+'/recipes'
        call(owner,recipes+'/draft',dict(generation=0,recipe=call(owner,recipes+'/fixture')),method='PUT')
        published=call(owner,recipes+'/publish',dict(generation=1))
        batch=call(owner,recipes+'/1/queue',dict(requestId=str(uuid.uuid4()),count=1,
                   digest=published['digest'],agentId=agent['id'],deviceId=device))
        lease=str(uuid.uuid4())
        job=send('claim',supportsAI=True)
        run=job['run']['id']
        control=base+'/automation'
        assert call(owner,control)['pendingReplays']==[]
        def screen(phase):
            sp.run(['node','ops/issue_agents_ux.cjs'],input=json.dumps(dict(port=port,key=owner,request=phase)).encode(),
                   env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=45)
        screen('stop')
        assert 'pendingReplays' not in call(other,control)
        admin=compose('exec','-T','web','dotnet','Demiglace.dll','user','create-admin','separate')
        separate=call(admin,'',dict(name='Separate'))['id']
        assert not call(admin,'/'+separate+'/automation')['pendingReplays']
        compose('restart','web')
        compose('up','--wait','--no-recreate','web')
        until=time.monotonic()+45
        while True:
            snapshot=call(owner,control)
            row,=snapshot['pendingReplays']
            assert not snapshot['stopped'] and row['issueNumber']==issue['number'] and row['number']==batch['number']
            assert row['deviceName']=='検査機' and row['version']==1
            if row['state']=='blocked':break
            assert time.monotonic()<until and row['state']=='stopping'
            time.sleep(1)
        screen('blocked')
        assert send('released',1)['state']=='cancelled'
        assert call(owner,control)['pendingReplays']==[]
        screen('released')
        print('PASS replay pending across resume, restart and lease expiry until signed release')
        sys.exit(0)
    if '--display' in sys.argv:
        path=base+'/members/other'
        edit=dict(roles=['read'],revision=3,sensitive=[],displayName='表示')
        call(other,path,edit,403,'PUT')
        for value in ['a'*65,'a\nb']:
            call(owner,path,dict(edit,displayName=value),400,'PUT')
        grant=call(owner,base+'/members')['members']
        uid=next(k for k,v in grant.items() if v['name']=='other')
        issued=call(other,base+'/clients',dict(name='existing',scopes=['read'],minutes=5))
        item=call(owner,base+'/issues',dict(fields=dict(title='Assigned',assignee=uid)))
        second='/'+call(owner,'',dict(name='Separate'))['id']
        call(owner,second+'/members/other',dict(roles=['read'],revision=1,sensitive=[]),204,'PUT')
        call(other,second+'/accept?revision=2',{},204)
        sp.run(['node','ops/display_name_ux.cjs'],input=json.dumps(dict(port=port,key=owner,project=project)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=60)
        call(owner,path,edit,409,'PUT')
        after=call(owner,base+'/members')['members']
        assert after[uid]==dict(grant[uid],displayName='テスト <img>')
        assert not call(owner,second+'/members')['members'][uid].get('displayName')
        assert call(other,base+'/issues')['items'][0]['assigneeName']=='テスト <img>（@other）'
        row=call(owner,base+'/timeline/members')['events'][0]
        assert row['action']=='display-name' and row['target']=='other' and row['grant']==after[uid]
        req=Request(url.removesuffix('/projects')+'/integration/issues',headers={'Authorization':'Bearer '+issued['token']})
        with urlopen(req,context=tls,timeout=10) as response: assert response.status==200
        print('PASS display identity: same user, rights, client token, history, project isolation, stale and invalid denied')
        compose('up','-d','--force-recreate','--no-deps','--no-build','--wait','web')
        assert call(owner,base+'/members')['members']==after
        call(owner,path,dict(roles=['write'],revision=4,sensitive=[]),204,'PUT')
        assert call(owner,base+'/members')['members'][uid]['displayName']=='テスト <img>'
        call(owner,path,dict(edit,revision=5,roles=['write'],displayName=''),204,'PUT')
        assert call(other,base+'/issues')['items'][0]['assigneeName']=='other'
        print('PASS display persistence: restart, legacy role update and clear')
        print('PASS review scope 92')
        sys.exit(0)
    if '--member-history' in sys.argv:
        path=base+'/timeline/members'
        call(other,path,status=403)
        for account_name,role in [('viewer','read'),('auditor','audit')]:
            token=compose('exec','-T','web','dotnet','Demiglace.dll','user','create',account_name)
            rev=call(owner,base+'/members')['revision']
            call(owner,base+'/members/'+account_name,dict(revision=rev,roles=[role],sensitive=[]),204,'PUT')
            call(token,path,status=404)
            call(token,base+'/accept?revision='+str(rev+1),{},204)
            if account_name=='viewer': viewer=token
            else: auditor=token
        for rev in range(7,25):
            call(owner,base+'/members/other',dict(revision=rev,roles=['read' if rev%2 else 'write'],sensitive=[]),204,'PUT')
        call(owner,base+'/members/other?revision=25',status=204,method='DELETE')
        call(other,path,status=404)
        call(owner,path+'?before=27',status=400)
        page=call(auditor,path)
        assert page==call(owner,path) and page['more']
        tail=call(auditor,path+'?before=7')
        assert not tail['more']
        rows=page['events']+tail['events']
        assert [r['revision'] for r in rows]==list(range(26,0,-1))
        assert rows[0]['action']=='revoke' and rows[0]['target']=='other' and rows[0]['previous']['roles']==['write']
        assert rows[1]['previous']['roles']==['read'] and rows[1]['grant']['roles']==['write']
        assert rows[-3]['actor']=='other' and rows[-3]['previous']['pending'] and not rows[-3]['grant']['pending']
        print('PASS member timeline audit: permissions, former member, before and after, stable cursor')
        sp.run(['node','ops/member_history_ux.cjs'],input=json.dumps(dict(port=port,key=owner,reader=viewer,auditor=auditor,project=project)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=75)
        compose('up','-d','--force-recreate','--no-deps','--no-build','--wait','web')
        assert call(auditor,path)==page
        print('PASS member timeline restart')
        print('PASS review scope 91')
        sys.exit(0)
    if '--shortcuts' in sys.argv:
        sp.run(['node','ops/shortcut_ux.cjs'],input=json.dumps(dict(port=port,key=owner,project=project,save='--scope' not in sys.argv)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=100)
        print('PASS review scope 87')
        sys.exit(0)
    if '--notice' in sys.argv:
        sp.run(['node','ops/notice_ux.cjs'],input=json.dumps(dict(port=port,key=owner,project=project,save='--scope' not in sys.argv)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=95)
        print('PASS review scope 86')
        sys.exit(0)
    if '--project-name' in sys.argv:
        from concurrent.futures import ThreadPoolExecutor
        history=base+'/timeline'
        def rename(value,revision,status=200,user=owner):
            return call(user,base+'/name',dict(name=value,revision=revision),status,'PUT')
        issue=call(owner,base+'/issues',dict(fields=dict(title='Stable')))
        assert call(other,history)['events'][0]['name']=='Synthetic'
        rename('Denied',0,403,other)
        for value in [' ','Synthetic','x'*81,'a\nb']:
            rename(value,0,400)
        outsider=compose('exec','-T','web','dotnet','Demiglace.dll','user','create','outsider')
        call(outsider,history,status=404)
        rename('Wrong',0,404,outsider)
        call(owner,base+'/members/outsider',dict(roles=['read'],revision=3,sensitive=[]),204,'PUT')
        call(outsider,history,status=404)
        sp.run(['node','ops/project_name_ux.cjs'],input=json.dumps(dict(port=port,key=owner,reader=other,project=project,save='--scope' not in sys.argv)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=75)
        logo=base+'/logo'
        current=call(other,logo)
        assert current['revision']==3 and len(current['pixels'])==49152
        remove=dict(revision=3,remove=True)
        call(other,logo,remove,403,'PUT')
        call(outsider,logo,status=404)
        call(outsider,logo,remove,404,'PUT')
        call(owner,logo,dict(revision=3,pixels='YWJj'),400,'PUT')
        call(owner,logo,dict(revision=2,remove=True),409,'PUT')
        assert call(other,logo)==current
        print('PASS project logo rights: reader, pending, malformed, stale and invitation preserved')
        call(outsider,base+'/accept?revision=4',{},204)
        rename('conflict',0,409)
        def race(value):
            try:
                return rename(value,1)['revision']
            except AssertionError as exc:
                if exc.args[0]==(base+'/name',409,200): return 409
                raise
        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(race,['A','B']))==[2,409]
        print('PASS project name rights: reader, outsider, pending, invalid, stale and concurrent changes')
        for i in range(2,20): rename('updated'+str(i),i)
        compose('up','-d','--force-recreate','--no-deps','--no-build','--wait','web')
        data=call(other,history)
        assert data['more'] and data['name']=='updated19'
        assert [x['revision'] for x in data['events']]==list(range(20,0,-1))
        original=call(other,history+'?before=1')
        assert not original['more'] and original['events'][0]['name']=='Synthetic'
        assert call(other,base+'/issues')['items'][0]['id']==issue['id']
        print('PASS project name persistence: timeline pagination, original name, project and issue identity after restart')
        assert call(other,logo)==current
        assert call(owner,logo,remove,method='PUT')['revision']==4
        assert not call(other,logo).get('pixels')
        print('PASS project logo persistence: rename and restart, removal confirmed by reader')
        print('PASS review scope',90 if '--logo' in sys.argv else 85)
        sys.exit(0)
    if '--charter' in sys.argv:
        path=base+'/constitution'
        assert call(owner,path)['latest']==0
        sp.run(['node','ops/constitution_ux.cjs'],input=json.dumps(dict(port=port,key=owner,reader=other,project=project)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=75)
        now=call(owner,path)
        assert now['latest']==2 and now['policy']['mandatory']==['security','system']
        data=dict(revision=2,principles='案',reason='検査',quorum=2,requiredYes=2,separateAuthor=True,
                  policyRevision=1,mandatory=['security','system'])
        call(other,path,data,403,'PUT')
        call(owner,path,dict(data,revision=1),409,'PUT')
        call(owner,path,dict(data,policyRevision=0),409,'PUT')
        call(owner,path,dict(data,mandatory=['system']),400,'PUT')
        call(owner,path,dict(data,quorum=1),400,'PUT')
        foreign=call(owner,'',dict(name='Separate'))['id']
        assert call(owner,'/'+foreign+'/constitution')['latest']==0
        call(other,'/'+foreign+'/constitution',status=404)
        print('PASS charter permissions: writer isolation, concurrent edits, protected tests and projects')
        for person in ('owner','other','third','fourth'):
            rev=call(owner,base+'/members')['revision']
            if person in ('third','fourth'):
                voter=compose('exec','-T','web','dotnet','Demiglace.dll','user','create',person)
            roles=['legislate']+(['manage','environment','read'] if person=='owner' else [])
            call(owner,base+'/members/'+person,dict(roles=roles,revision=rev,sensitive=[]),204,'PUT')
            if person in ('third','fourth'):
                call(voter,base+'/accept?revision='+str(rev+1),{},204)
        voters={g['name']:k for k,g in call(owner,base+'/members')['members'].items()}
        bills=base+'/requirements'
        proposal=dict(title='適用条件',body='基本',acceptance='検証',reason='実証',issues=[],quorum=2,
                      requiredYes=2,vetoes=[],conflict=False,revision=0,voters=[voters[k] for k in ['other','third','fourth']])
        call(owner,bills,dict(proposal,requiredYes=1),422)
        call(owner,bills,dict(proposal,voters=list(voters.values())),422)
        first=call(owner,bills,proposal)
        assert first['charterRevision']==2
        call(owner,path,dict(data,quorum=3),method='PUT')
        assert call(owner,bills+'/'+first['id'])['charterRevision']==2
        call(owner,bills,proposal,422)
        call(owner,bills+'/'+first['id'],dict(proposal,revision=1),422,'PUT')
        assert call(owner,bills,dict(proposal,quorum=3))['charterRevision']==3
        compose('up','-d','--force-recreate','--no-deps','--no-build','--wait','web')
        assert call(owner,path)['latest']==3 and call(owner,path+'?revision=1')['document']['reason']=='制定'
        print('PASS charter rules: quorum, votes, separation, pinned revision and restart')
        history=path+'/history'
        after=call(other,history)
        assert [item['revision'] for item in after['items']]==[3,2,1]
        assert after['items'][0]['previous']['quorum']==2 and after['items'][0]['terms']['quorum']==3
        assert after['items'][1]['textChanged'] and 'principles' not in after['items'][1]
        assert call(owner,'/'+foreign+'/constitution/history')['items']==[]
        call(other,'/'+foreign+'/constitution/history',status=404)
        for n in (0,-1,4):
            call(owner,history+'?before='+str(n),status=400)
        for n in range(3,12):
            call(owner,path,dict(data,quorum=3,revision=n,reason='履歴 '+str(n)),method='PUT')
        recent=call(other,history)
        assert [row['revision'] for row in recent['items']]==list(range(12,2,-1))
        assert not recent['items'][0]['textChanged'] and recent['before']==3
        older=call(other,history+'?before=3')
        assert [row['revision'] for row in older['items']]==[2,1] and not older.get('before')
        if os.environ.get('DG_PROJECT_REVIEW')=='104':
            print('PASS #104 permissions: 未制定では0件、未所属404、履歴の取得位置0・負数・最新超過400。')
            print('PASS #104 versions: 再起動後の第2版から第3版への定足数2→3人を確認。12版を10件と2件に分けて連続取得。')
        sp.run(['node','ops/constitution_ux.cjs'],input=json.dumps(dict(port=port,key=owner,project=project,paging=True)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=45)
        if '--terms' in sys.argv:
            from terminology_test import check_terms
            check_terms()
            print('PASS review scope 93')
        else:print('PASS review scope 83')
        sys.exit(0)
    if '--invite' in sys.argv:
        compose('exec','-T','web','dotnet','Demiglace.dll','user','create','guest')
        sp.run(['node','ops/invite_ux.cjs'],input=json.dumps(dict(port=port,key=owner,reader=other,project=project)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=65)
        members=call(owner,base+'/members')['members']
        assert all(m['name']!='invite-bot' for m in members.values())
        bot,=call(owner,base+'/issue-agents')['items']
        assert bot['name']=='invite-bot' and members[bot['owner']]['name']=='owner' and bot['permissions']==['read']
        grant=next(g for g in members.values() if g['name']=='guest')
        assert grant['pending'] and grant['roles']==['read']
        call(other,base+'/members/guest',dict(roles=['manage'],revision=4,sensitive=[]),403,'PUT')
        print('PASS invite pending: read only, consent required, non-manager update denied')
        print('PASS review scope 78')
        sys.exit(0)
    agents=base+'/issue-agents'
    issues=base+'/issues'
    call(other,agents,dict(name='bot'),403)
    call(owner,agents,dict(name='bad name'),400)
    registered=call(owner,agents,dict(name='builder'))
    call(owner,agents,dict(name='builder'),409)
    identity=registered['owner']
    fields=dict(title='担当の検査',assignee=identity,agentName='builder')
    call(owner,issues,dict(fields=dict(fields,assignee=None)),422)
    call(owner,issues,dict(fields=dict(fields,agentName='unknown')),422)
    item=call(owner,issues,dict(fields=fields))
    route=issues+'/'+item['id']
    changed=call(owner,route,dict(fields=dict(title='旧クライアント',assignee=identity),revision=1),200,'PUT')
    assert changed['fields']['agentName']=='builder'
    assert not call(other,issues)['agents']
    assert call(other,issues)['items'][0]['agentActive']
    sp.run(['node','ops/issue_agents_ux.cjs'],input=json.dumps(dict(port=port,key=owner)).encode(),
           env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=65)
    directory=call(owner,agents)
    call(other,agents,status=403)
    client=base+'/clients'
    def update(name,permissions,who=identity):
        return dict(name=name,owner=who,permissions=permissions,revision=directory["revision"])
    policy=update('worker',['read','run'])
    call(other,agents,policy,403,'PUT')
    reader=next(o['id'] for o in directory['owners'] if o['account']=='other')
    call(owner,agents,update('other-ai',['run','read'],reader),403,'PUT')
    call(owner,agents,update('worker',['manage']),403,'PUT')
    call(owner,agents,update('worker',['judge','builder']),400,'PUT')
    call(owner,agents,update('worker',['run']),400,'PUT')
    directory=call(owner,agents,policy,200,'PUT')
    call(owner,agents,policy,409,'PUT')
    call(owner,agents,dict(name='worker',remove=True),403)
    key=dict(name='worker',minutes=5,scopes=['read','run'])
    call(owner,client,key,403)
    key.update(agentName='worker')
    call(other,client,key,403)
    call(owner,client,dict(key,scopes=['read','evidence']),403)
    bound=call(owner,client,key)
    unrelated=call(owner,client,dict(name='independent',minutes=5,scopes=['read']))
    def check_access(issued,status):
        req=Request(url.removesuffix('/projects')+'/integration/issues',headers={'Authorization':'Bearer '+issued['token']})
        try:
            res=urlopen(req,context=tls,timeout=10)
        except HTTPError as e:
            res=e
        with res:
            assert res.status==status,(status,res.status)
    check_access(bound,200)
    directory=call(owner,agents,update('worker',['read']),200,'PUT')
    check_access(bound,401)
    check_access(unrelated,200)
    call(owner,client,key,403)
    reduced=call(owner,client,dict(key,scopes=['read']))
    check_access(reduced,200)
    directory=call(owner,agents,dict(update('worker',[]),remove=True),200,'PUT')
    check_access(reduced,401)
    call(owner,client,dict(key,scopes=['read']),403)
    print('PASS agent permissions: management, owner ceiling, no mixed duties and stale writes')
    print('PASS agent revocation: reduced permissions, retirement and unrelated credentials')
    if '--scope' not in sys.argv or '--permissions' in sys.argv:
        def grant(account, roles):
            rev=call(owner,base+'/members')['revision']
            call(owner,base+'/members/'+account,dict(roles=roles,revision=rev,sensitive=[]),204,'PUT')
        judge=compose('exec','-T','web','dotnet','Demiglace.dll','user','create','judge')
        grant('judge',['approve'])
        call(judge,base+'/accept?revision='+str(call(owner,base+'/members')['revision']),{},204)
        grant('other',['write'])
        work=call(owner,issues,dict(fields=dict(title='分掌')))
        directory=call(owner,agents)
        seats={}
        for account,user,duty in [('owner',owner,'builder'),('other',other,'supervisor'),('judge',judge,'judge')]:
            who=next(o['id'] for o in directory['owners'] if o['account']==account)
            alias='ai-'+duty
            directory=call(owner,agents,update(alias,[duty],who),200,'PUT')
            req=dict(name=alias,agentName=alias,minutes=5,scopes=['govern'],issue=work['id'],model='test')
            seats[duty]=call(user,client,req)['client']['id']
        gov=issues+'/'+work['id']+'/governance'
        call(owner,gov,dict(seats,revision=1,builder=seats['supervisor'],supervisor=seats['builder']),403,'PUT')
        call(owner,gov,dict(seats,revision=1),200,'PUT')
        grant('other',['read'])
        assert not call(other,client)
        assert call(other,agents+'?mine=true')['items'][0]['permissions']==[]
        print('PASS agent duty: reject switched seats, accept independent owners and reset on role loss')
    foreign=call(owner,'',dict(name='Other'))['id']
    call(owner,'/'+foreign+'/issues',dict(fields=fields),422)
    call(owner,agents,dict(name='builder',remove=True))
    call(owner,issues,dict(fields=fields),422)
    compose('up','-d','--no-deps','--force-recreate','--wait','web')
    board=call(other,issues)['items']
    original=next(x for x in board if x['id']==item['id'])
    assert original['agentName']=='builder' and not original['agentActive']
    assert any(x.get('agentName')=='assistant' and x['agentActive'] for x in board)
    human=call(owner,route,dict(fields=dict(fields,agentName=''),revision=2),200,'PUT')
    assert not human['fields'].get('agentName') and human['fields']['assignee']==identity
    print('PASS write isolation, cross-project, history, retirement, restart, reassignment')
    control=base+'/automation'
    rev=call(owner,control)['revision']
    stop=dict(revision=rev,action='stop')
    call(other,control,stop,403)
    req=dict(name='emergency',minutes=5,scopes=['read'])
    local=call(owner,client,req)
    peer=call(other,client,req)
    independent=call(owner,'/'+foreign+'/clients',req)
    assert call(owner,control,stop)['stopped']
    call(owner,control,stop,409)
    call(owner,client,req,409)
    check_access(local,401)
    check_access(peer,401)
    check_access(independent,200)
    compose('restart','web')
    compose('up','--wait','--no-recreate','web')
    assert call(other,control)['stopped']
    resume=dict(revision=rev+1,action='resume')
    call(other,control,resume,403)
    assert not call(owner,control,resume)['stopped']
    check_access(local,401)
    check_access(call(owner,client,req),200)
    check_access(independent,200)
    print('PASS emergency stop across restart, all owners revoked, other project unchanged, fresh keys only')
finally:
    compose('down','-v','--rmi','local')
if '--scope' in sys.argv:print('PASS review scope',77 if '--permissions' in sys.argv else 70)
