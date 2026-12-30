"""#168. Only synthetic, manually entered translations in an isolated Compose project."""
import json
from pathlib import Path
import ssl
import subprocess
import tempfile
from public_directory_test import compose, files, env, root, project_api


def exercise(folder):
    compose('up','--build','--wait','web')
    port=compose('port','silverhamu','8443').rsplit(':',1)[1]
    tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
    key,call=project_api(compose,port,tls)
    owner=key('owner')
    base,other=['/'+call(owner,'','POST',dict(name=name))['id'] for name in ['表示試験','別の案件']]
    def invite(name,roles):
        account=key(name)
        rev=call(owner,base+'/members')['revision']
        call(owner,base+'/members/'+name,'PUT',dict(roles=roles,revision=rev,sensitive=[]),204)
        call(account,base+'/accept?revision='+str(rev+1),'POST',expect=204)
        return account
    po=invite('locale-owner',['po','manage','read'])
    reader=invite('book-reader',['read'])
    audit=invite('observer',['audit'])
    actor=next(p['id'] for p in call(owner,base+'/issue-agents')['owners'] if p['account']=='owner')
    def issue(title,body,project=base):
        return call(owner,project+'/issues','POST',dict(fields=dict(title=title,body=body)))
    private=issue('内部限定','非公開の本文')
    full=issue('管理者としての作業','## 月次集計')
    brief=issue('管理者としての確認','INTERNAL_BODY')
    untranslated=issue('原文のみ','原文')
    for n in range(5,41):
        issue('課題 '+str(n),'')
    last=issue('管理者としての月末作業','')
    issue('別の課題','',other)
    twin=issue(full['fields']['title'],full['fields']['body'],other)
    assert twin['number']==full['number']==2
    path=base+'/issues'
    def text(row):return path+'/'+row['id']+'/published-text'
    assert not call(reader,path)['translatedTitles']
    assert not call(reader,text(full))['copies']
    config=folder/'public.json'
    config.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(
        DG_PUBLIC_DOGFOODING_PROJECT=base[1:]))))),encoding='utf8')
    files.extend(['-f',str(config)])
    compose('up','--no-build','--no-deps','--wait','web')
    def settings():return call(po,base+'/guest')
    snapshot=settings()
    plan=dict(revision=snapshot['revision'],publishers=[actor],items=[
        dict(id=row['id'],revision=row['revision'],listed=row['number'] in (2,3,4,41),
             body=row['number'] in (2,4,41),comments=[],ai=False,history=False)
        for row in snapshot['items']])
    preview=call(po,base+'/guest/preview','POST',plan)
    call(po,base+'/guest/publish','POST',dict(revision=plan['revision'],preview=preview['id']))
    published={i['number']:i['publicNumber'] for i in settings()['items'] if i['listed']}
    assert published=={2:1,3:2,4:3,41:4}
    locale=base+'/guest/locales/en'
    def drafts(action,values):
        state=call(po,locale)
        return call(po,locale,'POST',dict(action=action,keys=list(values),version=state['version'],
            revision=state['revision'],confirmed=True,**(dict(drafts=values) if action=='draft' else {})))
    copies={'issue-1':['Administrator tasks','## Monthly totals'],'issue-2':['Review settings'],
            'issue-4':['Closing the month']}
    drafts('draft',copies)
    pending=call(reader,path)
    assert not pending['translatedTitles'] and not call(reader,text(full))['copies']
    drafts('publish',copies)
    result=call(reader,path)
    assert result['listStamp']!=pending['listStamp']
    assert result['translatedTitles']=={'2':{'en':'Administrator tasks'},'3':{'en':'Review settings'}}
    assert 'Monthly totals' not in json.dumps(result)
    assert call(reader,path+'?page=1')['translatedTitles']=={'41':{'en':'Closing the month'}}
    assert call(reader,path+'?pages=25')['translatedTitles'].keys()=={'2','3','41'}
    assert call(reader,text(full))['copies']==dict(en=copies['issue-1'])
    assert call(reader,text(brief))['copies']==dict(en=copies['issue-2'])
    assert not call(reader,text(private))['copies'] and not call(reader,text(untranslated))['copies']
    print('PASS G1 approved titles and bodies, public and internal IDs differ, title-only and 40/41 boundary')
    summary=call(audit,base+'/views/issues')
    assert summary['translatedTitles']==result['translatedTitles']
    assert all(v not in json.dumps(summary) for v in ('Monthly totals','INTERNAL_BODY',full['id']))
    call(audit,text(full),expect=403)
    call(None,text(full),expect=401)
    call(reader,other+'/issues/'+twin['id']+'/published-text',expect=404)
    assert not call(owner,other+'/issues')['translatedTitles']
    assert not call(owner,other+'/issues/'+twin['id']+'/published-text')['copies']
    assert call(owner,path+'/'+full['id'])['item']['fields']==full['fields']
    assert 'Administrator tasks' not in json.dumps(call(owner,path+'/'+full['id']+'/export/json'))
    print('PASS G4 no unapproved copies, no bodies in oversight, no cross-project or export substitution')
    subprocess.run(['node',str(root/'ops/member_translation_ux.cjs')],check=True,env=env,timeout=145,
        input=json.dumps(dict(url='https://127.0.0.1:'+port,project=base,other=other,
            owner=owner,reader=reader,audit=audit,po=po,full=full,brief=brief,copies=copies)).encode())
    call(reader,text(full),expect=404)
    updated=call(owner,path+'/'+full['id'])['item']['fields']
    assert updated['title']=='変更後の原文' and updated['body']=='## 下書き'
    assert not call(owner,text(full))['copies']
    assert not any(row['ai'] for row in settings()['items'])
    assert not call(owner,base+'/clients')
    call(po,base+'/guest/stop','POST',dict(revision=settings()['revision']))
    assert not call(owner,path)['translatedTitles'] and not call(owner,text(brief))['copies']
    assert not call(audit,base+'/views/issues')['translatedTitles']
    print('PASS G3 original edits only, G4 revision, revocation and Private, zero AI grants and clients')


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        try:exercise(Path(tmp))
        finally:compose('down','-v','--rmi','local')
