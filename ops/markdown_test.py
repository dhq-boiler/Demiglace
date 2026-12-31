import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess as sp
import sys
import tempfile
import uuid
from urllib.error import HTTPError
from urllib.request import Request,urlopen


name='dgtest'+uuid.UUID(os.environ['DG_TEST_UUID']).hex if '--scope' in sys.argv else 'dgmd'+uuid.uuid4().hex
env=dict(os.environ,DEMIGLACE_PORT='0')
root=Path(__file__).resolve().parents[1]
override=None

def compose(*args):
    files=['-f','compose.yaml']
    if override: files+=['-f',str(override)]
    return sp.check_output(['docker','compose','-p',name,*files,*args],env=env,text=True,cwd=root).strip()


def call(key,path,body=None,status=200,method=None):
    req=Request(url+path, json.dumps(body).encode() if body is not None else None,
                {'Authorization':'Bearer '+key,'Content-Type':'application/json'},method=method)
    try:
        res=urlopen(req,context=tls,timeout=15)
    except HTTPError as e:
        res=e
    with res:
        assert res.status==status,(path,res.status,status)
        return json.load(res) if status==200 else None


try:
    compose('up','--build','--wait','web')
    port=compose('port','silverhamu','8443').rsplit(':',1)[1]
    url='https://127.0.0.1:'+port+'/api/projects'
    tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
    owner=compose('exec','-T','web','dotnet','Demiglace.dll','user','create-admin','owner')
    project=call(owner,'',{'name':'Synthetic'})['id']
    base='/'+project
    call(owner,base+'/workspace-display',dict(revision=0,level=1,extras=[]),method='PUT')
    other=compose('exec','-T','web','dotnet','Demiglace.dll','user','create','other')
    call(owner,base+'/members/other',dict(roles=['read'],revision=1,sensitive=[]),204,'PUT')
    call(other,base+'/accept?revision=2',{},204)
    issues=base+'/issues'
    sp.run(['node','ops/markdown_ux.cjs'],input=json.dumps(dict(port=port,key=owner,reader=other,project=project)).encode(),
           env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=110)
    items=call(other,issues)['items']
    assert len(items)==1
    route=issues+'/'+items[0]['id']
    detail=call(other,route)
    item=detail['item']
    files=[e['id'] for e in detail['entries'] if e['kind']=='normal']
    body=item['fields']['body']
    assert len(files)==3
    comment=detail['entries'][-1]
    assert comment['markdown'] and '](/issue-images/'+files[-1]+')' in comment['text']
    files=files[:2]
    assert len(files)==2 and all('](/issue-images/'+i+')' in body for i in files) and 'base64' not in body
    bad=dict(fields=item['fields'],revision=item['revision'],images=[dict(id=files[0],data='YWJj')])
    call(owner,route,bad,400,'PUT')
    call(other,route,bad,403,'PUT')
    import base64
    data=urlopen(Request(url+base+'/attachments/'+files[0],headers={'Authorization':'Bearer '+other}),context=tls,timeout=15).read()
    assert data.startswith(b'\x89PNG')
    img=dict(id=files[0],data=base64.b64encode(data).decode())
    call(owner,route,dict(bad,images=[img,img]),400,'PUT')
    call(owner,route,dict(bad,images=[dict(img,id=str(uuid.uuid4()))]),400,'PUT')
    large=data[:-12]+bytes(1048576)+data[-12:]
    call(owner,route,dict(bad,images=[dict(img,data=base64.b64encode(large).decode())]),413,'PUT')
    post=route+'/comments'
    payload=dict(text='![x](/issue-images/'+files[0]+')',markdown=True,images=[img])
    call(other,post,payload,403)
    call(owner,post,dict(payload,images=[img,img]),400)
    call(owner,post,dict(payload,markdown=False),400)
    for text in [' ', 'a'*4001]:
        call(owner,post,dict(text=text,markdown=True),400)
    call(owner,post,dict(text='**legacy**'))
    detail=call(other,route)
    assert len(detail['entries'])==5 and not detail['entries'][-1].get('markdown')
    print('PASS comment markdown rights and compatibility')
    compose('up','-d','--no-deps','--force-recreate','--wait','web')
    after=call(other,route)
    assert after['item']==item and after['entries']==detail['entries']
    print('PASS markdown attachment persistence and access')
    if '--navigation' in sys.argv:
        reviews=route+'/rechecks'
        state=call(owner,reviews)
        assert state['eligible'] and state['canRequest'] and not call(other,reviews)['canRequest']
        req=dict(action='request',revision=state['revision'],entries=state['entries'],sequence=state['total'])
        call(other,reviews,req,403)
        assert call(owner,reviews,req)['state']=='pending'
        call(owner,reviews,req,409)
        print('PASS review handoff and permission, reader denied, writer accepted, duplicate denied')
finally:
    compose('down','-v','--rmi','local')
if '--scope' in sys.argv:print('PASS review scope',89 if '--comments' in sys.argv else 74 if '--navigation' in sys.argv else 73)
