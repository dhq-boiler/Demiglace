"""G1–G5. Disposable HTTPS proxy, two directory projects, one private project and synthetic accounts."""
import json
import os
from pathlib import Path
import ssl
import subprocess as sp
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import uuid
from access_test import project_api

root=Path(__file__).resolve().parents[1]
env=dict(os.environ,DEMIGLACE_PORT='0',NODE_PATH=str(root/'artifacts/ui/node_modules'))
name='dgtest'+uuid.UUID(os.environ['DG_TEST_UUID']).hex if 'DG_TEST_UUID' in os.environ else 'dgdir'+uuid.uuid4().hex
files=['-f','compose.yaml']

def compose(*args,failure=False):
    result=sp.run(['docker','compose','-p',name,*files,*args],cwd=root,env=env,text=True,stdout=sp.PIPE)
    assert (result.returncode!=0)==failure,args
    return result.stdout.strip()

def proxy(folder,ca,posting=False):
    (folder/'upstream.pem').write_text(ca,encoding='ascii')
    (folder/'openssl.cnf').write_text('[req]\ndistinguished_name=dn\n[dn]\n',encoding='ascii')
    sp.run(['openssl','req','-config','openssl.cnf','-x509','-addext','basicConstraints=critical,CA:TRUE','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost',
            '-addext','subjectAltName=IP:127.0.0.1,DNS:localhost','-keyout','tls.key','-out','tls.crt'],
           cwd=folder,stderr=sp.PIPE,check=True)
    snippet=(root/'ops/public-directory.nginx.conf').read_text('utf8')
    conf=r"""
map "$ssl_client_verify:$request_uri" $dg_guest_block {
    default 1;
    ~^SUCCESS: 0;
    ~^NONE:/$ 0;
    ~^NONE:/public/(dogfooding|atlas)$ 0;
}
limit_req_zone $binary_remote_addr zone=dg_guest:1m rate=2r/s;
server {
    listen 443 ssl;
    ssl_certificate /test/tls.crt;
    ssl_certificate_key /test/tls.key;
    ssl_client_certificate /test/tls.crt;
    ssl_verify_client optional;
    if ($dg_guest_block) { return 400; }
    proxy_ssl_verify on;
    proxy_ssl_trusted_certificate /test/upstream.pem;
    proxy_ssl_name localhost;
    proxy_set_header Host localhost;
    location / {
        if ($ssl_client_verify != SUCCESS) { return 403; }
        proxy_pass https://silverhamu:8443;
    }
    location ~ ^/public/(dogfooding|atlas)$ {
        if ($request_method !~ ^(GET|HEAD)$) { return 405; }
        proxy_pass_request_headers off;
        proxy_pass https://silverhamu:8443;
    }
""" +snippet.replace('127.0.0.1:6511','silverhamu:8443').replace('/opt/demiglace/upstream.pem','/test/upstream.pem')+'}\n'
    if posting:
        route=(root/'ops/public-posting.nginx.conf').read_text('utf8').replace('dogfooding','(dogfooding|atlas)')
        route=route.replace('127.0.0.1:6511','silverhamu:8443').replace('/opt/demiglace/upstream.pem','/test/upstream.pem')
        conf=conf.replace('    default 1;', '    default 1;\n    '+route.splitlines()[0][2:]).replace('server {',route.splitlines()[1][2:]+'\nserver {')
        conf=conf.rsplit('}',1)[0]+route+'}\n'
    (folder/'default.conf').write_text(conf,encoding='utf8')
    return dict(image='nginx:stable-alpine',ports=['127.0.0.1::443'],
                volumes=[dict(type='bind',source=folder.as_posix(),target='/test',read_only=True),
                         dict(type='bind',source=(folder/'default.conf').as_posix(),target='/etc/nginx/conf.d/default.conf',read_only=True)])

