import base64
from datetime import datetime, timedelta, timezone
import time


def exercise_protection(call, compose, owner, guest, a):
    root = a + "/protection"
    dest = "https://example.invalid/diagnostics"
    call(guest, root, expect=403)
    initial = call(owner, root)
    assert initial["policy"]["revision"] == 0
    rules = dict(quotaBytes=initial["used"]+256, retentionSeconds=60, destination=dest,
                 categories=["log","video","image","audio"], revision=0)
    call(owner,root,"PUT",dict(rules,destination="http://example.invalid"),400)
    assert call(owner,root,"PUT",rules)["revision"] == 1
    call(owner,root,"PUT",rules,409)

    def upload(data, category="log", status=200):
        item = call(owner,a+"/attachments","POST",dict(kind="normal",category=category,
                    data=base64.b64encode(data).decode()),status)
        return item["id"] if item else None

    def inspect(file, expected, destination=dest, approved=True):
        result = call(owner,root+"/"+file+"/inspect","POST",dict(
            revision=1,destination=destination,approved=approved))
        assert not result["sent"] and result["hold"] == expected, result
        assert result["preview"] == ([] if expected else ["status=ok"])

    upload(b"x"*257,status=413)
    safe = upload(b"status=ok")
    start = time.monotonic()
    inspect(safe,None)
    inspect(safe,"destination","https://other.invalid")
    inspect(safe,"approval",approved=False)
    inspect(upload(b"status=ok\nAuthorization: Bearer fake-example-token"),"unverified")
    inspect(upload("住所 田中 test@example.invalid".encode()),"unverified")
    for category in ("video","image","audio"):
        inspect(upload(b"status=ok",category),"scopeUnverified")
    inspect(upload(b"status=ok","source"),"category")
    protected = upload(b"protected")
    until = (datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat()
    call(owner,root+"/"+protected,"POST",dict(until=until),204)
    call(owner,root+"/"+protected,"POST",dict(reason="blocked"),409)
    deleted = upload(b"example evidence")
    call(owner,root+"/"+deleted,"POST",dict(reason="  "),400)
    call(guest,root+"/"+deleted,"POST",dict(reason="blocked"),403)
    call(owner,root+"/"+deleted,"POST",dict(reason="試験終了"),204)
    call(owner,a+"/attachments/"+deleted,expect=410,partial=True)

    def status(file):
        return call(owner,a+"/trace/evidence/"+file)["nodes"][0]
    assert status(deleted)["availability"]=="deleted" and status(deleted)["reason"]=="試験終了"
    assert status(safe)["availability"]=="available"

    def on_disk(file):
        return "/attachments/"+a[1:]+"-"+file
    raw = compose("exec","-T","web","base64",on_disk(safe))
    blob = base64.b64decode(raw)
    assert len(blob)==37 and b"status=ok" not in blob
    broken = upload(b"broken")
    compose("exec","-T","web","sh","-ec",'printf x >> "$1"', "test",on_disk(broken))
    call(owner,a+"/attachments/"+broken,expect=503)
    assert status(broken)["availability"]=="missing"
    print("PASS encryption, tampering, quota, holds, explicit permission and protected deletion",flush=True)
    def persisted():
        time.sleep(max(0,61-(time.monotonic()-start)))
        call(owner,a+"/attachments/"+safe,expect=410,partial=True)
        assert call(owner,a+"/attachments/"+protected)==b"protected"
        assert status(safe)["availability"]=="expired" and status(protected)["availability"]=="available"
        print("PASS G06 evidence availability, expiry, hold, deletion and integrity")
        for _ in range(15):
            inventory = call(owner,root)
            files = {f["file"]:f for f in inventory["files"]}
            if files[safe]["deletedAt"] and inventory["used"]==initial["used"]+9:
                break
            time.sleep(1)
        assert files[safe]["deleteReason"]=="保存期限満了"
        reclaimed = status(safe)
        assert reclaimed["availability"]=="expired" and reclaimed["reason"]=="保存期限満了", reclaimed
        assert status(deleted)["availability"]=="deleted"
        assert status(protected)["availability"]=="available"
        assert files[deleted]["deleteReason"]=="試験終了" and files[deleted]["deletedAt"]
        assert inventory["used"]==initial["used"]+9
        compose("exec","-T","web","test","!","-e",on_disk(safe))
        print("PASS expiry, protection extension, usage recovery and deletion history after restart",flush=True)
    return persisted
