"""Switch only the disposable Web service between the archived release and this build."""
import json
import os
from pathlib import Path
import ssl
import subprocess as sp
import tempfile
from uuid import UUID
from access_test import project_api

name='dgtest'+UUID(os.environ['DG_TEST_UUID']).hex
env=dict(os.environ,DEMIGLACE_PORT='0')
previous='demiglace-web:main-7616ae0'
assert __debug__ and sp.check_output(['docker','image','inspect',previous,'--format','{{.Id}}'],text=True).strip()==(
    'sha256:e7a53d1fc440fb8c8eeae8dd2c2b4b3705e86e6dc49aa7be13a51b62ea410846')


def compose(*args,config=None,failure=False,stdin=None):
    files=['-f','compose.yaml']+(['-f',str(config)] if config else [])
    result=sp.run(['docker','compose','-p',name,*files,*args],env=env,text=True,input=stdin,stdout=sp.PIPE)
    assert (result.returncode!=0)==failure,args
    return result.stdout.strip()


def runtime(major):
    versions=compose('exec','-T','web','dotnet','--list-runtimes').splitlines()
    assert all(any(line.startswith(lib+' '+major+'.0.') for line in versions)
               for lib in ['Microsoft.AspNetCore.App','Microsoft.NETCore.App'])
    assert compose('exec','-T','web','id','-u')=='1654'


def peers():
    return [compose('ps','-q',s) for s in ('silverhamu','worker')]


with tempfile.TemporaryDirectory() as folder:
    old=Path(folder)/'old.yaml'
    old.write_text(json.dumps(dict(services={s:dict(image=previous) for s in ('web','worker')})),encoding='utf8')
    try:
        compose('build','silverhamu','web')
        compose('up','--no-build','--pull','never','--wait',config=old)
        runtime('10')
        fixed=peers()
        assert all(fixed)
        port=compose('port','silverhamu','8443').rsplit(':',1)[1]
        tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
        key,call=project_api(compose,port,tls)
        owner=key('owner')
        base='/'+call(owner,'','POST',dict(name='互換性'))['id']
        issue=call(owner,base+'/issues','POST',dict(fields=dict(title='版を確認')))
        url=base+'/issues/'+issue['id']
        for major in ['11','10','11']:
            compose('up','--no-build','--pull','never','--no-deps','--wait','web',config=old if major=='10' else None)
            runtime(major)
            assert peers()==fixed
            assert call(owner,url)['item']['fields']['title']=='版を確認'
            if major=='11':
                assert call(owner)['version']=='1.0.12'
                assert call(owner,url+'/translations')['status']=='none'
                if issue['revision']==1:
                    issue=call(owner,url+'/transition','POST',dict(revision=1,action='start'))
                    assert issue['revision']==2
                    print('PASS R1 Web .NET and ASP.NET Core 11, UID 1654, TLS and API write with archived worker')
            else:
                assert call(owner,url)['item']['state']=='working'
                print('PASS R2 previous .NET 10 Web reads the new write, same database and worker')
        assert call(owner,url)['item']['revision']==2
        print('PASS R3 re-upgrade, valid login credential and retained issue revision')
    finally:
        compose('down','-v','--rmi','local')
