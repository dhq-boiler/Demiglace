"""The public index discloses only titles and status labels from one opt-in project."""
from html import unescape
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
        project=create('',dict(name='PRIVATE_PROJECT'))['id']
        other=create('',dict(name='PRIVATE_OTHER'))['id']
        create('/'+other+'/issues',dict(fields=dict(title='PRIVATE_TITLE')))
        issues='/'+project+'/issues'
        hostile='</bdi><script>alert(1)</script> & {{nonce}}'
        titles=['完了',hostile]+['Test issue '+str(i) for i in range(41)]
        for title in titles:
            item=create(issues,dict(fields=dict(title=title,body='PRIVATE_BODY')))
        override=Path(temp)/'public.json'
        override.write_text(json.dumps({'services':{'web':{'environment':{'DG_PUBLIC_DOGFOODING_PROJECT':project}}}}))
        files.extend(['-f',str(override)])
        compose('up','--wait','--no-deps','--no-build','web')
        headers,html=read(route)
        assert 'no-store' in headers['Cache-Control'] and 'nonce-' in headers['Content-Security-Policy']
        assert 'unsafe-inline' not in headers['Content-Security-Policy'] and not headers.get('Set-Cookie')
        assert not any(value in html for value in ('PRIVATE_',project,other,item['id'],owner,hostile))
        assert [unescape(t) for t in re.findall(r'<li><bdi>(.*?)</bdi>',html)]==titles[::-1]
        assert not read(route,'HEAD')[1]
        for method in ('POST','PUT','PATCH','DELETE'):
            read(route,method,405)
        read(route+'?project='+other,status=404)
        read(route+'/'+other,status=404)
        assert read('/api/projects',status=401)[0]
        create(issues+'/'+item['id']+'/transition',dict(action='start',revision=1,flowRevision=0))
        assert 'Test issue 40</bdi><span>対応中</span>' in read(route)[1]
        print('PASS opt-in, all pages, field isolation, escaping, read-only methods and current state')
        # Screenshots in the signed suite would invalidate its fingerprint during review.
        output = temp if '--scope' in sys.argv else root
        sp.run(['node',root/'ops/dogfooding_ux.cjs'],input=json.dumps(dict(port=port,key=owner,project=project,count=len(titles))).encode(),
               env=env,cwd=output,check=True,timeout=105)
    finally:
        compose('down','-v','--rmi','local')
