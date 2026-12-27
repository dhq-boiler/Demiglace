"""A REST and an MCP request must not both commit the same revision."""
def race(call,key,owner,port,tls,compose,*,fixture_only=False):
    import json, urllib.request, urllib.error
    from concurrent.futures import ThreadPoolExecutor
    casepath='/'+call(owner,'','POST',dict(name='DG-002 workflow'))['id']
    people=[owner,key('race_supervisor'),key('race_judge')]
    for number, (who,role) in enumerate([('race_supervisor','write'),('race_judge','approve')]):
        v=number*2+1
        call(owner,casepath+'/members/'+who,'PUT',dict(roles=[role],sensitive=[],revision=v),204)
        call(people[number+1],casepath+'/accept?revision='+str(v+1),'POST',expect=204)
    issue=call(owner,casepath+'/issues','POST',dict(fields=dict(title='DG-002')))['id']
    path=casepath+'/issues/'+issue
    def new(who,name):
        return call(who,casepath+'/clients','POST',dict(name=name,model='test-v1',minutes=5,scopes=['govern'],issue=issue))
    sessions=[new(who,'same') for who in people]
    alias=new(owner,'alias')
    roles=dict(zip(['builder','supervisor','judge'],[s['client']['id'] for s in sessions]))
    call(owner,path+'/governance','PUT',dict(roles,revision=1,judge=alias['client']['id']),403)
    call(owner,path+'/governance','PUT',dict(roles,revision=1))
    def invoke(session,action,rev,mcp=False):
        args=dict(action=action,revision=rev,issue=issue,reason='case')
        route='/mcp' if mcp else '/api/integration/governance'
        data=dict(jsonrpc='2.0',method='tools/call',params=dict(name='govern_issue',arguments=args),id=1) if mcp else args
        req=urllib.request.Request(f'https://127.0.0.1:{port}'+route,json.dumps(data).encode(),{'Authorization':'Bearer '+session['token'],'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-06-18'})
        try: res=urllib.request.urlopen(req,context=tls,timeout=10)
        except urllib.error.HTTPError as ex: return ex.code
        with res:
            if not mcp: return res.status
            raw=res.read().decode()
            out=json.loads(next((x[6:] for x in raw.splitlines() if x.startswith('data: ')),raw))['result']
            return json.loads(out['content'][0]['text']).get('status',200)
    b,s,j=sessions
    assert invoke(alias,'start',2,True)==403
    council=[key('leg_first'),key('leg_second')]
    for index,name in enumerate(['leg_first','leg_second']):
        version=5+index*2
        call(owner,casepath+'/members/'+name,'PUT',dict(roles=['legislate'],sensitive=[],revision=version),204)
        call(council[index],casepath+'/accept?revision='+str(version+1),'POST',expect=204)
    bills=casepath+'/requirements'
    electorate=call(council[0],bills)['voters']
    proposal=dict(title='着手条件',body='有効な承認が必要',acceptance='未承認で停止',
                  reason='作業の統制',issues=[issue],voters=[v['id'] for v in electorate],
                  vetoes=[],quorum=2,requiredYes=2,conflict=False,revision=0)
    mandate=bills+'/'+call(council[0],bills,'POST',proposal)['id']
    def approve(version):
        for voter in council:
            result=call(voter,mandate+'/votes','POST',dict(revision=version,choice='yes',reason='賛成'))
        assert result['status']=='approved'
    assert invoke(b,'start',2)==409
    approve(1)
    with ThreadPoolExecutor(2) as pool:
        codes=list(pool.map(lambda mcp:invoke(b,'start',2,mcp),[True,False]))
        assert sorted(codes)==[200,409],codes
    assert invoke(b,'review',3)==403
    call(council[1],mandate,'PUT',dict(proposal,revision=1,body='新版の再承認が必要'))
    assert invoke(s,'review',3,True)==409
    approve(2)
    assert invoke(s,'review',3,True)==409
    from work_runner import work_api,execute
    origin=f'https://127.0.0.1:{port}'
    supervisor=work_api(origin,s['token'],tls)
    builder=work_api(origin,b['token'],tls)
    planned=supervisor(issue,'plan',revision=3,wbs='gov-do',tasks=['実装','自己検査'],
                       allowed=['src/'],denied=['src/private/'],seconds=120,maxAttempts=2,
                       maxCalls=3,maxTokens=1000,maxYen=10)
    command=['python','-c',"from pathlib import Path;p=Path('src/a.txt');p.write_text('updated');assert p.read_text()=='updated'"]
    if fixture_only:
        # Court-only cases need a known submission, not another execution of the G03 sandbox.
        active=builder(issue,'claim',order=planned['id'],version=planned['version'])
        result=builder(issue,'submit',order=active['id'],version=active['version'],tokens=75,yen=1,done=2,
                       files=[dict(path='src/a.txt',content='updated')],selfTest='synthetic fixture')
    else:
        result=execute(builder,planned,{'src/a.txt':'before'},command,tokens=75,yen=1,self_test='assert after write')
    assert result['state']=='submitted' and result['submission']['origin']=='self_test'
    change=supervisor(issue,'inspect',order=result['id'],version=result['version'])
    assert change['files']==[{'Path':'src/a.txt','Content':'updated'}]
    call(owner,casepath+'/attachments/'+result['submission']['file'],expect=403)
    if not fixture_only:
        print('PASS G03 linked requirement, isolated change, supervisor inspection, self-test boundary')
    assert invoke(s,'review',3,True)==200
    def court_mcp(session,action,**fields):
        body=dict(jsonrpc='2.0',method='tools/call',id=5,
                  params=dict(name='judiciary',arguments=dict(issue=issue,action=action,**fields)))
        request=urllib.request.Request(origin+'/mcp',json.dumps(body).encode(),{
            'Authorization':'Bearer '+session['token'],'Content-Type':'application/json',
            'Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-06-18'})
        with urllib.request.urlopen(request,context=tls,timeout=10) as response:
            raw=response.read().decode()
        out=json.loads(next((line[6:] for line in raw.splitlines() if line.startswith('data: ')),raw))['result']
        return json.loads(out['content'][0]['text'])
    for session in [b,s,alias]:
        assert court_mcp(session,'basis')['status']==403
    assert court_mcp(j,'inspect',plan=issue)['status']==403
    brief=court_mcp(j,'basis')
    assert brief['requirements'][0]['revision']==2 and 'updated' not in json.dumps(brief)
    from court_integrity_test import court_integrity
    persisted,replacement=court_integrity(call,compose,owner,key,casepath,path,issue,j,port,tls,council[0],mandate.split('/')[-1])
    for who in sessions:
        assert invoke(who,'complete',4)==403
    call(owner,path+'/transition','POST',dict(revision=4,action='complete',reason='deny'),403)
    assert invoke(j,'return',4,True)==200
    assert call(owner,path)['item']['state']=='working'
    order=supervisor(issue,'plan',revision=5,wbs='gov-check',tasks=['修正'],allowed=['src/'],
                     denied=[],seconds=120,maxAttempts=1,maxCalls=2,maxTokens=200,maxYen=2)
    active=builder(issue,'claim',order=order['id'],version=order['version'])
    builder(issue,'submit',order=active['id'],version=active['version'],done=1,tokens=20,yen=1,
            files=[dict(path='src/a.txt',content='second')],selfTest='changed')
    assert invoke(s,'review',5)==200
    reassess=replacement()
    call(council[1],mandate,'PUT',dict(proposal,revision=2,body='受入条件の再審議'))
    assert call(owner,path+'/improvements')['current']['status']=='再審議'
    assert reassess()['status']=='再審議'
    assert call(owner,path+'/improvements')['items'][0]['kind']=='reconsider'
    assert court_mcp(j,'basis')['status']==409
    assert invoke(j,'return',6,True)==200
    approve(3)
    print('PASS G05 new artifact, missing before failure, evidence isolation and reconsideration')
    import os
    if not fixture_only and os.environ.get('DG_WORK_UI')=='1':
        import subprocess
        from pathlib import Path
        supervisor(issue,'plan',revision=7,wbs='gov-do',tasks=['再確認'],allowed=['src/'],
                   denied=['src/private/'],seconds=120,maxAttempts=1,maxCalls=2,maxTokens=100,maxYen=1)
        subprocess.run(['node','ops/work_ux.cjs'],check=True,
                       env=dict(os.environ,NODE_PATH=str(Path('artifacts/ui/node_modules').resolve())),
                       input=json.dumps(dict(port=int(port),key=owner,issue=issue)).encode())
    print('PASS simultaneous REST/MCP, alias, supervisor review, closure denial, judiciary return')
    return persisted
