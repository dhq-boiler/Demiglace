"""Public visibility is a separate, per-document decision over an immutable source."""
import json, ssl, tempfile, re, subprocess as sp
from urllib.request import Request, urlopen
from pathlib import Path
from public_directory_test import compose, files, project_api, env, root
from git_documents_test import create_repository, publish, KINDS

def exercise(temp):
    repo=temp/'repo'
    feed=temp/'feed'
    repo.mkdir()
    feed.mkdir()
    save=create_repository(repo)
    env['DEMIGLACE_GIT_DOCUMENTS']=str(feed.resolve())
    files.extend(['-f','compose.git-documents.yaml'])
    compose('up','--build','--wait','web')
    port=compose('port','silverhamu','8443').rsplit(':',1)[1]
    tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
    key,call=project_api(compose,port,tls)
    owner=key('owner')
    po=key('docsreviewer')
    pm=key('approver')
    bot=key('impactowner')
    def project(name):
        base='/'+call(owner,'','POST',dict(name=name))['id']
        for account,roles,user in [('docsreviewer',['po','read'],po),('approver',['pm','read'],pm),('impactowner',['read'],bot)]:
            n=call(owner,base+'/members')['revision']
            call(owner,base+'/members/'+account,'PUT',dict(roles=roles,sensitive=[],revision=n),204)
            call(user,base+'/accept?revision='+str(n+1),'POST',expect=204)
        return base
    base=project('Public docs')
    call(owner,base+'/workspace-display','PUT',dict(revision=0,level=3,extras=[]))
    alt=project('Another')
    path=base+'/guest/documents'
    url='https://127.0.0.1:'+port
    override=temp/'override.json'
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(
        DG_PUBLIC_DOGFOODING_PROJECT=base[1:],DG_PUBLIC_WORKSPACES='other='+alt[1:]))))),encoding='utf8')
    files.extend(['-f',str(override)])
    compose('up','--no-build','--no-deps','--wait','web')
    def allow(p):
        revision=call(po,p+'/guest')['revision']
        proof=call(po,p+'/guest/preview','POST',dict(revision=revision,publishers=[],items=[]))
        call(po,p+'/guest/publish','POST',dict(revision=revision,preview=proof['id']))
    def read(slug='dogfooding'):
        with urlopen(url+'/public/'+slug,context=tls,timeout=10) as res:
            raw=re.search(r'<script id="guest-data" type="application/json">(.*?)</script>',res.read().decode(),re.S)[1]
            assert all(secret not in raw for secret in ['PRIVATE_',base[1:],alt[1:],'docsreviewer','impactowner','approver','docs/design/','not-disclosed'])
            data=json.loads(raw)
            return {n['kind']:n for n in data.get('documents',[])}
    def navigation_sample(count):
        with urlopen(url+'/public/dogfooding',context=tls,timeout=10) as res:
            (temp/f'books-{count}.html').write_bytes(res.read())
    def current():
        return call(owner,path)['revision']
    def preview(kind,code=200):
        return call(owner,path+'/'+kind+'/preview','POST',dict(revision=current()),code)
    def accept(kind,token,code=200):
        return call(owner,path+'/'+kind+'/publish','POST',dict(revision=current(),preview=token),code)
    def release(kind):
        accept(kind,preview(kind)['token'])
    def hide(kind):
        call(owner,path+'/'+kind+'/hide','POST',dict(revision=current()))
    def amend(text):
        old=call(owner,base+'/constitution')
        policy=old['policy']
        call(owner,base+'/constitution','PUT',dict(revision=old['latest'],principles=text,reason='PRIVATE_REASON',
             quorum=2,requiredYes=1,separateAuthor=True,policyRevision=policy['revision'],mandatory=policy['mandatory']))
    assert not call(owner,path)['live']
    preview('charter',409)
    allow(base)
    allow(alt)
    call(po,path,expect=403)
    call(None,path,expect=401)
    assert len(call(owner,path)['items'])==4 and not read()
    navigation_sample(0)
    preview('charter',409)
    preview('misc',404)
    amend('## Test principles\n\n- [ ] Respect contributors')
    first=preview('charter')
    assert 'PRIVATE_REASON' not in first['html'] and 'Test principles' in first['html'] and not read()
    call(owner,alt+'/guest/documents/charter/publish','POST',dict(revision=1,preview=first['token']),409)
    call(po,path+'/charter/publish','POST',dict(revision=1,preview=first['token']),403)
    amend('## Principles v2')
    accept('charter',first['token'],409)
    release('charter')
    assert read()['charter']['revision']==2
    navigation_sample(1)
    amend('## Principles v3')
    assert read()['charter']['revision']==2 and not read('other')
    print('PASS D1 all off, manager only, project isolation, stale and cross-project previews denied')
    # Adding only PM preserves the PO's existing publication and agent grants, never a key or a vote.
    def add_reader(p):
        directory=call(owner,p+'/issue-agents')
        subject=next(x['id'] for x in directory['owners'] if x['account']=='docsreviewer')
        call(owner,p+'/issue-agents','PUT',dict(owner=subject,name='reader-bot',permissions=['read'],revision=directory['revision']))
        return subject
    def set_roles(p,roles,user=owner,expect=204,**fields):
        rev=call(owner,p+'/members')['revision']
        update=dict(revision=rev,roles=roles,sensitive=[],**fields)
        call(user,p+'/members/docsreviewer','PUT',update,expect)
        return update
    subject=add_reader(base)
    add_reader(alt)
    original=call(owner,base+'/issue-agents')
    snapshot=call(owner,path)
    call(po,base+'/clients','POST',dict(name='reader-bot',agentName='reader-bot',minutes=15,scopes=['read']))
    assert len(call(po,base+'/clients'))==1
    roles=['pm','read','po']
    set_roles(base,roles,po,403)
    data=set_roles(base,roles)
    call(owner,base+'/members/docsreviewer','PUT',data,409)
    assert call(owner,path)==snapshot and read()['charter']['revision']==2
    assert call(po,base+'/clients')==[] and call(owner,base+'/issue-agents')==original
    assert call(po,base+'/documents')['roles']==['pm','po']
    audit=call(owner,base+'/audit/'+str(data['revision']+1))
    assert audit['target']==subject and audit['action']=='change' and set(audit['grant']['roles'])==set(roles)
    assert call(po,alt+'/documents')['roles']==['po']
    print('PASS P1 adding PM preserves PO publication and agent permissions, independent roles, audit, old keys revoked')
    set_roles(alt,roles+['write'])
    assert not call(owner,alt+'/guest/documents')['live']
    assert not call(owner,alt+'/issue-agents')['items'][0]['permissions']
    assert call(owner,path)==snapshot
    set_roles(alt,['po','read'])
    allow(alt)
    set_roles(alt,roles,displayName='Edited name')
    assert not call(owner,alt+'/guest/documents')['live']
    set_roles(alt,['po','read'])
    allow(alt)
    set_roles(alt,roles,until='2099-01-01T00:00:00Z')
    assert not call(owner,alt+'/guest/documents')['live']
    allow(alt)
    print('PASS P2 additional role, display name or expiration changes invalidate the previous publication')
    roster=call(owner,base+'/issue-agents')
    aid=next(x['id'] for x in roster['owners'] if x['account']=='impactowner')
    call(owner,base+'/issue-agents','PUT',dict(owner=aid,name='impact-bot',permissions=['impact'],revision=roster['revision']))
    token=call(bot,base+'/clients','POST',dict(name='impact-bot',agentName='impact-bot',minutes=15,scopes=['impact']))['token']
    doc=base+'/documents'
    def approve(change):
        impacts=[dict(kind=k,impact='affected',evidence='PRIVATE_EVIDENCE',recommendation='PRIVATE_REPORT') for k in KINDS]
        request=Request(url+'/api/integration/document-impact',json.dumps(dict(requestId=change['id'],impacts=impacts)).encode(),
                        {'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        with urlopen(request,context=tls,timeout=12) as res:assert res.status==200
        for role,user in [('pm',pm),('po',po)]:
            call(user,doc+'/decisions','POST',dict(requestId=change['id'],role=role,action='approve'))
    def proposed(text):
        return call(owner,doc,'POST',dict(latest=call(owner,doc)['latest'],origin='requirements',reason='PRIVATE_REASON',
                    changes=[dict(kind='requirements',body=text)]))['change']
    change=proposed('## Project goals\n\n**Approved** requirements')
    preview('requirements',409)
    approve(change)
    ticket=preview('requirements')['token']
    accept('basic',ticket,409)
    accept('requirements',ticket)
    accept('requirements',ticket,409)
    approve(proposed('Contact internal@example.invalid'))
    preview('requirements',422)
    assert read()['requirements']['chapters'][0].startswith('## Project goals')
    print('PASS D2 proposals excluded, pinned internal version retained, contact details rejected')
    examples={
        'requirements':'手順 `/api/integration/moderation/*`',
        'basic':'`/projects/*` と `GET/PUT /api/projects/{id}/pmo/catalog`、`POST /api/projects/session`：説明。経路：`GET /api/projects/{id}/guest/documents`',
        'detailed':'状態 `http://127.0.0.1:8080/health`、`127.0.0.1:8080/api/projects/dispatch`、'
                   '`POST /api/projects/{id}/accept?revision={n}`、`GET / PUT /api/projects/{id}/issue-flow`。'
                   '例 `www.`, `/issue-images/`, `/api/`, `/projects/`, `t3-thread:`, `file:`, `![`, `<img`, '
                   '`"https://" + Host == DG_PUBLIC_POSTING_ORIGIN`'}
    change=call(owner,doc,'POST',dict(latest=call(owner,doc)['latest'],origin='basic',reason='PRIVATE_REASON',
            changes=[dict(kind=k,body=text) for k,text in examples.items()]))['change']
    approve(change)
    for kind,text in examples.items():
        proof=preview(kind)
        payload=json.loads(re.search(r'<script id="guest-data" type="application/json">(.*?)</script>',proof['html'],re.S)[1])
        assert len(payload['documents'])==1 and payload['documents'][0]['chapters']==[text]
        accept(kind,proof['token'])
        assert read()[kind]==payload['documents'][0]
    hide('basic')
    hide('detailed')
    print('PASS #159 G1 exact previews and published text for all three kinds, technical literals only')
    pinned=read()
    stale=preview('requirements')['token']
    for unsafe in ['`/api/projects/customer-data/issues/123`','`GET /api/projects/{id}/issues?token=private`',
                   '`https://example.invalid/private`','`http://127.0.0.1:8080/health?token=secret`',
                   '`/issue-images/file.png`','`<img src=x>`','`client_secret=synthetic-example`',
                   '`owner@example.invalid`','`／ｐｒｏｊｅｃｔｓ／real`','`/api/`customer','`/api/`ｃustomer',
                   '`/api/projects/00000000-0000-0000-0000-000000000001`']:
        approve(proposed(examples['requirements']+'\n'+unsafe))
        preview('requirements',422)
        assert read()==pinned
    accept('requirements',stale,409)
    assert read()==pinned
    print('PASS #159 G2 real values denied inside code, previous publications retained')
    save('公開図の合成検証', {
        'docs/basic.md': '# 注文画面\n\n### 要求 R-001\n- 設計：件数を表示\n\n```mermaid\nflowchart LR\n  INPUT --> COUNT\n```\n',
        'docs/requirements/limits.md':'# 件数の上限\n\n11件目は追加できません。\n\n```mermaid\nerDiagram\n  ORDER ||--o{ ITEM : contains\n```\n'})
    config=dict(project=base[1:],repository=str(repo),label='PRIVATE_REPO',target='main',
                paths=dict(requirements='docs/requirements',basic='docs/basic.md',detailed='docs/design'))
    tree=publish(config,feed)['trees'][0]
    state=call(owner,doc)
    metadata=state['git']['feed']
    data=dict(latest=state['latest'],branch=tree['branch'],commit=tree['commit'],paths=metadata['paths'],
              target=metadata['target'],repository=metadata['repository'],reason='PRIVATE_REASON')
    proof=call(owner,doc+'/git/preview','POST',data)
    change=call(owner,doc+'/git','POST',dict(data,digests=proof['pin']['digests']))['change']
    approve(change)
    assert 'basic' not in read()
    release('detailed')
    release('basic')
    release('requirements')
    docs=read()
    assert len(docs)==4 and len(docs['requirements']['chapters'])==2 and len(docs['detailed']['chapters'])==3
    assert tree['commit'] not in str(docs) and 'PRIVATE_' not in str(docs)
    navigation_sample(4)
    from public_translation_test import exercise_locales
    check_issues=exercise_locales(call,owner,po,base,alt,url,tls,env)
    hide('basic')
    assert len(read())==3 and 'basic' not in read()
    compose('restart','web')
    compose('up','--wait','--no-deps','--no-build','web')
    assert len(read())==3
    print('PASS D3 approved Git chapters without paths, individual withdrawal, restart and stable revision')
    sp.run(['node','ops/guest_documents_ux.cjs'],cwd=root,env=env,input=json.dumps(dict(url=url,project=base,owner=owner,samples=str(temp))).encode(),timeout=90,check=True)
    assert read()['charter']['revision']==3 and 'basic' not in read()
    allow(base)
    assert read()['charter']['revision']==3
    call(po,base+'/guest/stop','POST',dict(revision=current()))
    assert not call(owner,path)['live']
    preview('charter',409)
    allow(base)
    assert not read() and not read('other')
    print('PASS D4 issue publication review retains active pins, Private stop clears pins before reopening')
    set_roles(base,['po','read'])
    assert not call(owner,path)['live']
    assert not next(r for r in call(owner,base+'/issue-agents')['items'] if r['name']=='reader-bot')['permissions']
    proposals=[dict(kind=k,body='### 要求 R-001\n合成の変更案 '+k) for k in KINDS]
    request=dict(latest=0,origin='requirements',reason='合成の3文書発議',changes=proposals)
    change=call(po,alt+'/documents','POST',request)['change']
    assert change['status']=='pending' and not change['approvals'] and change['analysis'] is None
    assert change['changes']==proposals and all(v['revision']==0 for v in call(po,alt+'/documents')['current'])
    call(po,alt+'/documents','POST',request,409)
    for role in ('pm','po'):
        call(po,alt+'/documents/decisions','POST',dict(requestId=change['id'],role=role,action='approve'),409)
    assert not call(po,alt+'/documents')['change']['approvals']
    check_issues()
    print('PASS P3 role removal revokes, one three-document proposal with neither vote nor approval before analysis')

with tempfile.TemporaryDirectory() as temp:
    try:
        exercise(Path(temp))
    finally:
        compose('down','-v','--rmi','local')
