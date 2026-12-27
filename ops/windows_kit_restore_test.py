"""Restore a pre-revocation encrypted snapshot into a separate Docker project."""
from argparse import Namespace
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from urllib.error import HTTPError
from urllib.request import urlopen

import backup
import dispatch_restore_test as d
from windows_kit_bootstrap_test import synthetic_release
from windows_kit_portable import DIST


def starter(project, status):
    from urllib.request import Request
    req=Request(f"https://127.0.0.1:{d.port}/api/projects{project}/devices/starter",
                headers={"Authorization":"Bearer "+d.owner})
    try:
        with urlopen(req,context=d.tls,timeout=10) as response:
            assert response.status==status and response.read(2)==b"PK"
    except HTTPError as error:
        if error.code!=status:
            raise


def download(code,status):
    import json
    from urllib.request import Request
    project,secret=code.split(".")
    req=Request(f"https://127.0.0.1:{d.port}/api/projects/runner/windows-kit",
                json.dumps(dict(project=project,code=secret)).encode(),{"Content-Type":"application/json"})
    try:
        with urlopen(req,context=d.tls,timeout=60) as response:
            assert response.status==status and response.read(2)==b"PK"
    except HTTPError as error:
        if error.code!=status:
            raise


def exercise(root):
    src,dst=d.source,d.target
    launcher=DIST.parent/"Start-Demiglace.exe"
    release,trust=synthetic_release(root,DIST,launcher)
    os.environ.update(DG_KIT_RELEASE=str(release),DG_KIT_TRUST=str(trust),DG_KIT_SOURCE=str(DIST),
                      DG_KIT_STARTER=str(launcher),DEMIGLACE_PORT="0",
                      COMPOSE_FILE=os.pathsep.join(("compose.yaml","compose.windows-kit.yaml")))
    signers="/kit-signers"
    confirm=signers+"/confirm-recovery"
    old=sha256(trust.read_bytes()).hexdigest().upper()
    before=sha256(b"previous signer").hexdigest().upper()
    revoke=signers+"/revoke"
    d.compose(src,"up","--build","--wait")
    d.connect(src)
    d.owner=d.compose(src,"exec","-T","web","dotnet","Demiglace.dll","user","create-admin","kitowner")
    reader=d.compose(src,"exec","-T","web","dotnet","Demiglace.dll","user","create","kitreader")
    project="/"+d.api("",dict(name="Recovery"))["id"]
    code=project+"/devices/code"
    starter(project,200)
    d.api(revoke,dict(fingerprint=before))
    key=os.urandom(32)
    archive=root/"before.dgb"
    backup.create(Namespace(project=src,archive=archive),key)
    d.connect(src)
    d.api(revoke,dict(fingerprint=old))
    external=[row["fingerprint"] for row in d.api(signers)["revoked"]]
    assert set(external)=={old,before}
    starter(project,403)
    d.compose(src,"stop")
    print("PASS encrypted archive predates actual revocation",flush=True)

    backup.restore(Namespace(project=dst,engine="docker",archive=archive),key)
    override=root/"images.yaml"
    override.write_text(f"services:\n  silverhamu:\n    image: {src}-silverhamu:latest\n  web:\n    image: {src}-web:latest\n")
    opts=("-f","compose.yaml","-f","compose.windows-kit.yaml","-f",str(override))
    def restart():
        d.compose(dst,*opts,"up","--no-build","--pull","never","--wait","web")
        d.connect(dst)
    restart()
    view=d.api(signers)
    assert view["current"]==old and [r["fingerprint"] for r in view["revoked"]]==[before]
    pending=view["recovery"]
    assert not pending.get("reviewedBy")
    pairing=d.api(code,{})
    assert not pairing["kitAvailable"]
    download(pairing["code"],409)
    starter(project,409)
    d.compose(dst,"stop","web")
    restart()
    assert d.api(signers)["recovery"]==pending
    print("PASS restored old signer blocked through restart, ordinary pairing code available",flush=True)

    payload=dict(id=pending["id"],signer=old,revoked=external,checkedExternalRecords=True)
    d.api(confirm,payload,403,reader)
    d.api(confirm,dict(payload,id=str(uuid4())),409)
    d.api(confirm,dict(payload,checkedExternalRecords=False),400)
    d.api(confirm,dict(payload,revoked=["invalid"]),400)
    d.api(confirm,payload,409)
    d.api(revoke,dict(fingerprint=old))
    d.api(confirm,payload,409)
    replacement=root/"replacement"
    replacement.mkdir()
    new_release,new_trust=synthetic_release(replacement,DIST,launcher)
    release.write_bytes(new_release.read_bytes())
    trust.write_bytes(new_trust.read_bytes())
    d.api(confirm,payload,409)
    payload["signer"]=sha256(trust.read_bytes()).hexdigest().upper()
    d.api(confirm,dict(payload,revoked=[old]),409)
    d.api(confirm,dict(payload,revoked=external+[old]),409)
    starter(project,409)
    print("PASS nonadmin, stale ID, missing confirmation, bad inventory and revoked or mismatched signer refused",flush=True)
    receipt=d.api(confirm,payload)
    assert receipt["reviewedBy"] and receipt["reviewedAt"] and receipt["signer"]==payload["signer"]
    assert receipt["inventoryHash"]==sha256("".join(sorted(external)).encode()).hexdigest().upper()
    d.api(confirm,payload,409)
    download(pairing["code"],200)
    download(pairing["code"],403)
    print("PASS ZIP blocked without consuming code, single download after confirmation",flush=True)
    assert d.api(code,{})["kitAvailable"]
    starter(project,200)
    d.compose(dst,"stop","web")
    restart()
    assert d.api(signers)["recovery"]==receipt
    starter(project,200)
    print("PASS reconciled signer enabled, duplicate confirmation denied, receipt persisted",flush=True)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    with TemporaryDirectory() as tmp:
        try:
            exercise(Path(tmp))
        finally:
            try:
                d.compose(d.target,"down","-v")
            finally:
                d.compose(d.source,"down","-v","--rmi","local")

