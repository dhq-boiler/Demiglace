"""Disposable browser, virtual authenticator, project keys and TLS proxy only."""
from public_directory_test import compose,project_api,proxy,files,root,env
from pathlib import Path
import json,ssl,subprocess as sp,tempfile

def exercise(folder,extra=None):
    compose('up','--build','--wait','web')
    ca=compose('exec','-T','web','cat','/vault/server.pem')
    port=compose('port','silverhamu','8443').rsplit(':',1)[1]
    key,call=project_api(compose,port,ssl.create_default_context(cadata=ca))
    owner,po=key('owner'),key('reviewer')
    projects=[]
    for title in ['Dogfooding','Atlas']:
        path='/'+call(owner,'','POST',dict(name=title))['id']
        projects.append(path)
        revision=call(owner,path+'/members')['revision']
        call(owner,path+'/members/reviewer','PUT',dict(revision=revision,roles=['po','read','write'],sensitive=[]),204)
        call(po,path+'/accept?revision='+str(revision+1),'POST',expect=204)
    first,second=projects
    override=folder/'override.json'
    front=proxy(folder,ca,True)
    files.extend(['-f',str(override)])
    override.write_text(json.dumps(dict(services=dict(front=front))),encoding='utf8')
    compose('up','--no-deps','--wait','front')
    url='https://localhost:'+compose('port','front','443').rsplit(':',1)[1]
    settings=dict(DG_PUBLIC_DOGFOODING_PROJECT=first[1:],DG_PUBLIC_WORKSPACES='atlas='+second[1:],DG_PUBLIC_POSTING_ORIGIN=url)
    if extra: settings.update(extra)
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=settings),front=front))),encoding='utf8')
    compose('up','--no-deps','--no-build','--wait','web')
    for path in projects:
        proof=call(po,path+'/guest/preview','POST',dict(revision=0,items=[],publishers=[]))
        call(po,path+'/guest/publish','POST',dict(revision=0,preview=proof['id']))
    try:
        sp.run(['node','ops/public_posting_ux.cjs'],cwd=root,env=env,check=True,timeout=110,
               input=json.dumps(dict(url=url,port=port,owner=owner,po=po,first=first,second=second,audit=bool(extra))).encode())
    except Exception:
        print(compose('logs','--tail','22','web'))
        raise

def run(extra=None):
    with tempfile.TemporaryDirectory() as temp:
        try:
            exercise(Path(temp),extra)
        finally:
            compose('down','-v','--rmi','local')

if __name__=='__main__': run()
