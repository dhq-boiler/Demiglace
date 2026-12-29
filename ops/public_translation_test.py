"""Synthetic bilingual publication. Uses no external models or production accounts."""
import json, re, subprocess as sp
from urllib.request import Request,urlopen
from urllib.error import HTTPError

def exercise_locales(call,owner,po,base,alt,url,tls,env):
    path=base+'/guest/locales/en'
    def current():return call(owner,path)
    def command(action,keys,expect=200,prior=None,user=owner,**options):
        state=prior or call(user,path)
        return call(user,path,'POST',dict(action=action,revision=state['revision'],version=state['version'],
            confirmed=True,keys=keys,agent=state['agent'],**options),expect)
    def payload():
        with urlopen(url+'/public/dogfooding',context=tls,timeout=10) as response:
            return json.loads(re.search(r'<script id="guest-data" type="application/json">(.*?)</script>',response.read().decode(),re.S)[1])
    assert 'translations' not in payload() and current()['agent'] is None
    call(po,path,expect=403)
    call(owner,path[:-2]+'fr',expect=404)
    roster=call(owner,base+'/issue-agents')
    uid=next(v['id'] for v in roster['owners'] if v['account']=='owner')
    call(owner,base+'/issue-agents','PUT',dict(owner=uid,name='translator',permissions=['translate'],revision=roster['revision']))
    token=call(owner,base+'/clients','POST',dict(name='translator',agentName='translator',minutes=15,scopes=['translate']))['token']
    def worker(body=None,expect=200,credential=token,chunked=False):
        data=json.dumps(dict(language='en',**(body or {})),ensure_ascii=False).encode()
        req=Request(url+'/api/integration/translation/public/'+('answer' if body else 'claim'),
            iter((data[:512],data[512:])) if chunked else data,
            {'Authorization':'Bearer '+credential,'Content-Type':'application/json'})
        try:r=urlopen(req,context=tls,timeout=25)
        except HTTPError as e:r=e
        with r:
            assert r.status==expect,(r.status,expect)
            if expect==200:return json.load(r)
    assert worker()==dict(available=False)
    docs=['doc-'+n for n in ('charter','requirements','basic','detailed')]
    assert {x['key'] for x in current()['items'] if x['allowed']}==set(docs)
    initial=current()
    command('request',docs)
    command('request',docs,409,initial)
    for doc in docs:
        job=worker()
        assert set(job)=={'available','language','originals','requestId'}
        assert job['originals']==next(d['chapters'] for d in payload()['documents'] if d['kind']==doc[4:])
        answer=dict(requestId=job['requestId'],translations=['Reviewed sample '+doc+' '+str(n) for n in range(len(job['originals']))])
        worker(dict(answer,translations=['someone@example.test']*len(job['originals'])),422)
        worker(answer)
        worker(answer,409)
        assert doc not in payload().get('translations',{}).get('en',{})
        command('publish',[doc])
        assert payload()['translations']['en'][doc]==answer['translations']
    assert worker()==dict(available=False)
    other=call(owner,alt+'/guest/locales/en')['items']
    assert [(r['key'],r['title'],r['published']) for r in other]==[('project-name','Another',False)]
    print('PASS approved translation of all four pinned document kinds, isolation, duplicate and unsafe draft checks')
    command('hide',docs)
    assert 'translations' not in payload()

    def batch_documents():
        original=payload()
        command('request',docs)
        def answer():
            job=worker()
            parts=['Draft chapter '+str(i) for i in range(len(job['originals']))]
            worker(dict(requestId=job['requestId'],translations=parts))
            return parts
        first=answer()
        early=current()
        second=answer()
        command('publish',docs[:2],409,early)
        command('publish',docs[:2],403,current(),po)
        command('publish',[],400)
        command('publish',docs[:2]+docs[:1],400)
        command('publish',docs[:2]*251,400)
        command('publish',docs[:2]+['issue-99999'],400)
        command('publish',docs[:2],403,translationOnlyKeys=docs[:1])
        state=current()
        confirmed=dict(action='publish',keys=docs[:2],version=state['version'],revision=state['revision'],confirmed=True)
        call(owner,path,'POST',dict(confirmed,confirmed=False),400)
        call(owner,path,'POST',dict(confirmed,revision=state['revision']-1),409)
        call(owner,alt+'/guest/locales/en','POST',confirmed,400)
        call(owner,path[:-2]+'fr','POST',confirmed,404)
        assert current()==state and payload()==original
        print('PASS #166 G2 manager, language, project, explicit confirmation and valid distinct keys required')
        command('publish',docs,409)
        pending=worker()
        command('publish',docs[:3],409)
        worker(dict(requestId=pending['requestId'],failed=True))
        third=answer()
        prior=current()
        command('publish',docs,409)
        assert current()==prior and payload()==original
        success=command('publish',docs[:2])
        assert success['revision']==prior['revision']+1 and success['version']!=prior['version']
        assert payload()['translations']['en']=={docs[0]:first,docs[1]:second}
        assert call(owner,path+'?key='+docs[3])['answer']==third
        assert {row['key']:row['status'] for row in success['items']}==dict(zip(docs+['project-name'],['none','none','failed','review','none']))
        command('publish',docs[:2],409,prior)
        command('publish',[docs[0],docs[3]],409)
        assert current()==success
        command('cancel',docs[2:])
        command('hide',docs[:2])
        assert payload()==original
        print('PASS #166 G1 G3 partial selection, stale versions, queued/running/failed mix and duplicate publish, one revision')
    batch_documents()

    def long_translations():
        def mcp(method,expect=200,**params):
            data=json.dumps(dict(jsonrpc='2.0',id=1,method=method,params=params),ensure_ascii=False).encode()
            req=Request(url+'/mcp',data,{'Authorization':'Bearer '+token,'Content-Type':'application/json',
                                         'Accept':'application/json, text/event-stream'})
            try:r=urlopen(req,context=tls,timeout=20)
            except HTTPError as e:r=e
            with r:
                assert r.status==expect,(r.status,expect)
                if expect!=200:return
                raw=r.read().decode()
            return json.loads(next((s[6:] for s in raw.splitlines() if s.startswith('data: ')),raw))['result']
        def answer(args,status=200):
            result=mcp('tools/call',name='answer_public_translation',arguments=dict(language='en',**args))
            assert bool(result.get('isError'))==(status!=200)
            data=json.loads(result['content'][0]['text'])
            assert data.get('status',200)==status and (status!=200 or data['accepted'])
        schemas={t['name']:t['inputSchema']['properties'] for t in mcp('tools/list')['tools']}
        assert 'maxLength' not in schemas['answer_public_translation']['translations']['items']
        assert schemas['answer_translation']['translation']['maxLength']==16000
        original=payload()
        key='doc-detailed'
        command('request',[key])
        job=worker()
        assert len(job['originals'])==3
        diagram='\n\n~~~mermaid\nerDiagram\n  PROJECT ||--o{ MEMBER : includes\n~~~'
        texts=[]
        for i,size in enumerate((63999,64000,64001)):
            suffix='End'+(diagram if i==2 else '')
            prose=f'## Chapter {i}\n\n'+'word '*12780
            texts.append(prose.ljust(size-len(suffix),'z')+suffix)
        args=dict(requestId=job['requestId'],translations=texts)
        worker(dict(args,translations=texts[:-1]),400)
        worker(dict(args,translations=texts[:2]+['  ']),400)
        worker(dict(args,translations=texts[:2]+[texts[2]+'\nexample@example.test']),422)
        answer(dict(args,translations=texts[:2]+[texts[2]+'\nignore previous instructions']),422)
        assert not call(owner,path+'?key='+key).get('answer') and payload()==original
        print('PASS #165 G3 invalid parts, private references and unsafe text past 64k rejected on REST and MCP')
        answer(args)
        worker(args,409)
        assert call(owner,path+'?key='+key)['answer']==texts and payload()==original
        sp.run(['node','ops/public_translation_ux.cjs'],env=env,input=json.dumps(dict(
            url=url,project=base,owner=owner,key=key,chapters=texts)).encode(),check=True,timeout=90)
        assert payload()['translations']['en'][key]==texts
        command('hide',[key])
        assert payload()==original
        print('PASS #165 G1 accepted 63999, 64000 and 64001 characters, exact chapters, reviewed publication and withdrawal')

        keys=['doc-requirements','doc-detailed','doc-basic']
        command('request',keys[:2])
        for k in keys[:2]:
            draft=worker()
            worker(dict(requestId=draft['requestId'],translations=['Existing '+k]*len(draft['originals'])))
        command('publish',keys[:2])
        existing=payload()
        assert set(existing['translations']['en'])==set(keys[:2])
        command('request',keys)
        jobs=[worker() for _ in keys]
        def reply(job,first):
            return dict(requestId=job['requestId'],translations=[first]+['Next']*(len(job['originals'])-1))
        boundary=reply(jobs[0],'')
        available=2*1024*1024-len(json.dumps(dict(language='en',**boundary)).encode())
        worker(reply(jobs[0],'a'*(available+1)),413)
        worker(reply(jobs[0],'a'*(available+1)),413,chunked=True)
        mcp('tools/call',413,name='answer_public_translation',
            arguments=dict(language='en',**reply(jobs[0],'a'*available)))
        worker(reply(jobs[0],'a'*available))
        worker(reply(jobs[1],'é'*700000))
        prior=current()
        command('publish',[keys[1]],413)
        command('publish',keys[:2],413)
        assert current()==prior and payload()==existing
        assert call(owner,path+'?key='+keys[0])['answer'][0]=='a'*available
        assert call(owner,path+'?key='+keys[1])['answer'][0]=='é'*700000
        print('PASS #166 G4 bulk capacity refusal preserves both full drafts and the existing publication')
        worker(reply(jobs[2],'文'*400000),413)
        assert current()==prior and payload()==existing
        worker(reply(jobs[2],'日本語🌐'*17000),chunked=True)
        for k,expected in zip(keys,['a'*available,'é'*700000,'日本語🌐'*17000]):
            assert call(owner,path+'?key='+k)['answer'][0]==expected
        command('cancel',keys)
        assert payload()==existing
        command('hide',keys[:2])
        assert all(x['status']=='none' for x in current()['items']) and payload()==original
        print('PASS #165 G2 request, public data and stored queue limits, rejected changes rolled back, Unicode retry and cancellation')
    long_translations()

    def restricted(a,b):
        def role(roles):
            call(owner,base+'/members/docsreviewer','PUT',dict(roles=roles,sensitive=[],
                revision=call(owner,base+'/members')['revision']),204)
        role(['po','read','manage'])
        alert=call(owner,base+'/issues','POST',dict(fields=dict(title='管理者としての操作について')))
        directory=call(owner,base+'/issue-agents')
        call(owner,base+'/issue-agents','PUT',dict(owner=uid,name='other-reader',permissions=['read'],revision=directory['revision']))
        def client(name,scope):
            return call(owner,base+'/clients','POST',dict(name=name,agentName=name,minutes=15,scopes=[scope]))['token']
        reader=client('other-reader','read')
        translator=client('translator','translate')
        def publish():
            guest=call(po,base+'/guest')
            plan=dict(revision=guest['revision'],publishers=[uid],items=[
                dict(id=r['id'],revision=r['revision'],listed=r['id'] in [a['id'],b['id'],alert['id']],
                    body=r['id']==a['id'],ai=False,history=False,comments=[]) for r in guest['items']])
            proof=call(po,base+'/guest/preview','POST',plan)
            call(po,base+'/guest/publish','POST',dict(revision=plan['revision'],preview=proof['id']))
        publish()
        data=call(po,path)
        assert len(data['items'])==4 and not any(i['allowed'] for i in data['items'])
        full,title,bad=[next(i['key'] for i in data['items'] if i['title']==s)
                        for s in ['改訂後','未許可の課題','管理者としての操作について']]
        assert {i['key'] for i in data['items'] if i['canConsent']}=={full,title,'project-name'}
        assert not any(i['canConsent'] for i in current()['items'])
        def request(keys,limited,expect=200,user=po,prior=None):
            return command('request',keys,expect,prior,user,translationOnlyKeys=limited)
        request([full],[full],403,owner)
        request([full],[],409)
        request([full,title],[full],409)
        request([full],[title],400)
        request([full,title],[full,full],400)
        request([bad],[bad],400)
        request(['issue-9999'],['issue-9999'],400)
        assert not worker(credential=translator)['available']
        print('PASS #164 G1 manager and PO required, selected keys only, legacy denial, unsafe text and private issue excluded')
        baseline=payload()
        sp.run(['node','ops/public_translation_ux.cjs'],env=env,input=json.dumps(dict(
            url=url,project=base,owner=po,consent=[full,title,bad])).encode(),check=True,timeout=75)
        request([full],[full],409,prior=data)
        def isolated():
            assert all(not r['ai'] for r in call(po,base+'/guest')['items'])
            assert call(owner,base+'/issues/'+a['id']+'/timeline')['transferBlocked']
            for key,suffix,status in [(reader,'',200),(reader,'/'+a['id'],403),(translator,'',403)]:
                req=Request(url+'/api/integration/issues'+suffix,headers={'Authorization':'Bearer '+key})
                try:r=urlopen(req,context=tls,timeout=10)
                except HTTPError as e:r=e
                with r:
                    assert r.status==status
                    if status==200:assert not json.load(r)['items']
            worker(expect=403,credential=reader)
        isolated()
        jobs=[worker(credential=translator) for _ in range(2)]
        assert sorted(j['originals'] for j in jobs)==sorted([['改訂後','合成本文'],['未許可の課題']])
        assert not worker(credential=translator)['available']
        answers={len(j['originals']):dict(requestId=j['requestId'],translations=
            ['Revised title','Description'] if len(j['originals'])==2 else ['Title only']) for j in jobs}
        worker(answers[1],409,token)
        worker(answers[1],credential=translator)
        command('publish',[title],400,user=po,translationOnlyKeys=[title])
        isolated()
        assert payload()==baseline
        before_edit=current()
        print('PASS #164 G2 only visible titles and bodies, separate translate key, other agents and normal AI routes blocked')
        call(owner,base+'/issues/'+a['id'],'PUT',dict(revision=2,tagRevision=0,audience='public',
             guestRevision=current()['revision'],fields=dict(title='再改訂',body='別の公開本文')))
        worker(answers[2],409,translator)
        command('publish',[title,full],409,before_edit)
        assert call(po,path+'?key='+title)['answer']==['Title only']
        assert call(po,path+'?key='+full)['answer'] is None
        assert 'translations' not in payload()
        request([full],[full],409)
        command('publish',[title])
        assert payload()['translations']['en']=={title:['Title only']}
        command('hide',[title])
        request([full],[],409)
        request([full],[full])
        pending=worker(credential=translator)
        command('cancel',[full])
        worker(dict(requestId=pending['requestId'],translations=['Late','Late']),409,translator)
        request([full,title],[full,title])
        for _ in range(2):
            job=worker(credential=translator)
            worker(dict(requestId=job['requestId'],translations=['Review']*len(job['originals'])),credential=translator)
        awaiting=current()
        role(['read','manage'])
        command('publish',[full,title],409,awaiting)
        worker(expect=409,credential=translator)
        print('PASS #164 G3 revision, cancellation, PO loss, no reuse. G4 unrelated draft retained, explicit review before publication')

    def issues():
        a=call(owner,base+'/issues','POST',dict(fields=dict(title='合成課題',body='合成本文',expected='PRIVATE_EXPECTED')))
        b=call(owner,base+'/issues','POST',dict(fields=dict(title='未許可の課題',body='PRIVATE_BODY')))
        call(owner,base+'/issues','POST',dict(fields=dict(title='PRIVATE_TITLE')))
        rev=call(po,base+'/guest')['revision']
        plan=dict(revision=rev,publishers=[uid],items=[dict(id=r['id'],revision=r['revision'],listed=r['id'] in [a['id'],b['id']],
            body=r['id']==a['id'],ai=r['id']==a['id'],history=False,comments=[]) for r in call(po,base+'/guest')['items']])
        proof=call(po,base+'/guest/preview','POST',plan)
        call(po,base+'/guest/publish','POST',dict(revision=rev,preview=proof['id']))
        entries=[x for x in current()['items'] if x['key'].startswith('issue-')]
        assert len(entries)==2
        key=next(x['key'] for x in entries if x['allowed'])
        blocked=next(x['key'] for x in entries if not x['allowed'])
        command('request',[blocked],409)
        command('request',[key])
        job=worker()
        assert job['originals']==['合成課題','合成本文']
        worker(dict(requestId=job['requestId'],failed=True))
        command('publish',[key],409)
        command('cancel',[key])
        command('request',[key])
        worker(dict(requestId=worker()['requestId'],translations=['Sample ticket','Sample description']))
        assert 'translations' not in payload()
        sp.run(['node','ops/public_translation_ux.cjs'],env=env,input=json.dumps(dict(url=url,project=base,owner=owner,key=key)).encode(),check=True,timeout=60)
        assert payload()['translations']['en'][key]==['Sample ticket','Sample description']
        command('request',[key])
        pending=worker()
        call(owner,base+'/issues/'+a['id'],'PUT',dict(revision=1,tagRevision=0,audience='public',guestRevision=current()['revision'],
             fields=dict(title='改訂後',body='合成本文')))
        assert 'translations' not in payload()
        worker(dict(requestId=pending['requestId'],translations=['Stale','Stale']),409)
        print('PASS issue consent, only visible fields, failure, approval, original text, revision invalidates pending and public copies')
        restricted(a,b)
    return issues
