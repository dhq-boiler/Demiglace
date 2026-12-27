"""Smoke-test a trusted local evaluation ZIP, using only its extracted runtime."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
import zipfile
import requests
from local_release import digest, FILES


def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def test(archive, folder):
    check(digest(archive)==Path(str(archive)+".sha256").read_text().split()[0],"ZIP digest")
    with zipfile.ZipFile(archive) as z:
        expected = set(FILES)|{"images.json","images.tar","compose.yaml","README.md","SHA256SUMS"}
        check(len(z.namelist())==len(expected) and set(z.namelist())==expected,"ZIP contents")
        z.extractall(folder)
    for path in expected-{"SHA256SUMS"}:
        check(digest(folder/path)+"  "+path in (folder/"SHA256SUMS").read_text().splitlines(),path)

    def run(*args):
        return subprocess.check_output(args,cwd=folder,env=dict(os.environ,DEMIGLACE_PORT="0")).decode().strip()

    check("Demiglace.dll user create-admin alice" in (folder/"README.md").read_text(encoding="utf8"),
          "administrator bootstrap command")
    run("docker","load","-i","images.tar")
    for tag, image in json.loads((folder/"images.json").read_text()).items():
        check(run("docker","image","inspect",tag,"--format","{{.Id}}")==image,tag)
    print("PASS package and image IDs",flush=True)
    sys.path.insert(0,str(folder/"runner"))
    from device import Runner
    from visual_studio import stage, ORIGINAL, FIXED, RECURRENCE
    for build in (ORIGINAL,FIXED,RECURRENCE):
        stage(folder,build)

    def compose(project,*args):
        return run("docker","compose","-p",project,*args)

    def start(project):
        compose(project,"up","-d","--wait","--wait-timeout","90","--no-build","--pull","never")
        port = compose(project,"port","silverhamu","8443")
        check(port.startswith("127.0.0.1:"),port)
        cert = folder/(project+".pem")
        cert.write_text(compose(project,"exec","-T","web","cat","/vault/server.pem")+"\n",encoding="ascii")
        return "https://"+port, str(cert)

    def backup(mode,*args):
        return run(sys.executable,"ops/backup.py",mode,"--key","test.bkey",*args)

    src,dst = ["dgrelease"+uuid.uuid4().hex for _ in range(2)]
    session = requests.Session()
    session.trust_env = False

    def api(path, body=None):
        r = session.request("GET" if body is None else "POST",server+"/api/projects"+path,
                            json=body,verify=cert,timeout=15)
        r.raise_for_status()
        return r.json() if r.headers["Content-Type"].startswith("application/json") else r.content

    try:
        server, cert = start(src)
        token = compose(src,"exec","-T","web","dotnet","Demiglace.dll","user","create-admin","alice")
        session.headers.update(Authorization="Bearer "+token)
        root = "/"+api("",dict(name="評価版試験"))["id"]
        check(api("")["systemAdmin"] and len(api("/catalog"))==1,"administrator bootstrap")
        compose(src,"exec","-T","web","dotnet","Demiglace.dll","user","demote","alice")
        check(not api("")["systemAdmin"] and len(api("")["projects"])==1,"demotion preserves membership")
        compose(src,"exec","-T","web","dotnet","Demiglace.dll","user","promote","alice")
        check(api("")["systemAdmin"],"promotion with same key")
        issue = root+"/issues/"+api(root+"/issues",dict(fields=dict(title="復元確認")))["id"]
        file = root+"/attachments/"+api(issue+"/attachments",dict(kind="normal",name="a.txt",data="YWJj"))["id"]
        device = Runner(server,cert).enroll("test",api(root+"/devices/code",{})["code"])["device"]
        check(api(file)==b"abc" and not api(root+"/devices")[0]["revoked"],"source")
        print("PASS fixture, issue, attachment and device",flush=True)
        backup("keygen")
        backup("create","--archive","test.dgb","--project",src)
        backup("verify","--archive","test.dgb")
        backup("restore","--archive","test.dgb","--project",dst)
        old = cert
        server,cert = start(dst)
        check(digest(Path(old))!=digest(Path(cert)),"certificate rotation")
        check(api("")["systemAdmin"] and api("/catalog")[0]["id"]==root[1:],"restored administrator")
        print("PASS system role, unchanged key, membership and catalog after restore",flush=True)
        check(api(issue)["item"]["id"]==issue.split("/")[-1] and api(file)==b"abc","restored data")
        terminal, = api(root+"/devices")
        check(terminal["id"]==device and terminal["revoked"],"restored device")
        print("PASS backup, restore, certificate rotation and revocation")
    finally:
        session.close()
        try:
            compose(dst,"down","-v")
        finally:
            compose(src,"down","-v")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as folder:
        test(Path(sys.argv[1]),Path(folder))
