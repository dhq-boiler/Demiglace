"""Exercise encrypted backup and recovery in two disposable Compose projects."""
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess as sp
import sys
import tempfile
import uuid
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        return str(sock.getsockname()[1])


def compose(project, *args):
    return sp.check_output(["docker","compose","-p",project,*args],
        env=dict(os.environ,DEMIGLACE_PORT=ports[project]),text=True).strip()


def check(project, method, path, token, body=None, status=200):
    req=Request("https://127.0.0.1:"+ports[project]+"/api/projects"+path,
        headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"},
        data=json.dumps(body).encode() if body else None,method=method)
    try:
        response=urlopen(req,context=contexts[project],timeout=15)
    except HTTPError as e:
        response=e
    with response:
        assert response.status==status,(method,path,response.status,status)
        raw=response.read()
        return json.loads(raw) if raw and response.headers.get_content_type()=="application/json" else raw


def trust(project):
    pem=compose(project,"exec","-T","web","cat","/vault/server.pem")
    contexts[project]=ssl.create_default_context(cadata=pem)
    return pem


def test(folder, prepare_only=False):
    from device_test import enroll
    def backup(command, project=src, key="recovery.key", archive="snapshot.dgb", error=None):
        cmd=[sys.executable,"ops/backup.py",command,"--key",str(folder/key),"--project",project,
             "--archive",str(folder/archive)]
        if error:
            result=sp.run(cmd,stderr=sp.PIPE,text=True)
            assert result.returncode and error in result.stderr, result.stderr
        else:
            sp.run(cmd,check=True)

    compose(src,"up","--build","--wait","--wait-timeout","90")
    source_cert=trust(src)
    admin,viewer,other=[compose(src,"exec","-T","web","dotnet","Demiglace.dll","user","create-admin" if name=="admin" else "create",name)
                        for name in ["admin","viewer","other"]]
    root="/"+check(src,"POST","",admin,{"name":"復旧試験"})["id"]
    check(src,"PUT",root+"/members/viewer",admin,dict(revision=1,roles=["read"],sensitive=[]),204)
    check(src,"POST",root+"/accept?revision=2",viewer,status=204)
    check(src,"PUT",root+"/members/admin",admin,dict(revision=3,
          roles=["read","write","run","manage","environment"],sensitive=["log"]),204)
    steps="開く\n却下"
    issue=root+"/issues/"+check(src,"POST",root+"/issues",admin,
        {"fields":{"title":"復元","steps":steps}})["id"]
    check(src,"POST",issue+"/comments",admin,{"text":"確認済み"})
    file=root+"/attachments/"+check(src,"POST",issue+"/attachments",admin,
        dict(kind="log",name="secret.log",data="YWJj"))["id"]
    env=dict(buildHash="a"*40,configuration="Release",fixtureHash="b"*64,os="Windows",
             language="ja-JP",dpi=96,devices="none",tools=".NET 10",ai="none",machine="local",
             process="Kudaki.exe",window="fixture",recording=True)
    step=dict(action="observe",selector="name",target="文書",ready="表示",timeoutSeconds=5,
              expected="一致",symptom="差分",evidenceRequired=True)
    recipe=dict(environment=env,restore="初期文書",capabilities="UIA",timeoutSeconds=30,
                steps=[step],minTrials=1,maxReproductions=0)
    recipes=issue+"/recipes"
    check(src,"PUT",recipes+"/draft",admin,dict(generation=0,recipe=recipe))
    version=check(src,"POST",recipes+"/publish",admin,dict(generation=1))
    obs=dict(step=1,actual="差分",start="2026-01-01T00:00:00Z",end="2026-01-01T00:00:01Z",
             matches=1,ready=True,evidence=file.rsplit("/",1)[1])
    def api(token,path,method="GET",body=None,expect=200):
        return check(src,method,path,token or "",body,expect)
    client=check(src,"POST",root+"/clients",admin,dict(name="backup-test",minutes=60,scopes=["read"]))
    assert check(src,"GET",root+"/clients",admin)[0]["id"]==client["client"]["id"]
    device,signed=enroll(api,admin,root)
    pending=check(src,"POST",root+"/devices/code",admin)["code"].split(".")
    queued=check(src,"POST",recipes+"/1/queue",admin,
                 dict(requestId=str(uuid.uuid4()),count=1,digest=version["digest"]))
    assert queued["state"]=="waiting"
    trial=check(src,"POST",recipes+"/1/manual",admin,dict(status="completed",restored=True,
                environment=env,observations=[obs]))
    assert trial["result"]["verdict"]=="reproduced"
    check(src,"PUT",recipes+"/draft",admin,dict(generation=2,recipe=dict(recipe,restore="未確定の手順案")))
    def reference():
        return {path:check(src,"GET",path,admin) for path in
                [issue,recipes,recipes+"/1",recipes+"/1/manual",root+"/members",root+"/audit/4"]}
    expected=reference()
    compose(src,"down")
    compose(src,"up","--no-build","--wait","--wait-timeout","90")
    assert trust(src)==source_cert
    assert reference()==expected
    assert check(src,"GET",file,admin)==b"abc"
    print("PASS source restart, version, draft, trial, grants and evidence",flush=True)
    backup("keygen")
    backup("create")
    backup("verify")
    if prepare_only:
        check(src,"POST",issue+"/comments",admin,{"text":"復元点より後"})
        return dict(admin=admin,viewer=viewer,other=other,root=root,issue=issue,file=file,
                    cert=source_cert,expected=expected,batch=queued["id"],trial=trial["id"],
                    client=client["token"],device=device,pending=pending)
    backup("keygen",key="other.key")
    backup("restore",dst,key="other.key",error="Authentication failed")
    damaged=bytearray((folder/"snapshot.dgb").read_bytes())
    damaged[len(damaged)//2]^=1
    (folder/"bad.dgb").write_bytes(damaged)
    backup("restore",dst,archive="bad.dgb",error="Authentication failed")
    backup("restore",src,error="Destination already exists")
    check(src,"POST",issue+"/comments",admin,{"text":"復元点より後"})
    backup("restore",dst)
    compose(dst,"up","--build","--wait","--wait-timeout","90")
    assert trust(dst)!=source_cert
    assert check(dst,"GET",file,admin)==b"abc"
    check(dst,"GET",file,viewer,status=403)
    check(dst,"GET",file,other,status=404)
    assert check(dst,"GET",root+"/audit/4",admin)["action"]=="change"
    assert check(dst,"GET",recipes+"/1/manual",admin)["trial"]==trial
    assert not check(dst,"GET",root+"/clients",admin)
    print("PASS restored integration keys revoked",flush=True)
    assert check(dst,"GET",root+"/devices",admin)[0]["revoked"]
    check(dst,"POST","/runner/probe","",signed(),403)
    check(dst,"POST","/runner/enroll","",dict(project=pending[0],code=pending[1],name="old",publicKey="bad"),403)
    print("PASS restored device and pairing code revoked",flush=True)
    recovered=check(dst,"GET",recipes+"/1/queue",admin)["batch"]
    assert recovered["id"]==queued["id"] and recovered["state"]=="restored"
    print("PASS restored queue cannot replay old requests",flush=True)
    visible=check(dst,"GET",recipes+"/1/manual",viewer)["trial"]
    assert visible["input"]["observations"][0]["evidence"] is None
    check(dst,"GET",recipes+"/1/manual",other,status=404)
    print("PASS restored recipes, manual assessments and restricted evidence IDs",flush=True)
    for user, count in [(admin,2),(viewer,1)]:
        data=check(dst,"GET",issue+"/export/json",user)
        assert data["publishedRecipes"]==[version]
        assert data["item"]["fields"]["steps"]==steps and len(data["entries"])==count
        report=check(dst,"GET",issue+"/export/md",user).decode()
        assert "確認済み" in report and "復元点より後" not in report
        assert ("secret.log" in report)==(user==admin)
    for ext in ["md","json"]:
        check(dst,"GET",issue+"/export/"+ext,other,status=404)
        check(dst,"GET",issue+"/export/"+ext+"?revision=99",admin,status=409)
    print("PASS encrypted snapshot, fresh TLS, tamper and overwrite rejection, permissions and exports")


if __name__=="__main__":
    src,dst=["dgrecovery"+uuid.uuid4().hex for _ in range(2)]
    ports={src:port()}
    contexts={}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            ports[dst]=port()
            while ports[dst]==ports[src]:
                ports[dst]=port()
            test(Path(tmp))
    finally:
        for name in ports:
            compose(name,"down","-v","--rmi","local")