def exercise(folder):
    compose('up','--build','--wait','web')
    ca=compose('exec','-T','web','cat','/vault/server.pem')
    port=compose('port','silverhamu','8443').rsplit(':',1)[1]
    key,call=project_api(compose,port,ssl.create_default_context(cadata=ca))
    owner,po=key('owner'),key('reviewer')
    projects=[]
    for title in ['Dogfooding','Atlas & team','PRIVATE_SITE']:
        path='/'+call(owner,'','POST',dict(name=title))['id']
        projects.append(path)
        revision=call(owner,path+'/members')['revision']
        call(owner,path+'/members/reviewer','PUT',dict(revision=revision,roles=['po','read','write'],sensitive=[]),204)
        call(po,path+'/accept?revision='+str(revision+1),'POST',expect=204)
        call(owner,path+'/issues','POST',dict(fields=dict(title='Visible issue',body='PRIVATE_BODY')))
        call(owner,path+'/issues','POST',dict(fields=dict(title='PRIVATE_ISSUE')))
    first,second,other=projects
    override=folder/'override.json'
    def configure(slug):
        settings=dict(DG_PUBLIC_DOGFOODING_PROJECT=first[1:],DG_PUBLIC_WORKSPACES=slug+'='+second[1:])
        override.write_text(json.dumps(dict(services=dict(web=dict(environment=settings),front=front))),encoding='utf8')
    front=proxy(folder,ca)
    configure('atlas')
    files.extend(['-f',str(override)])
    compose('up','--no-deps','--no-build','--wait','web','front')
    gateway=compose('port','front','443').rsplit(':',1)[1]
    url='https://127.0.0.1:'+gateway
    visitor=ssl.create_default_context(cafile=str(folder/'tls.crt'))
    member=ssl.create_default_context(cafile=str(folder/'tls.crt'))
    member.load_cert_chain(folder/'tls.crt',folder/'tls.key')
    def request(path='/',method='GET',status=200,context=visitor,accept='text/html'):
        try:
            response=urlopen(Request(url+path,method=method,headers={'Accept':accept}),context=context,timeout=12)
        except HTTPError as e:
            response=e
        with response:
            assert response.status==status,(path,response.status,status)
            return response.headers,response.read().decode()
    def directory():
        headers,raw=request(accept='application/json')
        assert 'no-store' in headers['Cache-Control'] and 'Accept' in headers['Vary']
        assert 'PRIVATE_' not in raw and all(p[1:] not in raw for p in projects)
        return json.loads(raw)
    def browser(empty):
        sp.run(['node','ops/public_directory_ux.cjs'],cwd=root,env=env,check=True,timeout=90,
               input=json.dumps(dict(url=url,port=port,empty=empty)).encode())
    def publish(path):
        state=call(po,path+'/guest')
        choices=[dict(id=x['id'],revision=x['revision'],listed=x['number']==1,
                      body=False,comments=[],history=False,ai=False) for x in state['items']]
        proof=call(po,path+'/guest/preview','POST',dict(revision=state['revision'],items=choices,publishers=[]))
        assert all(row['path']!=state['path'] for row in directory())
        call(po,path+'/guest/publish','POST',dict(revision=state['revision'],preview=proof['id']))

    headers,home=request()
    assert 'data-directory' in home and 'id="login"' not in home and 'PRIVATE_' not in home
    assert 'no-store' in headers['Cache-Control'] and 'nonce-' in headers['Content-Security-Policy']
    assert not request(method='HEAD')[1] and directory()==[]
    for method in ['POST','PUT','DELETE','PATCH']:
        request(method=method,status=405)
    for path in ['/members.html','/api/projects','/api/status','/public-projects','/?x=1','//','/projects','/public/dogfooding/','/public/other']:
        request(path,status=400)
    assert 'id="login"' in request(context=member)[1]
    request('/api/projects',context=member,status=401)
    request('/public/dogfooding',status=404)
    call(po,other+'/guest',expect=404)
    print('PASS G1/G4 exact anonymous root, certificate login, method and API boundaries')
    browser(True)
    publish(first)
    dog=dict(path='/public/dogfooding',name='Dogfooding',issues=1)
    assert directory()==[dog]
    publish(second)
    assert directory()==[dict(path='/public/atlas',name='Atlas & team',issues=1),dog]
    for row in directory():
        page=request(row['path'])[1]
        assert 'PRIVATE_' not in page and 'Visible issue' in page
    print('PASS G2 zero, one and two projects, previews excluded, only approved names, paths and counts')
    browser(False)
    call(po,first+'/guest/stop','POST',dict(revision=1))
    assert [p['path'] for p in directory()]==['/public/atlas']
    request('/public/dogfooding',status=404)
    configure('renamed')
    compose('up','--wait','--no-deps','--no-build','web')
    assert directory()==[]
    request('/public/atlas',status=404)
    print('PASS G3 Private withdrawal and changed path require a fresh approval')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as temp:
        try:
            exercise(Path(temp))
        finally:
            compose('down','-v','--rmi','local')
