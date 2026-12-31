"""Smoke-test a trusted local evaluation ZIP, using only its extracted runtime."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
import zipfile
import requests
from local_release import check_images, digest, FILES, local_env, require_local


def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def check_saved_set(path, tag, images):
    check_images(path, tag, images)
    incorrect = dict(images)
    app, database = (f"demiglace-local/{role}:{tag}" for role in ("app", "database"))
    incorrect[app], incorrect[database] = incorrect[database], incorrect[app]
    for invalid in (incorrect, {k:v for k,v in images.items() if k!=app}):
        try:
            check_images(path, tag, invalid)
        except ValueError:
            continue
        raise RuntimeError("Accepted mismatched release images")


def test(archive, folder):
    require_local()
    check(digest(archive)+"  "+archive.name==Path(str(archive)+".sha256").read_text().strip(),"ZIP digest")
    with zipfile.ZipFile(archive) as z:
        expected = set(FILES)|{"images.json","images.tar","compose.yaml","README.md","SHA256SUMS"}
        check(len(z.namelist())==len(expected) and set(z.namelist())==expected,"ZIP contents")
        z.extractall(folder)
    checks = sorted(digest(folder/path)+"  "+path for path in expected-{"SHA256SUMS"})
    check(sorted((folder/"SHA256SUMS").read_text().splitlines()) == checks, "file digests")
    images = json.loads((folder/"images.json").read_text())
    tag = archive.stem.removeprefix("demiglace-local-")
    check_saved_set(folder/"images.tar", tag, images)

    def run(*args):
        return subprocess.check_output(args,cwd=folder,env=local_env()).decode().strip()

    def refuse(reason, *args, **overrides):
        result = subprocess.run(args,cwd=folder,env=local_env() | overrides,capture_output=True)
        check(result.returncode != 0 and reason.encode() in result.stderr, reason)

    readme = (folder/"README.md").read_text(encoding="utf8")
    check("Demiglace.dll user create-admin alice" in readme and "verify-local-release.ps1 -LoadImages" in readme,
          "installation commands")
    verifier = ("pwsh","-NoProfile","-File","ops/verify-local-release.ps1")
    license_path = folder/"LICENSE"
    license_bytes = license_path.read_bytes()
    check(license_bytes.startswith(b"MIT License"),"MIT license")
    license_path.write_bytes(b"damaged")
    refuse("Checksum mismatch", *verifier)
    license_path.write_bytes(license_bytes)
    override = folder/"compose.override.yaml"
    override.write_text("services: {}")
    refuse("Unexpected files", *verifier)
    override.unlink()
    sums = folder/"SHA256SUMS"
    original = sums.read_bytes()
    sums.write_bytes(original.splitlines(keepends=True)[0]+original)
    refuse("duplicate", *verifier)
    sums.write_bytes(original)
    refuse("Compose overrides", *verifier, "-LoadImages", COMPOSE_FILE="other.yaml")
    refuse("local Docker engine", *verifier, "-LoadImages", DOCKER_HOST="tcp://127.0.0.1:1",
           DOCKER_CONTEXT="")
    check("PASS images "+tag in run(*verifier,"-LoadImages"), "packaged install verification")
    index = folder/"images.json"
    saved = index.read_bytes()
    old = digest(index).encode()
    try:
        app = f"demiglace-local/app:{tag}"
        index.write_text(json.dumps(images | {app:images[f"demiglace-local/database:{tag}"]}), encoding="utf8")
        sums.write_bytes(original.replace(old, digest(index).encode()))
        refuse("different image", *verifier, "-LoadImages")
    finally:
        index.write_bytes(saved)
        sums.write_bytes(original)
    print("PASS G4 Compose overrides, remote engine and existing tag mismatch rejected before loading",flush=True)
    help_text = run(sys.executable, "-B", "runner/device.py", "--help")
    check("pair" in help_text and "save-demo" in help_text and "windows-kit" not in help_text, "available runner actions")
    print("PASS G4 package inventory, file damage, extra Compose override, saved and loaded image IDs",flush=True)
    sys.path.insert(0,str(folder/"runner"))
    from device import Runner
    from visual_studio import stage, ORIGINAL, FIXED, RECURRENCE
    for build in (ORIGINAL,FIXED,RECURRENCE):
        stage(folder,build)

    def compose(project,*args):
        return run("docker","compose","-f","compose.yaml","-p",project,*args)

    def address(project):
        port = compose(project,"port","silverhamu","8443")
        check(port.startswith("127.0.0.1:"),port)
        return "https://"+port

    def start(project):
        compose(project,"up","-d","--wait","--wait-timeout","90","--no-build","--pull","never")
        cert = folder/(project+".pem")
        cert.write_text(compose(project,"exec","-T","web","cat","/vault/server.pem")+"\n",encoding="ascii")
        return address(project), str(cert)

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

    def verify_integration(status):
        response = session.get(server+"/api/integration/issues", verify=cert, timeout=15,
                               headers={"Authorization":"Bearer "+client["token"]})
        check(response.status_code==status, "integration credential after restore")

    try:
        server, cert = start(src)
        check(session.get(server+"/api/status",verify=cert,timeout=10).json()["worker"],"worker heartbeat")
        token = compose(src,"exec","-T","web","dotnet","Demiglace.dll","user","create-admin","alice")
        session.headers.update(Authorization="Bearer "+token)
        root = "/"+api("",dict(name="評価版試験"))["id"]
        web_version = api("")["version"]
        check(api("")["systemAdmin"] and len(api("/catalog"))==1,"administrator bootstrap")
        compose(src,"exec","-T","web","dotnet","Demiglace.dll","user","demote","alice")
        check(not api("")["systemAdmin"] and len(api("")["projects"])==1,"demotion preserves membership")
        compose(src,"exec","-T","web","dotnet","Demiglace.dll","user","promote","alice")
        check(api("")["systemAdmin"],"promotion with same key")
        issue = root+"/issues/"+api(root+"/issues",dict(fields=dict(title="復元確認")))["id"]
        file = root+"/attachments/"+api(issue+"/attachments",dict(kind="normal",name="a.txt",data="YWJj"))["id"]
        device = Runner(server,cert).enroll("test",api(root+"/devices/code",{})["code"])["device"]
        client = api(root+"/clients",dict(name="eval",minutes=30,scopes=["read"]))
        verify_integration(200)
        check(api(file)==b"abc" and not api(root+"/devices")[0]["revoked"],"source")
        print("PASS G4 Web",web_version,"fixtures, issue, attachment, integration and device",flush=True)
        backup("keygen")
        backup("create","--archive","test.dgb","--project",src)
        # Docker can reassign an ephemeral host port when backup restarts SilverHamu.
        previous = server
        server = address(src)
        check(api(file)==b"abc","resumed source with original certificate")
        print("PASS G5 source resumed with same certificate, port changed:",server!=previous,flush=True)
        backup("verify","--archive","test.dgb")
        snapshot = bytearray((folder/"test.dgb").read_bytes())
        snapshot[-1] ^= 1
        (folder/"damaged.dgb").write_bytes(snapshot)
        restore = (sys.executable,"ops/backup.py","restore","--key","test.bkey","--project",dst,"--archive")
        refuse("Authentication failed",*restore,"damaged.dgb")
        check(not run("docker","volume","ls","-q","--filter","name="+dst+"_"),"no volumes after failed authentication")
        backup("restore","--archive","test.dgb","--project",dst)
        refuse("Destination already exists",*restore,"test.dgb")
        check(api(file)==b"abc","source remains available")
        print("PASS G5 damaged snapshot and existing destination rejected, source available",flush=True)
        old = cert
        server,cert = start(dst)
        check(digest(Path(old))!=digest(Path(cert)),"certificate rotation")
        check(api("")["version"]==web_version and api("")["systemAdmin"] and api("/catalog")[0]["id"]==root[1:],
              "restored administrator")
        print("PASS G5 system role, unchanged personal key, membership and catalog after restore",flush=True)
        check(api(issue)["item"]["id"]==issue.split("/")[-1] and api(file)==b"abc","restored data")
        terminal, = api(root+"/devices")
        check(terminal["id"]==device and terminal["revoked"],"restored device")
        check(not api(root+"/clients"),"restored integration")
        verify_integration(401)
        print("PASS G5 backup, restore, certificate rotation, device and integration revocation")
    finally:
        session.close()
        try:
            compose(dst,"down","-v")
        finally:
            compose(src,"down","-v")
    for project in (src,dst):
        check(not run("docker","ps","-aq","--filter","label=com.docker.compose.project="+project),"container cleanup")
        check(not run("docker","volume","ls","-q","--filter","name="+project+"_"),"volume cleanup")
    print("PASS G5 both temporary projects removed")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as folder:
        test(Path(sys.argv[1]),Path(folder))
