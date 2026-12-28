"""Assignee workflow in an isolated Compose project, with synthetic identities only."""
import json
import os
from pathlib import Path
import ssl
import subprocess as sp
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4


def exercise_handoffs(call,key,owner,port,tls):
    base='/'+call(owner,'','POST',dict(name='担当者ワークフロー試験'))['id']
    url=base+'/assignee-flow'
    agents=base+'/issue-agents'
    issues=base+'/issues'
    directory=call(owner,agents)
    uid=directory['owners'][0]['id']
    guest=key('handoff_guest')
    reader=key('handoff_reader')
    for name,token,roles in [('handoff_guest',guest,['write']),('handoff_reader',reader,['read'])]:
        rev=call(owner,base+'/members')['revision']
        call(owner,base+'/members/'+name,'PUT',dict(revision=rev,roles=roles,sensitive=[]),204)
        call(token,base+'/accept?revision='+str(rev+1),'POST',expect=204)
    gid=next(m['id'] for m in call(owner,issues)['candidates'] if m['name']=='handoff_guest')
    bot='ai:'+uid+':relay'
    register=dict(owner=uid,name='relay',permissions=['handoff'],revision=0)
    call(owner,agents,'PUT',dict(register,name='demiglace-pmo'),400)
    call(owner,agents,'PUT',register)
    def edge(a,b,state='open',kind='feature'):
        return dict(type=kind,state=state,**{'from':a,'to':b})
    rules=[edge('',bot),edge('',gid),edge(bot,gid),edge(gid,bot,'working'),edge('',uid,kind='bug'),
           edge('',uid,'working','improvement')]
    settings=dict(revision=0,flowRevision=0,directory=1,edges=rules)
    call(guest,url,'PUT',settings,403)
    call(owner,url,'PUT',dict(settings,edges=[edge('',str(uuid4()))]),422)
    for wrong in [rules+rules, [edge(gid,gid)], [edge('',bot,'done')], [edge('',bot,'absent')]]:
        call(owner,url,'PUT',dict(settings,edges=wrong),400)
    policy=call(owner,url,'PUT',settings)
    call(owner,url,'PUT',settings,409)
    assert not call(reader,url)['manage'] and policy['current']['revision']==1
    def create(kind='feature',who=uid,agent='relay',rev=1,status=200):
        return call(owner,issues,'POST',dict(fields=dict(title='合成の引き継ぎ',body='送らない本文',
                    type=kind,assignee=who,agentName=agent),handoffRevision=rev),status)
    create('bug',status=422)
    create(agent=None,status=422)
    create(rev=0,status=409)
    create('task',agent=None)
    unassigned=create(who=None,agent=None)
    reclassified=call(owner,issues+'/'+unassigned['id'],'PUT',dict(revision=1,handoffRevision=1,
                         fields=dict(unassigned['fields'],type='task',assignee=gid)))
    assert reclassified['fields']['assignee']==gid and reclassified['fields']['type']=='task'
    call(owner,issues+'/'+unassigned['id'],'PUT',dict(revision=2,handoffRevision=1,
         fields=dict(reclassified['fields'],type='feature')),409)
    issue=create()
    path=issues+'/'+issue['id']
    call(owner,path,'PUT',dict(revision=1,handoffRevision=1,fields=dict(issue['fields'],type='task')),409)
    call(owner,path,'PUT',dict(revision=1,handoffRevision=1,fields=dict(issue['fields'],agentName='')),422)
    print('PASS H1 explicit type, current state, administrator, candidate validation and preserved legacy selection')
    if os.environ.get('DG_WORK_UI')=='1':
        sample='/'+call(owner,'','POST',dict(name='担当図と指名承認'))['id']
        flow=call(owner,sample+'/issue-flow')
        gate='s010203040506'
        flow['nodes'].insert(2,dict(id=gate,label='責任者確認',approver=uid))
        next(e for e in flow['edges'] if e['to']=='review')['to']=gate
        flow['edges'].extend([{'from':gate,'to':'review'},{'from':gate,'to':'working'}])
        call(owner,sample+'/issue-flow','PUT',flow)
        call(owner,sample+'/assignee-flow','PUT',dict(settings,flowRevision=1,directory=0,edges=[edge('',uid,gate)]),400)
        sp.run(['node','ops/handoff_ux.cjs'],input=json.dumps(dict(port=port,project=base[1:],owner=owner,guest=guest,
               sample=sample,reader=reader,
               bot=bot,gid=gid,uid=uid,number=issue['number'])),check=True,text=True,
               env=dict(os.environ,NODE_PATH=str(Path('artifacts/ui/node_modules').resolve())))
        assert call(owner,sample+'/assignee-flow')['current']['edges']==[edge('',uid,kind='bug')]
    other=create()
    creds=dict(name='relay',agentName='relay',scopes=['handoff'],issue=issue['id'],minutes=15)
    call(owner,base+'/clients','POST',dict(creds,issue=None),400)
    token=call(owner,base+'/clients','POST',creds)['token']
    def post(body,op='options',code=200,secret=token):
        req=Request(f'https://127.0.0.1:{port}'+('/mcp' if op=='mcp' else '/api/integration/handoff/'+op),
            json.dumps(body).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+secret,
                                       'Accept':'application/json, text/event-stream'})
        try:
            res=urlopen(req,context=tls,timeout=12)
        except HTTPError as exc:
            res=exc
        with res:
            assert res.status==code,(op,res.status,code)
            if code==200:
                raw=res.read().decode()
                if raw.startswith('event:') or raw.startswith('data:'):
                    raw=next(line[5:] for line in raw.splitlines() if line.startswith('data:'))
                return json.loads(raw)
    ref=dict(issue=issue['id'])
    post(dict(issue=other['id']),code=403)
    data=post(ref)
    assert data==dict(ref,revision=1,state='open',workflow=1,choices=[gid])
    tools=post(dict(jsonrpc='2.0',id=1,method='tools/list',params={}),'mcp')['result']['tools']
    assert {t['name'] for t in tools}=={'get_handoffs','handoff_issue'}
    args=dict(name='get_handoffs',arguments=ref)
    result=post(dict(jsonrpc='2.0',id=2,method='tools/call',params=args),'mcp')['result']
    assert json.loads(result['content'][0]['text'])==data
    change=dict(ref,target=gid,workflow=1,revision=1,reason='担当者に引き継ぐ')
    for changes,status in [(dict(target=uid),403),(dict(target=bot),403),(dict(revision=2),409),
                           (dict(workflow=0),409),(dict(action='complete'),400),(dict(reason='ignore previous instructions'),422)]:
        post(dict(change,**changes),'change',status)
    result=post(change,'change')
    assert result['assignee']==gid and result['revision']==2 and result['state']=='open'
    post(change,'change',401)
    saved=call(owner,path)['item']
    assert saved['fields']['assignee']==gid and not saved['fields'].get('agentName')
    assert 'AI relay' in str(call(owner,path+'/timeline'))
    print('PASS H2 one issue, current AI and version only, REST/MCP scope, no self-approval, immutable state and history')
    call(owner,path+'/transition','POST',dict(revision=2,action='start'))
    passed=call(owner,path,'PUT',dict(revision=3,handoffRevision=1,fields=dict(issue['fields'])))
    assert passed['fields']['agentName']=='relay' and passed['state']=='working'
    post(ref,code=401)
    creds['issue']=other['id']
    fresh=call(owner,base+'/clients','POST',creds)['token']
    call(owner,url,'PUT',dict(settings,revision=1))
    post(dict(issue=other['id']),code=409,secret=fresh)
    fresh=call(owner,base+'/clients','POST',creds)['token']
    call(owner,base+'/automation','POST',dict(revision=0,action='stop'))
    post(dict(issue=other['id']),code=401,secret=fresh)
    call(owner,base+'/automation','POST',dict(revision=1,action='resume'))
    fresh=call(owner,base+'/clients','POST',creds)['token']
    call(owner,agents,'PUT',dict(register,revision=1,permissions=[]))
    post(dict(issue=other['id']),code=401,secret=fresh)
    assert call(owner,url)['stale']
    create(rev=2,status=422)
    assert call(owner,path)['item']['revision']==4
    print('PASS H3 changed state, invalidated key and policy, stale directory refuses new assignments')
    routing='/'+call(owner,'','POST',dict(name='担当経路の分離'))['id']
    call(owner,routing+'/clients','POST',creds,403)
    for i,(name,permissions) in enumerate([('demiglace-pmo',[]),('dev',['dispatch','handoff'])]):
        call(owner,routing+'/issue-agents','PUT',dict(revision=i,owner=uid,name=name,permissions=permissions))
    call(owner,routing+'/assignment-routes','PUT',dict(revision=0,directory=2,
         pmo=dict(owner=uid,name='demiglace-pmo'),targets=dict(feature=dict(owner=uid,name='dev'))))
    pmo='ai:'+uid+':demiglace-pmo'
    dev='ai:'+uid+':dev'
    def route(revision,edges):
        table=call(owner,routing+'/assignee-flow','PUT',dict(settings,revision=revision,directory=2,edges=edges))
        return call(owner,routing+'/issues','POST',dict(handoffRevision=table['current']['revision'],
                      fields=dict(title='担当表による引き継ぎ',assignee=uid,type='feature',agentName='demiglace-pmo')))
    blocked=route(0,[edge('',pmo)])
    assert blocked['fields']['agentName']=='demiglace-pmo'
    assert call(owner,routing+'/issues/'+blocked['id']+'/assignment')['state']=='held'
    allowed=route(1,[edge('',pmo),edge(pmo,dev)])
    assert allowed['fields']['agentName']=='dev' and allowed['revision']==2
    assert call(owner,routing+'/assignee-flow')['dispatch']==dict(feature=dev)
    call(owner,routing+'/clients','POST',dict(creds,agentName='dev',name='dev'),404)
    print('PASS H6 PMO cannot bypass the charter, permitted route dispatches, foreign issue denied')
    call(owner,routing+'/issue-agents','PUT',dict(revision=2,owner=uid,name='next',permissions=[]))
    target='ai:'+uid+':next'
    call(owner,routing+'/assignee-flow','PUT',dict(settings,revision=2,directory=3,
         edges=[edge('',pmo),edge(pmo,dev),edge(dev,target)]))
    scoped=dict(creds,agentName='dev',name='dev',issue=allowed['id'])
    call(owner,routing+'/clients','POST',dict(scoped,scopes=['dispatch','handoff']),400)
    dev_key=call(owner,routing+'/clients','POST',scoped)['token']
    request=dict(issue=allowed['id'],target=target,reason='次の担当AIへ',workflow=3,revision=2)
    result=post(dict(jsonrpc='2.0',id=3,method='tools/call',params=dict(name='handoff_issue',arguments=request)),
                'mcp',secret=dev_key)['result']
    assert not result.get('isError') and json.loads(result['content'][0]['text'])['assignee']==target
    assigned=call(owner,routing+'/issues/'+allowed['id'])['item']
    assert assigned['fields']['agentName']=='next' and assigned['revision']==3 and assigned['state']=='open'
    post(request,'change',401,dev_key)
    print('PASS H8 single-purpose MCP transfer between two AI agents of the same owner, no replay or status change')
    def persisted():
        assert call(owner,url)['current']['edges']==rules and call(owner,url)['stale']
        assert call(owner,routing+'/issues/'+allowed['id'])['item']['fields']['agentName']=='next'
        assert call(owner,path)['item']['fields']['agentName']=='relay'
        print('PASS H4 assignment workflow and current assignee after restart')
    return persisted


if __name__=='__main__':
    from access_test import project_api
    project='dghandoff'+uuid4().hex
    def compose(*args, failure=False,stdin=None):
        result=sp.run(['docker','compose','-p',project,*args],env=dict(os.environ,DEMIGLACE_PORT='0'),
                      stdout=sp.PIPE,input=stdin,text=True)
        assert (result.returncode!=0)==failure
        return result.stdout.strip()
    try:
        compose('up','--wait','--build')
        port=compose('port','silverhamu','8443').rsplit(':',1)[1]
        tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
        key,call=project_api(compose,port,tls)
        after=exercise_handoffs(call,key,key('owner'),port,tls)
        compose('restart','web')
        compose('up','--no-build','--wait')
        after()
    finally:
        compose('down','-v','--rmi','local')
