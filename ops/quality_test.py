"""Five independent HTTPS sessions on a disposable 10,000 issue project."""
import json
import os
from pathlib import Path
import subprocess as sp
import tempfile
import time
import uuid

import requests


def compose(*args):
    return sp.check_output(["docker","compose","-p",project,*args],env=env,text=True).strip()


def seed(folder):
    cert=Path(folder)/"server.pem"
    cert.write_text(compose("exec","-T","web","cat","/vault/server.pem")+"\n",encoding="ascii")
    sessions=[]
    for i in range(5):
        token=compose("exec","-T","web","dotnet","Demiglace.dll","user","create-admin" if i==0 else "create","tester"+str(i))
        session=requests.Session()
        session.trust_env=False
        session.verify=str(cert)
        session.headers.update(Authorization="Bearer "+token)
        sessions.append(session)
    def call(i,path,body,method="POST"):
        response=sessions[i].request(method,url+"/api/projects"+path,json=body,timeout=30)
        response.raise_for_status()
        if response.content:
            return response.json()
    root="/"+call(0,"",dict(name="A12 N06"))["id"]
    for i in range(1,5):
        call(0,root+"/members/tester"+str(i),dict(revision=2*i-1,roles=["read","run"],sensitive=[]),"PUT")
        call(i,root+"/accept?revision="+str(2*i),{})
    start=time.monotonic()
    def issue(n):
        return call(0,root+"/issues",dict(fields=dict(title=f"保存操作の確認 {n:05d} 包括試験",
                    priority=["low","normal","high","urgent"][n%4],body="合成データによる動作確認。")))["id"]
    target=issue(1)
    for n in range(2,10001):
        issue(n)
        if n in (10,100) or n%500==0:
            print("seed",n,round(time.monotonic()-start,2))
    base=root+"/issues/"+target+"/recipes"
    recipe=call(0,base+"/fixture",None,"GET")
    call(0,base+"/draft",dict(generation=0,recipe=recipe),"PUT")
    call(0,base+"/publish",dict(generation=1))
    return dict(target=target,url=url,cert=str(cert),
                keys=[s.headers["Authorization"][7:] for s in sessions])


if __name__=="__main__":
    project="dgquality"+uuid.uuid4().hex
    print(project)
    env=dict(os.environ,DEMIGLACE_PORT="0")
    env.setdefault("NODE_PATH",str(Path("artifacts/ui/node_modules").resolve()))
    try:
        compose("up","--build","--wait")
        url="https://127.0.0.1:"+compose("port","silverhamu","8443").rsplit(":",1)[1]
        with tempfile.TemporaryDirectory() as folder:
            config=seed(folder)
            sp.run(["node","ops/quality_test.cjs"],input=json.dumps(config).encode(),env=env,check=True,timeout=300)
    finally:
        compose("down","-v","--rmi","local")
