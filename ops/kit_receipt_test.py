"""Signed Windows Kit replay and vault checks in verify.py's disposable project."""
from hashlib import sha256
from uuid import UUID, uuid4

from device_test import enroll


def exercise_kit_receipts(call, compose, owner, guest, project, device, signed, clip, movie):
    issue = call(owner, project+"/issues", "POST", dict(fields=dict(title="Windows Kit 録画照合")))
    base = project+"/issues/"+issue["id"]+"/recipes"
    recipe = call(owner, base+"/fixture?kit=1")
    call(owner, base+"/draft", "PUT", dict(generation=0, recipe=recipe))
    published = call(owner, base+"/publish", "POST", dict(generation=1))
    queue = base+"/1/queue"
    _, other = enroll(call, owner, project)
    digest = sha256(clip).hexdigest()
    trial = dict(status="completed", restored=True, environment=recipe["environment"], observations=[
        dict(step=1, start="2026-01-01T00:00:00Z", end="2026-01-01T00:00:01Z",
             actual=recipe["steps"][0]["symptom"], matches=1, ready=True)])

    def request(count=1):
        return call(owner, queue, "POST", dict(requestId=str(uuid4()), count=count,
                                              digest=published["digest"], deviceId=device))["id"]

    def send(action, n=0, expect=200, signer=signed, **options):
        command = dict(action=action, lease=lease, run=run, sequence=n, **options)
        return call(None, "/runner/probe", "POST", signer("fixture", command=command), expect)

    def upload(batch, recording=movie, again=False):
        nonlocal lease, run
        lease, run = str(uuid4()), str(UUID(int=0))
        job = send("claim", windowsKit=True, continueBatch=batch if again else None)
        assert job["batchId"]==batch
        run = job["run"]["id"]
        send("restored", 1)
        send("played", 2)
        send("diagnosed", 3, trial=trial)
        send("recording", 4, movie=recording)
        return queue+"/"+batch+"/runs/"+run+"/video"

    def status():
        return send("status", windowsKit=True)

    def reject():
        current = status()
        assert current["recordingStored"] is False and current.get("recordingReceipt") is None
        assert current["run"]["phase"]=="collecting"
        send("collected", 5, 409)
        send("collected", 5, 409, windowsKit=True, recordingDigest=digest)
        send("failed", 5)
        result = send("released", 6)
        assert result["state"]=="failed" and result["run"]["collection"]=="missing"
        assert result["run"]["cleanup"]=="released" and result["run"]["verdict"]=="reproduced"

    lease = run = None
    unavailable = upload(request())
    meta, = call(owner, queue)["movies"]
    path = f"/attachments/{UUID(project[1:])}-{UUID(meta['file'])}"
    assert status()["recordingReceipt"]["sha256"]==digest
    compose("exec", "-T", "web", "mv", "--", path, path+".away")
    try:
        send("collected", 5, 409)
        assert not status()["recordingStored"]
        lost, = call(owner, queue)["movies"]
        hidden, = call(guest, queue)["movies"]
        assert not lost["available"] and lost["unreadable"] and lost["file"]==meta["file"]
        assert not hidden["available"] and not hidden["unreadable"] and not hidden.get("file")
        call(guest, unavailable, expect=403)
        call(owner, unavailable, expect=503)
    finally:
        compose("exec", "-T", "web", "mv", "--", path+".away", path)
    assert status()["recordingReceipt"]["sha256"]==digest
    assert call(owner, queue)["movies"]==[meta]
    send("collected", 5)
    assert send("released", 6)["state"]=="completed"
    print("PASS Kit lost vault file prevents collection even for legacy device, readback after restoration", flush=True)

    changed = upload(request())
    entry, = call(owner, queue)["movies"]
    target = f"/attachments/{UUID(project[1:])}-{UUID(entry['file'])}"
    assert target!=path
    compose("exec", "-T", "web", "mv", "--", target, target+".original")
    try:
        compose("exec", "-T", "web", "cp", "--", path, target)
        reject()
        damaged, = call(owner, queue)["movies"]
        assert damaged["unreadable"] and not damaged["available"]
        call(owner, changed, expect=503)
    finally:
        compose("exec", "-T", "web", "mv", "--", target+".original", target)
    assert call(owner, changed)==clip and call(owner, queue)["batch"]["state"]=="failed"
    print("PASS Kit wrong trial file with identical MP4 rejected, restoration does not rewrite the result",flush=True)

    upload(request(), dict(movie, reason="interrupted"))
    reject()
    upload(request(), dict(reason="capture"))
    reject()
    deleted = upload(request())
    meta, = call(owner, queue)["movies"]
    assert status()["recordingReceipt"]["run"]==run
    call(owner, project+"/protection/"+meta["file"], "POST", dict(reason="回収前の削除"), 204)
    call(owner, deleted, expect=410)
    reject()
    print("PASS Kit partial, unavailable and deleted recordings stay missing, verdict retained and device released", flush=True)

    batch = request(2)
    saved = {}
    for index in range(2):
        url = upload(batch, again=index>0)
        send("status", expect=403, signer=other, windowsKit=True)
        current = status()
        assert current["recordingStored"] and current["recordingReceipt"]==dict(
            run=run, sha256=digest, bytes=len(clip), durationMs=movie["durationMs"], stepMs=movie["stepMs"])
        assert current["batchId"]==batch and current["run"]["deviceId"]==device and run not in saved
        assert send("heartbeat").get("recordingReceipt") is None
        send("collected", 5, 409, windowsKit=True)
        send("collected", 5, 409, windowsKit=True, recordingDigest="0"*64)
        for _ in range(2):
            result = send("collected", 5, windowsKit=True, recordingDigest=digest)
            assert result["run"]["collection"]=="collected" and len(result["run"]["events"])==6
        assert send("released", 6)["state"]==("waiting" if not index else "completed")
        assert status().get("recordingReceipt") is None
        saved[run] = url
    print("PASS Kit receipt bound to each of two signed runs, mismatches refused, collection idempotent",flush=True)

    def persisted():
        before = call(owner, queue)
        assert [row["id"] for row in before["batch"]["runs"]]==list(saved)
        for url in saved.values():
            call(guest, url, expect=403)
            assert sha256(call(owner, url)).hexdigest()==digest
            assert call(owner, url, partial=True, expect=206)==clip[1:3]
        assert call(owner, queue)==before
        print("PASS Kit receipts match both MP4 files after restart, range, no new run and video grant required", flush=True)
    return persisted
