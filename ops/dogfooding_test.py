"""Only reviewed projections from the opted-in project are public."""
import json
import os
from pathlib import Path
import re
import ssl
import subprocess as sp
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import uuid

root=Path(__file__).resolve().parents[1]
env=dict(os.environ,DEMIGLACE_PORT='0',NODE_PATH=str(root/'artifacts/ui/node_modules'))
files=['-f','compose.yaml']
name='dgtest'+uuid.UUID(os.environ['DG_TEST_UUID']).hex if '--scope' in sys.argv else 'dgpublic'+uuid.uuid4().hex
route='/public/dogfooding'

def compose(*args):
    return sp.check_output(['docker','compose','-p',name,*files,*args],env=env,text=True,cwd=root).strip()

def read(path,method='GET',status=200,headers=None,data=None):
    request=Request(url+path,data,headers or {},method=method)
    try:
        response=urlopen(request,context=tls,timeout=15)
    except HTTPError as error:
        response=error
    with response:
        assert response.status==status,(path,response.status,status)
        return response.headers,response.read().decode()

def create(path,body):
    return json.loads(read('/api/projects'+path,'POST',200,{'Authorization':'Bearer '+owner,
        'Content-Type':'application/json'},json.dumps(body).encode())[1])

with tempfile.TemporaryDirectory() as temp:
    try:
        compose('up','--build','--wait','web')
        port=compose('port','silverhamu','8443').rsplit(':',1)[1]
        url='https://127.0.0.1:'+port
        tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
        read(route,status=404)
        owner=compose('exec','-T','web','dotnet','Demiglace.dll','user','create-admin','owner')
        project=create('',dict(name='Dogfooding'))['id']
        other=create('',dict(name='PRIVATE_OTHER'))['id']
        create('/'+other+'/issues',dict(fields=dict(title='PRIVATE_TITLE')))
        base='/api/projects/'+project
        def api(path, method='GET', body=None, status=200, user=owner):
            headers={'Authorization':'Bearer '+user,'Content-Type':'application/json'}
            result=read(base+path,method,status,headers,None if body is None else json.dumps(body).encode())[1]
            return json.loads(result) if status==200 and result else None

        def membership(account,roles):
            rev=api('/members')['revision']
            api('/members/'+account,'PUT',dict(revision=rev,roles=roles,sensitive=[]),204)
            return rev+1

        def invite(account,roles):
            token=compose('exec','-T','web','dotnet','Demiglace.dll','user','create',account)
            rev=membership(account,roles)
            api('/accept?revision='+str(rev),'POST',status=204,user=token)
            return token

        po=invite('guardian',['po','read','write','manage'])
        writer=invite('author',['read','write'])
        issues='/'+project+'/issues'
        hostile='</bdi><script>alert(1)</script> & {{nonce}}'
        titles=['完了',hostile]+['Test issue '+str(i) for i in range(41)]
        for title in titles:
            item=create(issues,dict(fields=dict(title=title,body='PRIVATE_BODY' if title!=titles[-1] else 'Approved description',
                                                environment='PRIVATE_ENV')))
        path='/issues/'+item['id']
        selected=api(path+'/comments','POST',dict(text='Approved comment'))['id']
        api(path+'/comments','POST',dict(text='PRIVATE_NOTE'))
        override=Path(temp)/'public.json'
        override.write_text(json.dumps({'services':{'web':{'environment':{'DG_PUBLIC_DOGFOODING_PROJECT':project}}}}))
        files.extend(['-f',str(override)])
        compose('up','--wait','--no-deps','--no-build','web')
        read(route,status=404)
        read('/api/projects/'+other+'/guest',status=404,headers={'Authorization':'Bearer '+owner})
        assert not api('/guest')['canManage']
        api('/issues','POST',dict(fields=dict(title='PRIVATE_EARLY'),audience='public',guestRevision=0),403)
        groups='/limited/groups'
        info=api(groups,user=po)['management']
        people={x['name']:x['id'] for x in info['candidates']}
        changes=dict(revision=0,publishers=[people['guardian']],items=[
            dict(id=x['id'],revision=x['revision'],listed=True,body=x['id']==item['id'],history=False,
                 comments=[selected] if x['id']==item['id'] else [],ai=x['id']==item['id'])
            for x in api('/guest',user=po)['items']])
        def project_visibility():
            directory=json.loads(read('/api/projects',headers={'Authorization':'Bearer '+owner})[1])
            visibility={x['id']:x['visibility'] for x in directory['projects']}
            assert visibility[other]=='private'
            return visibility[project]
        def candidates():
            return {x['id']:x['defaults'] for x in api('/guest/candidates',user=po)['items']}
        assert project_visibility()=='private'
        api('/guest/candidates',status=403,user=writer)
        defaults=candidates()
        assert len(defaults)==43 and all(x['listed'] and x['body'] and x['history'] for x in defaults.values())
        assert selected in defaults[item['id']]['comments']
        read(route,status=404)
        def check_visibility(cycle):
            sp.run(['node',root/'ops/dogfooding_ux.cjs'],input=json.dumps(dict(port=port,key=po,project=project,cycle=cycle)).encode(),
                   env=env,cwd=temp if '--scope' in sys.argv else root,check=True,timeout=95)
        check_visibility('first')
        def preview():
            return api('/guest/preview','POST',changes,user=po)
        def publish(proof,status=200):
            return api('/guest/publish','POST',dict(revision=changes['revision'],preview=proof['id']),status,po)
        def data(html):
            return json.loads(re.search(r'<script id="guest-data" type="application/json">(.*?)</script>',html,re.S)[1])
        def visible():
            return data(read(route)[1])['items']
        api('/guest/preview','POST',changes,403)
        empty=dict(revision=0,publishers=[],items=[dict(x,listed=False,body=False,comments=[],ai=False) for x in changes['items']])
        empty_page=data(api('/guest/preview','POST',empty,user=po)['html'])
        assert empty_page['items']==[] and empty_page['flow']==dict(nodes=[],edges=[])
        first=preview()
        read(route,status=404)
        api(path+'/comments','POST',dict(text='PRIVATE_NEWER'))
        publish(first,409)
        proof=preview()
        assert publish(proof)['revision']==1
        assert project_visibility()=='public'
        publish(proof,409)
        headers,html=read(route)
        assert 'no-store' in headers['Cache-Control'] and 'nonce-' in headers['Content-Security-Policy']
        assert 'unsafe-inline' not in headers['Content-Security-Policy'] and not headers.get('Set-Cookie')
        assert not any(value in html for value in ('PRIVATE_',project,other,item['id'],owner,hostile,selected))
        assert data(html)==data(proof['html'])
        rows=visible()
        assert [x['title'] for x in rows]==titles[::-1]
        assert rows[0]['body']=='Approved description' and rows[0]['events'][0]['text']=='Approved comment'
        assert all(x['body']==None and x['events']==[] for x in rows[1:])
        assert not read(route,'HEAD')[1]
        for method in ('POST','PUT','PATCH','DELETE'):
            read(route,method,405)
        read(route+'?project='+other,status=404)
        read(route+'/'+other,status=404)
        assert read('/api/projects',status=401)[0]
        api(path+'/transition','POST',dict(action='start',revision=1,flowRevision=0))
        assert visible()[0]['events'][-1]['after']=='対応中'
        print('PASS opt-in, all pages, field isolation, escaping, read-only methods and current state')

        def integration(token,issue='',status=200):
            result=read('/api/integration/issues'+issue,status=status,headers={'Authorization':'Bearer '+token})[1]
            return json.loads(result) if status==200 else None
        client=api('/clients','POST',dict(name='projection',minutes=30,scopes=['read']))['token']
        allowed='/'+item['id']
        assert not api(path+'/timeline')['transferBlocked'] and not api(path+'/rechecks')['transferBlocked']
        assert len(integration(client)['items'])==1
        assert 'PRIVATE_ENV' not in str(integration(client,allowed))
        integration(client,'/'+changes['items'][0]['id'],403)
        api(path,'PUT',dict(revision=2,fields=dict(title=titles[-1],body='PRIVATE_EDIT')),409)
        api(path,'PUT',dict(revision=2,fields=dict(title=titles[-1],body='New public text'),
                             guestRevision=2,audience='public'),user=po)
        assert visible()[0]['body']=='New public text'
        integration(client,allowed,403)
        assert not integration(client)['items']
        assert api(path+'/timeline')['transferBlocked'] and not api(path+'/rechecks')['canRequest']
        assert '未承認' in api(path+'/inspections')['block'] and '未承認' in api(path+'/translations')['block']
        public=dict(text='Fresh comment',audience='public',guestRevision=api('/guest')['revision'],parentRevision=3)
        api(path+'/comments','POST',public,403,writer)
        api(path+'/comments','POST',dict(public,guestRevision=0),409,po)
        api(path+'/comments','POST',dict(public,parentRevision=2),409,po)
        api(path+'/comments','POST',dict(public,text='![](/issue-images/file)'),422,po)
        api(path+'/comments','POST',dict(text='api_key=synthetic-example'),422,po)
        api(path+'/comments','POST',public,user=po)
        assert sum(e['text']=='Fresh comment' for e in visible()[0]['events'])==1
        assert sum(e['text']=='Fresh comment' for e in api(path)['entries'])==1
        snapshot=visible()
        api(path+'/comments','POST',dict(text='PRIVATE_AUTOMATION'))
        private=api('/issues','POST',dict(fields=dict(title='PRIVATE_TICKET')))
        api('/issues','POST',dict(fields=dict(title='Hidden parent',parent=private['id']),
                                  audience='public',guestRevision=api('/guest')['revision']),422,po)
        assert snapshot==visible()
        new=api('/issues','POST',dict(fields=dict(title='New public ticket',body='Public text'),
                                      audience='public',guestRevision=api('/guest')['revision']),user=po)
        assert visible()[0]['number']==len(titles)+1 and new['number']!=visible()[0]['number']
        print('PASS public updates, internal defaults, stale submissions, secret rejection, separate AI consent and revocation')

        def group(members,rev=0,suffix='',status=200):
            directory=api(groups,user=po)['management']
            return api(groups+suffix,'PUT' if suffix else 'POST',
                dict(projectRevision=directory['projectRevision'],accountRevision=directory['accountRevision'],
                     name=None if suffix else 'Response team',revision=rev,members=[people[m] for m in members]),status,po)
        group(['guardian'],status=403)
        suffix='/'+group(['owner'])['id']
        posts=groups+suffix+'/posts'
        api(posts,user=po,status=404)
        note=dict(groupRevision=1,title='PRIVATE_INCIDENT',text='PRIVATE_RECORD')
        root_post=api(posts,'POST',note)
        group(['owner','author'],1,suffix)
        api(posts,'POST',note,409)
        assert not api(posts,user=writer)['items']
        reply=posts+'?parent='+root_post['id']
        api(reply,'POST',dict(groupRevision=2,text='PRIVATE_RESPONSE'))
        api(reply,status=404,user=writer)
        anchored=posts+'?issue='+item['id']
        api(anchored,'POST',dict(groupRevision=2,text='PRIVATE_WORK'))
        assert len(api(anchored,user=writer)['items'])==1
        api(anchored+'&parent='+root_post['id'],status=404)
        group(['owner'],2,suffix)
        api(anchored,user=writer,status=404)
        group(['owner','author'],3,suffix)
        assert not api(anchored,user=writer)['items']
        assert 'PRIVATE_WORK' not in str(api(path))
        assert 'PRIVATE_' not in read(route)[1]
        print('PASS restricted audiences, parent bounds, removal and rejoin, isolation from ordinary issues')
        output = temp if '--scope' in sys.argv else root
        sp.run(['node',root/'ops/dogfooding_ux.cjs'],input=json.dumps(dict(port=port,key=po,participant=owner,project=project,
               count=len(titles)+1)).encode(),env=env,cwd=output,check=True,timeout=125)
        assert api('/publication',user=po)['workspace']
        membership('author',['manage'])
        api(anchored,status=403,user=writer)
        membership('author',['read','write'])
        api(anchored,status=404,user=writer)
        group(['owner','author'],4,suffix)
        assert not api(anchored,user=writer)['items']
        compose('exec','-T','web','dotnet','Demiglace.dll','user','disable','author')
        writer=compose('exec','-T','web','dotnet','Demiglace.dll','user','rotate','author')
        api(anchored,status=404,user=writer)
        assert len(api(groups+suffix+'/audit',user=po)['items'])==5
        print('PASS read loss and account suspension revoke group access across restorations')
        child=api('/issues','POST',dict(fields=dict(title='Child issue',parent=new['id']),
                  audience='public',guestRevision=api('/guest')['revision']),user=po)
        assert visible()[0]['title']=='Child issue'
        blocked=api(path+'/comments','POST',dict(text='INTERNAL_ONLY',audience='project'))['id']
        defaults=candidates()
        assert not defaults[private['id']]['listed'] and blocked not in defaults[item['id']]['eligible']
        assert defaults[child['id']]['parent']==new['id']
        forged=api('/guest',user=po)
        forged_plan=dict(revision=forged['revision'],publishers=forged['publishers'],items=[
            {k:x[k] for k in ('id','revision','listed','body','history','comments','ai')} for x in forged['items']])
        next(x for x in forged_plan['items'] if x['id']==item['id'])['comments'].append(blocked)
        api('/guest/preview','POST',forged_plan,400,po)
        revision=api('/guest')['revision']
        restrict='/guest/restrict/'+new['id']
        api(restrict,'POST',dict(revision=revision),403,writer)
        api(restrict,'POST',dict(revision=0),409,po)
        assert api(restrict,'POST',dict(revision=revision),user=po)['hidden']==2
        assert all(x['title'] not in ('Child issue','New public ticket') for x in visible())
        assert project_visibility()=='public' and 'INTERNAL_ONLY' not in read(route)[1]
        api('/issues/'+child['id']+'/comments','POST',dict(public,guestRevision=api('/guest')['revision'],parentRevision=1),403,po)
        print('PASS project visibility, inherited defaults, PO restriction and descendant removal')
        revision=api('/guest')['revision']
        api('/guest/stop','POST',dict(revision=revision),403,writer)
        api('/guest/stop','POST',dict(revision=revision))
        read(route,status=404)
        assert not any(x['listed'] or x['ai'] for x in api('/guest',user=po)['items'])
        assert project_visibility()=='private'
        defaults=candidates()
        assert defaults[item['id']]['listed'] and defaults[item['id']]['body']
        assert not any(defaults[x['id']]['listed'] for x in [new,private,child])
        assert blocked not in defaults[item['id']]['eligible']
        assert not defaults[changes['items'][0]['id']]['body']
        later=api('/issues','POST',dict(fields=dict(title='Ordinary private project issue'),audience='inherit',
                  guestRevision=api('/guest')['revision']),user=po)
        assert candidates()[later['id']]['listed']
        read(route,status=404)
        print('PASS immediate withdrawal, retained exclusions and private inheritance')
        for i in range(13):
            api('/issues','POST',dict(fields=dict(title='Large '+str(i),body='本文'*3900)))
        settings=api('/guest',user=po)
        changes=dict(revision=settings['revision'],publishers=[],items=[
            dict(id=x['id'],revision=x['revision'],listed=x['title'].startswith('Large ') or x['id']==item['id'],
                 body=x['title'].startswith('Large '),history=x['id']==item['id'],comments=[],ai=False)
            for x in settings['items']])
        publish(preview())
        rows=visible()
        assert len(rows)==14 and rows[0]['body']=='本文'*3900
        assert [e['kind'] for e in rows[-1]['events']]==['created','step']
        assert rows[-1]['number']==43 and not rows[-1]['body']
        compose('up','--force-recreate','--no-deps','--no-build','--wait','web')
        assert visible()==rows
        membership('guardian',['read','write','manage'])
        read(route,status=404)
        membership('guardian',['po','read','write','manage'])
        read(route,status=404)
        assert not any(x['listed'] for x in api('/guest',user=po)['items'])
        print('PASS large publication, stable links, explicit historic transitions and revoked owner term')
        check_visibility('reopen')
    finally:
        compose('down','-v','--rmi','local')
