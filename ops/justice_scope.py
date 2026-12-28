"""Execute one acceptance contract in a fresh local Compose project."""
import argparse
import base64
import hashlib
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess as sp
import sys
import tempfile
import uuid
from access_test import exercise

number=int(sys.argv[1])
if not __debug__ or number not in (*range(4,12),66,67,94,95,97,98,100,101,102,103,104,121,122,123,125,126,127,130,134,135):
    raise ValueError('Expected a supported review and enabled assertions')
project='dgtest'+uuid.UUID(os.environ['DG_TEST_UUID']).hex
with socket.socket() as reserve:
    reserve.bind(('127.0.0.1',0))
    env=dict(os.environ,DEMIGLACE_PORT=str(reserve.getsockname()[1]))


def compose(*args,failure=False,stdin=None):
    proc=sp.run(['docker','compose','-p',project,*args],input=stdin,env=env,stdout=sp.PIPE,text=True)
    if (proc.returncode!=0)!=failure:
        raise RuntimeError('compose '+args[0]+' failed')
    return proc.stdout.strip()


def recovery(port,tls):
    import backup
    from self_restore import check,docker
    from urllib.request import Request,urlopen
    import json
    owner=compose('exec','-T','web','dotnet','Demiglace.dll','user','create-admin','fixture')
    def post(path,data):
        req=Request(f'https://127.0.0.1:{port}/api/projects'+path,json.dumps(data).encode(),
                    {'Content-Type':'application/json','Authorization':'Bearer '+owner})
        with urlopen(req,context=tls,timeout=15) as response:
            return json.load(response)['id']
    root='/'+post('',dict(name='復元試験'))
    ids=[]
    files={}
    for n in range(1,5):
        fields=dict(title='synthetic '+str(n))
        if n in (2,3):fields['parent']=ids[0]
        if n==3:fields['dependencies']=[ids[1]]
        item=post(root+'/issues',dict(fields=fields))
        ids.append(item)
        if n<=3:
            blob=secrets.token_bytes(32)
            name=f'sample-{n}.txt'
            files[name]=hashlib.sha256(blob).hexdigest()
            post(root+'/issues/'+item+'/attachments',dict(name=name,kind='normal',data=base64.b64encode(blob).decode()))
    with tempfile.TemporaryDirectory() as tmp:
        key=secrets.token_bytes(32)
        path=Path(tmp)/'trial.dgb'
        backup.create(argparse.Namespace(project=project,archive=path),key)
        post(root+'/issues',dict(fields=dict(title='after backup')))
        dst=project+'restore'
        config=Path(tmp)/'isolated.yaml'
        config.write_text(f"""services:
  silverhamu:
    network_mode: none
    ports: !reset []
    image: {project}-silverhamu:latest
  web:
    image: {project}-web:latest
""")
        target=['compose','-p',dst,'-f',str(backup.ROOT/'compose.yaml'),'-f',str(config)]
        try:
            backup.restore(argparse.Namespace(archive=path,engine='docker',project=dst),key)
            docker(*target,'up','--no-build','--pull','never','--wait','web')
            check(dst,target,False,(owner,'/api/projects'+root,files))
        finally:
            docker(*target,'down','-v')
        assert not docker('volume','ls','-q','--filter','label=com.docker.compose.project='+dst)
        print('PASS isolated encrypted recovery, 4 issues and 3 attachments, certificate rotation, cleanup')


def run(archive):
    try:
        if number==7:
            sp.run([sys.executable,'-B','-X','utf8','ops/work_sandbox_test.py'],env=env,check=True)
            print('PASS G03 sandbox isolation and cleanup',flush=True)
        compose('up','--build','--wait','--wait-timeout','90')
        port=int(compose('port','silverhamu','8443').rsplit(':',1)[1])
        tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
        if number in (4,98):
            recovery(port,tls)
        else:
            checks=exercise(compose,port,tls,number,archive=archive.save if archive else None)
            if checks:
                compose('down')
                compose('up','--no-build','--wait','--wait-timeout','90')
                for verify in checks:verify()
    finally:
        compose('down','-v','--rmi','local')


if len(sys.argv)==2 and number==95:
    sp.run([sys.executable,'-B','-X','utf8','ops/justice_env_test.py','-q'],env=env,check=True)
if len(sys.argv)==2 and number==97:
    for case in (['justice_test.py','--stop','--local-stop'],
                 ['issue_agents_test.py','--permissions'],['issue_agents_test.py','--replay-stop']):
        sp.run([sys.executable,'-B','-u','-X','utf8','ops/'+case[0],'--scope',*case[1:]],env=env,check=True)
if number in (100,101,104) and len(sys.argv)==2:
    # Sequential suites reuse the single Compose name reserved for cancellation cleanup.
    suites={100:[('justice_scope.py','67'),('justice_test.py','--acceptance','--scope')],
            101:[('issue_agents_test.py','--charter','--scope'),('issue_flow_test.py','--scope'),
                 ('ux_test.py','--duties','--scope'),('ux_test.py','--legislation','--scope')],
            104:[('issue_agents_test.py','--charter','--scope'),('ux_test.py','--legislation','--scope')]}
    for script,*args in suites[number]:
        sp.run([sys.executable,'-B','-u','-X','utf8','ops/'+script,*args],
               env=dict(env,DG_PROJECT_REVIEW=str(number)),check=True)
elif (sys.argv[2:]==['--archive-check'] and number==8) or (len(sys.argv)==2 and number==95):
    from audit_archive_test import AuditArchive
    archive=AuditArchive()
    try:
        run(archive)
        archive.verify(project)
    finally:
        archive.close()
elif len(sys.argv)==2:
    run(None)
else:
    raise ValueError('Unexpected scope arguments')
print('PASS review scope',number)
