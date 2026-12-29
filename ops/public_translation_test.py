"""Synthetic bilingual publication. Uses no external models or production accounts."""
import json, re, subprocess as sp
from urllib.request import Request,urlopen
from urllib.error import HTTPError

def exercise_locales(call,owner,po,base,alt,url,tls,env):
    path=base+'/guest/locales/en'
    def current():return call(owner,path)
    def command(action,keys,expect=200,prior=None):
        state=prior or current()
        return call(owner,path,'POST',dict(action=action,revision=state['revision'],version=state['version'],
            confirmed=True,keys=keys,agent=state['agent']),expect)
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
    def worker(body=None,expect=200):
        req=Request(url+'/api/integration/translation/public/'+('answer' if body else 'claim'),
            json.dumps(dict(language='en',**(body or {}))).encode(),
            {'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        try:r=urlopen(req,context=tls,timeout=10)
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
    assert call(owner,alt+'/guest/locales/en')['items']==[]
    print('PASS approved translation of all four pinned document kinds, isolation, duplicate and unsafe draft checks')
    command('hide',docs)
    assert 'translations' not in payload()

    def issues():
        a=call(owner,base+'/issues','POST',dict(fields=dict(title='合成課題',body='合成本文',expected='PRIVATE_EXPECTED')))
        b=call(owner,base+'/issues','POST',dict(fields=dict(title='未許可の課題')))
        call(owner,base+'/issues','POST',dict(fields=dict(title='PRIVATE_TITLE')))
        rev=call(po,base+'/guest')['revision']
        plan=dict(revision=rev,publishers=[uid],items=[dict(id=r['id'],revision=r['revision'],listed=r['id'] in [a['id'],b['id']],
            body=r['id']==a['id'],ai=r['id']==a['id'],history=False,comments=[]) for r in call(po,base+'/guest')['items']])
        proof=call(po,base+'/guest/preview','POST',plan)
        call(po,base+'/guest/publish','POST',dict(revision=rev,preview=proof['id']))
        assert len(current()['items'])==2
        key=next(x['key'] for x in current()['items'] if x['allowed'])
        blocked=next(x['key'] for x in current()['items'] if not x['allowed'])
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
    return issues
