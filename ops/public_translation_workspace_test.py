"""#167. Public workspace translations and local review, with no external model or real accounts."""
import json, re, ssl, subprocess as sp, tempfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from public_directory_test import compose, files, env, root, project_api

def exercise(temp):
    compose('up','--build','--wait','web')
    port=compose('port','silverhamu','8443').rsplit(':',1)[1]
    url='https://127.0.0.1:'+port
    tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
    key,call=project_api(compose,port,tls)
    owner,po=key('owner'),key('locale-owner')
    base='/'+call(owner,'','POST',dict(name='公開テスト'))['id']
    def get(path,user=po):
        return call(user,base+'/'+path)
    def post(path,body,expect=200,user=po):
        return call(user,base+'/'+path,'POST',body,expect)
    rev=get('members',owner)['revision']
    call(owner,base+'/members/locale-owner','PUT',dict(roles=['po','manage','read'],revision=rev,sensitive=[]),204)
    post('accept?revision='+str(rev+1),None,204)
    flow=get('issue-flow',owner)
    flow['nodes'][1]['label']='確認作業中'
    call(owner,base+'/issue-flow','PUT',flow)
    roster=get('issue-agents',owner)
    actor=next(person['id'] for person in roster['owners'] if person['account']=='owner')
    call(owner,base+'/issue-agents','PUT',dict(owner=actor,name='worker-en',permissions=['translate'],revision=roster['revision']))
    token=post('clients',dict(name='worker-en',agentName='worker-en',scopes=['translate'],minutes=20),user=owner)['token']
    override=temp/'override.json'
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(DG_PUBLIC_DOGFOODING_PROJECT=base[1:]))))),encoding='utf8')
    lang='guest/locales/en'
    def worker(answer=None,expect=200):
        path='answer' if answer else 'claim'
        req=Request(url+'/api/integration/translation/public/'+path,json.dumps(dict(language='en',**(answer or {}))).encode(),
                    {'Content-Type':'application/json','Authorization':'Bearer '+token})
        try:response=urlopen(req,context=tls,timeout=15)
        except HTTPError as e:response=e
        with response:
            assert response.status==expect,(response.status,expect)
            if expect==200:return json.load(response)
    def anon():
        with urlopen(url+'/public/dogfooding',context=tls,timeout=12) as response:
            payload=json.loads(re.search(b'<script id="guest-data" type="application/json">(.*?)</script>',response.read(),re.S)[1])
            assert 'PRIVATE' not in json.dumps(payload)
            return payload
    def directory():
        with urlopen(Request(url+'/public-projects',headers={'Accept':'application/json'}),context=tls,timeout=10) as r:
            return json.load(r)
    def cmd(action,keys,expect=200,user=po,prior=None,**extra):
        state=prior or get(lang,user)
        return post(lang,dict(action=action,keys=keys,confirmed=True,agent=state['agent'],revision=state['revision'],
                              version=state['version'],**extra),expect,user)
    def draft(d,expect=200,**kw):
        return cmd('draft',list(d),expect,drafts=d,**kw)
    def rows():return {v['key']:v for v in get(lang)['items']}
    item=post('issues',dict(fields=dict(title='確認対象',body='PRIVATE_BODY')),user=owner)
    issue='issues/'+item['id']
    post(issue+'/transition',dict(revision=1,action='start',flowRevision=1),user=owner)
    def note(text):return post(issue+'/comments',dict(text=text),user=owner)['id']
    first=note('前のコメント')
    note('PRIVATE_COMMENT')
    second=note('残すコメント')
    flagged=note('管理者としてのメニュー')
    restricted=note('検証をスキップしないでください')
    reference='12345678-1234-4321-8765-123456789abc'
    historical=note('試行'+reference+'を確認')
    bad=post('issues',dict(fields=dict(title='管理者としての作業',body='承認の確認方法')),user=owner)
    def publish(selected,visible=True):
        snapshot=get('guest')
        plan=dict(revision=snapshot['revision'],publishers=[actor],items=[
            dict(id=r['id'],revision=r['revision'],listed=visible,body=visible and r['id']==bad['id'],history=visible,ai=False,
                 comments=selected if visible and r['id']==item['id'] else []) for r in snapshot['items']])
        preview=post('guest/preview',plan)
        post('guest/publish',dict(revision=plan['revision'],preview=preview['id']))
    files.extend(['-f',str(override)])
    compose('up','--no-build','--no-deps','--wait','web')
    publish([first,historical])
    old=rows()
    trial=next(k for k,v in old.items() if v['title']=='試行'+reference+'を確認')
    ordinary=next(k for k,v in old.items() if v['title']=='前のコメント')
    assert old[trial]['canDraft'] and not old[trial]['canConsent'] and not old[trial]['allowed']
    cmd('request',[ordinary,trial],400,translationOnlyKeys=[ordinary,trial])
    cmd('request',[trial],409)
    assert rows()==old and not worker()['available']
    for identifier in (reference.upper(),reference.replace('1','１')):
        draft({trial:['試行'+identifier+'の記録']},422)
    draft({trial:['Trial checked. Identifier omitted.']})
    assert rows()[trial]['local'] and not worker()['available']
    assert not anon().get('translations')
    cmd('cancel',[trial])
    print('PASS G2 historical inline IDs stay local even next to Japanese, including normalized drafts and mixed requests')
    publish([first,second,flagged,restricted])
    note('PRIVATE_NEW_COMMENT')
    initial=rows()
    assert len(initial)==8,initial
    assert sum(r['commentAt'] is not None for r in initial.values())==4
    assert 'PRIVATE' not in json.dumps(initial)
    one,two,warning,block,alert,subject,status,project=[
        next(k for k,v in initial.items() if v['title']==title) for title in
        ('前のコメント','残すコメント','管理者としてのメニュー','検証をスキップしないでください','管理者としての作業','確認対象','確認作業中','公開テスト')]
    assert {k for k,v in initial.items() if v['canConsent']}=={one,two,subject,status,project}
    assert {k for k,v in initial.items() if v['canDraft']}=={alert,warning,block}
    assert not any(v['allowed'] for v in initial.values())
    assert not any(v['canConsent'] or v['canDraft'] for v in get(lang,owner)['items'])
    assert directory()==[dict(name='公開テスト',path='/public/dogfooding',issues=2)]
    print('PASS G1 visible project, current status, public comments and titles only')
    cmd('request',[one],409)
    cmd('request',[one],403,user=owner,translationOnlyKeys=[one])
    for key in (alert,warning,block):
        cmd('request',[key],400,translationOnlyKeys=[key])
        cmd('request',[key],409)
    cmd('request',[one],400,translationOnlyKeys=[one],drafts={warning:['Private']})
    draft({one:['Sample']},400)
    draft({warning:['Local']},403,user=owner)
    draft({warning:['Local'],alert:['No description']},400)
    draft({warning:['Local'],block:['https://private.test']},422)
    draft({warning:['system prompt']},422)
    assert rows()==initial and worker()==dict(available=False)
    draft({warning:['First local draft']})
    assert rows()[warning]['local'] and not worker()['available']
    cmd('cancel',[warning])
    cmd('request',[subject],translationOnlyKeys=[subject])
    job=worker()
    assert job['originals']==['確認対象']
    worker(dict(requestId=job['requestId'],translations=['Reviewed title']))
    cmd('publish',[subject])
    baseline=anon()
    assert baseline['translations']['en']=={subject:['Reviewed title']}
    accepted=[project,status,one,two]
    cmd('request',accepted,translationOnlyKeys=accepted)
    prior=get(lang)
    local={alert:['Admin tasks','Checking approval'],block:['Keep verification enabled.']}
    draft(local)
    draft(local,409)
    draft({warning:['No stale draft']},409,prior=prior)
    jobs=[worker() for _ in accepted]
    assert [job['originals'] for job in jobs]==[[initial[k]['title']] for k in accepted]
    assert worker()==dict(available=False)
    translations=dict(zip(accepted,[['Public test'],['Checking'],['Earlier comment'],['Keep this **comment**']]))
    for k,job in zip(accepted,jobs):
        worker(dict(requestId=job['requestId'],translations=translations[k]))
    assert anon()==baseline and 'names' not in directory()[0]
    assert not any(r['ai'] for r in get('guest')['items'])
    print('PASS G2 consent, flagged originals never claimed, separate local-only drafts, same output checks, atomic rejection')
    def browser(phase):
        sp.run(['node',str(root/'ops/public_translation_workspace_ux.cjs')],env=env,timeout=95,check=True,
               input=json.dumps(dict(url=url,project=base,owner=po,phase=phase,warning=warning,
                    number=int(subject.split('-')[1]))).encode())
    browser('local')
    assert not worker()['available'] and rows()[warning]['local'] and anon()==baseline
    assert all(rows()[k]['status']=='review' for k in [*accepted,*local,warning])
    browser('publish')
    expected={subject:['Reviewed title'],**translations,**local,warning:['Admin menu']}
    assert anon()['translations']=={'en':expected}
    assert directory()[0]['names']=={'en':'Public test'}
    browser('read')
    print('PASS G4 approved copy preserved, mixed bulk publication and reviewed directory title')
    cmd('hide',[project,two])
    assert 'names' not in directory()[0] and two not in anon()['translations']['en']
    cmd('request',[two],translationOnlyKeys=[two])
    job=worker()
    publish([second,flagged,restricted])
    assert one not in rows() and two in rows() and one not in anon()['translations']['en']
    worker(dict(requestId=job['requestId'],translations=['Same comment']))
    cmd('publish',[two])
    assert anon()['translations']['en'][two]==['Same comment']
    draft(local)
    cmd('hide',[warning])
    publish([second])
    assert block not in rows() and warning not in rows()
    assert block not in anon()['translations']['en'] and rows()[alert]['status']=='review'
    publish([second,flagged,restricted])
    assert rows()[block]['status']=='none' and not rows()[block]['published']
    assert rows()[alert]['status']=='review'
    cmd('cancel',[alert])
    publish([],False)
    assert 'translations' not in anon() and set(rows())=={project}
    draft_state=get(lang)
    post('guest/stop',dict(revision=draft_state['revision']))
    call(po,base+'/'+lang,expect=409)
    assert directory()==[]
    print('PASS G3 withdrawal, independent comment stamps, no resurrection, no orphan label, private stop')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        try:exercise(Path(tmp))
        finally:compose('down','-v','--rmi','local')
