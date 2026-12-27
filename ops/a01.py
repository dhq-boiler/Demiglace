"""A01. Keep the synthetic credentials and expected results on the source machine."""
import argparse
import hashlib
import json
from pathlib import Path
import ssl
import uuid
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import recovery_test as test


def prepare(folder):
    folder.mkdir(mode=0o700)
    test.src="dga01"+uuid.uuid4().hex
    test.ports={test.src:test.port()}
    test.contexts={}
    try:
        data=test.test(folder,prepare_only=True)
        with (folder/"expected.json").open("x",encoding="utf-8") as f:
            json.dump(data,f)
        print("Source",test.src,"batch",data["batch"],"trial",data["trial"])
        print("Snapshot SHA256",hashlib.sha256((folder/"snapshot.dgb").read_bytes()).hexdigest())
    finally:
        test.compose(test.src,"down","-v","--rmi","local")


def probe(folder,port,pem):
    data=json.loads((folder/"expected.json").read_text(encoding="utf-8"))
    cert=pem.read_text(encoding="ascii").strip()
    assert ssl.PEM_cert_to_DER_cert(cert)!=ssl.PEM_cert_to_DER_cert(data["cert"])
    tls=ssl.create_default_context(cadata=cert)
    test.contexts={"target":tls}
    test.ports={"target":str(port)}
    admin,viewer,other=data["admin"],data["viewer"],data["other"]
    root,issue,file=data["root"],data["issue"],data["file"]
    recipes=issue+"/recipes"

    def get(path,user=admin,status=200):
        return test.check("target","GET",path,user,status=status)

    base=f"https://127.0.0.1:{port}/api"
    with urlopen(base+"/status",context=tls,timeout=10) as reply:
        assert json.load(reply)["worker"]
    for path,expected in data["expected"].items():
        assert get(path)==expected,path
    assert get(file)==b"abc"
    print("PASS fresh TLS, worker, issue, comment, published recipe, draft, manual history, grants and attachment",
          hashlib.sha256(get(file)).hexdigest())
    for path in [issue,recipes,recipes+"/1",recipes+"/1/manual",file,issue+"/export/md",issue+"/export/json"]:
        get(path,other,404)
    get(file,viewer,403)
    get(file,"",401)
    assert get(recipes+"/1/manual",viewer)["trial"]["input"]["observations"][0]["evidence"] is None
    for user,count in [(admin,2),(viewer,1)]:
        exported=get(issue+"/export/json",user)
        assert exported["publishedRecipes"]==[data["expected"][recipes+"/1"]]
        assert len(exported["entries"])==count
        report=get(issue+"/export/md",user).decode()
        assert "確認済み" in report and "復元点より後" not in report
        assert ("secret.log" in report)==(user==admin)
    print("PASS direct URL denials 401/403/404, restricted evidence and JSON/Markdown")
    assert not get(root+"/clients")
    try:
        with urlopen(Request(base+"/integration/issues",headers={"Authorization":"Bearer "+data["client"]}),
                     context=tls,timeout=10):
            raise AssertionError("Old client accepted")
    except HTTPError as e:
        assert e.code==401
    assert any(d["id"]==data["device"] and d["revoked"] for d in get(root+"/devices"))
    project,code=data["pending"]
    test.check("target","POST","/runner/enroll","",dict(project=project,code=code,name="old",publicKey="bad"),403)
    batch=get(recipes+"/1/queue")["batch"]
    assert batch["id"]==data["batch"] and batch["state"]=="restored"
    print("PASS revoked clients, devices, pairing code and frozen queue",batch["id"],"trial",data["trial"])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["prepare","probe"])
    parser.add_argument("folder",type=Path)
    parser.add_argument("--port",type=int)
    parser.add_argument("--pem",type=Path)
    args=parser.parse_args()
    if not __debug__:
        parser.error("Assertions required")
    if args.mode=="prepare":
        prepare(args.folder)
    elif args.port and args.pem:
        probe(args.folder,args.port,args.pem)
    else:
        parser.error("probe requires --port and --pem")
