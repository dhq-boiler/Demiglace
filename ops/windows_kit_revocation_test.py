"""Verify per-signer revocation in an isolated Web project with a disposable distribution."""
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError

from windows_kit_bootstrap_test import synthetic_release


def exercise_revocation(compose, client, api, web, project, reader, owner):
    signers="/kit-signers"
    revoke=signers+"/revoke"
    devices=project+"/devices"
    server=client.server+"/api/projects"
    trust=Path(os.environ["DG_KIT_TRUST"])
    release=Path(os.environ["DG_KIT_RELEASE"])
    old_key,old_record=trust.read_bytes(),release.read_bytes()
    original=sha256(old_key).hexdigest().upper()
    assert api(signers)==dict(current=original,revoked=[])
    api(signers,expect=403,user=reader)
    api(revoke,"POST",dict(fingerprint=original),403,user=reader)
    for bad in ("X"*64,original[:-1],original+"0",None):
        api(revoke,"POST",dict(fingerprint=bad),400)
    assert not api(signers)["revoked"]
    print("PASS system-only signer inventory and revocation, malformed fingerprints denied",flush=True)

    def issue(available):
        result=api(devices+"/code","POST")
        assert result["kitAvailable"] is available
        return result["code"]

    def download(code,status):
        pid,secret=code.split(".")
        with web.post(server+"/runner/windows-kit",json=dict(project=pid,code=secret),
                      stream=True,timeout=45,allow_redirects=False) as result:
            assert result.status_code==status,result.status_code
            if status==200:
                assert next(result.iter_content(2))==b"PK"

    pending=issue(True)
    download(pending,200)
    event=api(revoke,"POST",dict(fingerprint=original.lower()))
    assert event["fingerprint"]==original and event["actor"] and event["revokedAt"]
    assert api(revoke,"POST",dict(fingerprint=original))==event
    try:
        client.enroll("Revoked pending",pending)
    except HTTPError as error:
        assert error.code==403
    else:
        raise AssertionError("Enrolled after signer revocation")
    print("PASS downloaded but unpaired code blocked after revocation; first decision retained",flush=True)

    web.close()
    compose("up","-d","--no-deps","--force-recreate","--wait","web")
    assert api(signers)==dict(current=original,revoked=[event])
    api(devices+"/starter",expect=403)
    fresh=issue(False)
    download(fresh,403)
    print("PASS revoked signer stays blocked across Web recreation for starter and ZIP",flush=True)

    try:
        with TemporaryDirectory() as folder:
            record,key=synthetic_release(Path(folder),Path(os.environ["DG_KIT_SOURCE"]),
                                         Path(os.environ["DG_KIT_STARTER"]))
            trust.write_bytes(key.read_bytes())
            release.write_bytes(record.read_bytes())
            current=sha256(key.read_bytes()).hexdigest().upper()
            assert current!=original and api(signers)==dict(current=current,revoked=[event])
            with web.get(server+devices+"/starter",headers={"Authorization":"Bearer "+owner},
                         timeout=10) as starter:
                assert starter.status_code==200 and starter.content.startswith(b"PK")
            download(fresh,200)
            client.enroll("Replacement",fresh)
    finally:
        trust.write_bytes(old_key)
        release.write_bytes(old_record)
    assert api(signers)==dict(current=original,revoked=[event])
    api(devices+"/starter",expect=403)
    download(issue(False),403)
    print("PASS new signer can enroll, old signed set restored but still denied",flush=True)
    report=compose("exec","-T","web","dotnet","Demiglace.dll","verify-snapshot")
    assert "Verified " in report
    print("PASS stored signer revocation passed snapshot verification",flush=True)

