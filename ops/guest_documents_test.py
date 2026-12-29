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

with tempfile.TemporaryDirectory() as temp:
    try:
        exercise(Path(temp))
    finally:
        compose('down','-v','--rmi','local')
