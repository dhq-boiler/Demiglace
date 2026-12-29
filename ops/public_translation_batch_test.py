"""#166. Publish 141 synthetic translations through one explicit browser action on loopback."""
import json, re, ssl, subprocess as sp, tempfile
from pathlib import Path
from urllib.request import Request, urlopen
from public_directory_test import project_api, env, compose, files, root

def exercise(temp):
    compose('up','--build','--wait','web')
    port=compose('port','silverhamu','8443').rsplit(':',1)[1]
    url='https://127.0.0.1:'+port
    tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
    key,call=project_api(compose,port,tls)
    owner,po,pm,bot=map(key,('owner','scale-po','scale-pm','scale-ai'))
    auditor=key('scale-audit')
    base='/'+call(owner,'','POST',dict(name='Translation load'))['id']
    for account,roles,user in [('scale-po',['po','read','manage'],po),('scale-pm',['pm','read'],pm),('scale-ai',['read'],bot),('scale-audit',['audit'],auditor)]:
        n=call(owner,base+'/members')['revision']
        call(owner,base+'/members/'+account,'PUT',dict(roles=roles,sensitive=[],revision=n),204)
        call(user,base+'/accept?revision='+str(n+1),'POST',expect=204)
    override=temp/'override.json'
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(DG_PUBLIC_DOGFOODING_PROJECT=base[1:]))))),encoding='utf8')
    files.extend(['-f',str(override)])
    compose('up','--no-build','--no-deps','--wait','web')
    def project(path,body=None,user=po):
        return call(user,base+'/'+path,'POST' if body else 'GET',body)
    def agent(acct,scope,person):
        roster=project('issue-agents')
        uid=next(r['id'] for r in roster['owners'] if r['account']==acct)
        agent='mock-'+scope
        call(owner,base+'/issue-agents','PUT',dict(owner=uid,name=agent,permissions=[scope],revision=roster['revision']))
        return project('clients',dict(name=agent,agentName=agent,minutes=30,scopes=[scope]),person)
    def post(client,op,body):
        req=Request(url+'/api/integration/'+op,json.dumps(body,ensure_ascii=False).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+client['token']})
        with urlopen(req,context=tls,timeout=30) as r:return json.load(r)
    impact=agent('scale-ai','impact',bot)
    kinds=['requirements','basic','detailed']
    changes=[dict(kind=k,body='### 要求 R-001\n'+k+'\n'+('合成案件の確認対象。'*3300)) for k in kinds]
    change=project('documents',dict(latest=0,origin='requirements',reason='テスト',changes=changes),owner)['change']
    post(impact,'document-impact',dict(requestId=change['id'],impacts=[dict(kind=k,impact='affected',evidence='example',recommendation='sample') for k in kinds]))
    for role,p in [('pm',pm),('po',po)]:
        project('documents/decisions',dict(requestId=change['id'],role=role,action='approve'),p)
    with_body=set()
    for i in range(144):
        title=f'合成環境での検証課題 {i}' if i<138 else f'管理者としての操作について {i}'
        created=project('issues',dict(fields=dict(title=title,body='本文のテスト。'*68 if i<131 else 'PRIVATE_BODY',
            expected='PRIVATE_RESULT')),owner)
        if i<131:with_body.add(created['id'])
    g=project('guest')
    plan=dict(revision=g['revision'],publishers=[],items=[dict(id=r['id'],revision=r['revision'],listed=True,
        body=r['id'] in with_body,ai=False,history=False,comments=[]) for r in g['items']])
    proof=project('guest/preview',plan)
    project('guest/publish',dict(revision=g['revision'],preview=proof['id']))
    for kind in kinds:
        d='guest/documents'
        rev=project(d)['revision']
        pin=project(d+'/'+kind+'/preview',dict(revision=rev))
        project(d+'/'+kind+'/publish',dict(revision=rev,preview=pin['token']))
    client=agent('owner','translate',owner)
    l='guest/locales/en'
    state=project(l)
    docs=['doc-'+k for k in kinds]
    issues=[r['key'] for r in state['items'] if r['canConsent'] and r['key'].startswith('issue-')]
    assert [r['key'] for r in state['items'] if r['canConsent'] and r['key'] not in issues]==['project-name']
    assert len(issues)==138
    def anon():
        with urlopen(url+'/public/dogfooding',context=tls,timeout=15) as r:
            raw=r.read()
            token=re.search(b'nonce="([^"]+)"',raw)[1]
            assert len(token)==32 and token.decode() in r.headers['Content-Security-Policy']
            return raw.replace(token,b'NONCE')
    before=anon()
    assert b'PRIVATE_BODY' not in before and b'PRIVATE_RESULT' not in before
    q=project(l,dict(action='request',keys=docs+issues,translationOnlyKeys=issues,confirmed=True,agent=state['agent'],version=state['version'],revision=state['revision']))
    assert sum(r['status']=='queued' for r in q['items'])==141
    assert not any(r['ai'] for r in project('guest')['items'])
    def work(action,**extra):return post(client,'translation/public/'+action,dict(language='en',**extra))
    jobs=[work('claim') for _ in range(141)]
    assert not work('claim')['available'] and len(set(j['requestId'] for j in jobs))==141
    assert sum(len(job['originals'])==1 for job in jobs[3:])==7 and 'PRIVATE_' not in json.dumps(jobs)
    sent={}
    for i,j in enumerate(jobs):
        ans=['Translated sample. '*5700+'翻訳末尾🌐'+str(i)] if i<3 else ['Translated issue '+str(i)]+['Example body. '*60]*(len(j['originals'])-1)
        sent[(docs+issues)[i]]=ans
        assert work('answer',requestId=j['requestId'],translations=ans)['accepted']
    call(owner,base+'/clients/'+client['client']['id'],'DELETE',expect=204)
    assert sum(r['status']=='review' for r in project(l)['items'])==141
    assert anon()==before
    compose('restart','web')
    compose('up','--wait','--no-deps','--no-build','web')
    assert sum(r['status']=='review' for r in project(l)['items'])==141
    assert all(not r['ai'] for r in project('guest')['items']) and anon()==before
    for k,value in sent.items():assert project(l+'?key='+k)['answer']==value,k
    print('PASS #166 G1 141 drafts survive a restart and translator key revocation, no public change')
    initial=project(l)
    sp.run(['node',str(root/'ops/public_translation_batch_ux.cjs')],env=env,timeout=120,check=True,
           input=json.dumps(dict(url=url,project=base,owner=po,keys=docs+issues)).encode())
    result=project(l)
    assert result['revision']==initial['revision']+1
    assert all(row['status']=='none' and row['published']==(row['key'] in sent) for row in result['items'])
    assert not any(r['ai'] for r in project('guest')['items'])
    def translations():
        return json.loads(re.search(b'<script id="guest-data" type="application/json">(.*?)</script>',anon(),re.S)[1])['translations']
    assert translations()=={'en':sent}
    rows=project('journal',user=auditor)['rows']
    logs=[r['entry'] for r in rows if r['entry']['action']=='locale.publish']
    assert len(logs)==1
    assert logs[0]['outcome']==f"en 141 {','.join(sent)} {initial['version']}"
    call(po,base+'/'+l,'POST',dict(action='publish',keys=docs+issues,revision=initial['revision'],
         version=initial['version'],confirmed=True),409)
    compose('restart','web')
    compose('up','--wait','--no-deps','--no-build','web')
    assert translations()=={'en':sent} and project(l)==result
    print('PASS #166 G2 G3 exact public texts, one revision and audit, stale repeat denied, no AI sharing, restart')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as temp:
        try:exercise(Path(temp))
        finally:compose('down','-v','--rmi','local')
