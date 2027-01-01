"""Windows controller checkpoint for a single synthetic transfer."""
from base64 import b64decode, b64encode
import json
from uuid import UUID

import win32crypt

from aws_s3 import Evidence, publish, transfer_context


def checkpoint(journal, bucket, attempt, lease, digest, variant, hashes, environment, *, session_zip=False):
    data = dict(bucket=bucket, attempt=str(attempt), lease=lease, digest=digest,
                variant=variant, hashes=hashes, environment=environment, sessionZip=session_zip)
    raw = json.dumps(data,allow_nan=False).encode()
    sealed = win32crypt.CryptProtectData(raw,None,attempt.bytes,None,None,1)
    publish(journal.with_suffix(".dpapi"),b64encode(sealed).decode("ascii"))


def restart(journal, client, bucket, attempt, dispatch, verify):
    sealed = b64decode(json.loads(journal.with_suffix(".dpapi").read_bytes()),validate=True)
    raw = win32crypt.CryptUnprotectData(sealed,attempt.bytes,None,None,1)[1]
    data = json.loads(raw)
    if data["bucket"]!=bucket or data["attempt"]!=str(attempt) or not UUID(data["lease"]).int:
        raise ValueError("Unexpected transfer identity")
    def send(*args,**kwargs):
        return dispatch(data["lease"],*args,**kwargs)
    status = send("status")
    run = status["run"]
    if run["id"]!=str(attempt):
        raise ValueError("Unexpected active run")
    interrupted = data["variant"]=="Exit"
    release = 4 if interrupted else 6
    events = run["events"]
    if run["phase"]=="finished" or len(events)>release:
        raise ValueError("Cleanup already advanced")
    if data.get("sessionZip",False) is True:
        from session_s3 import SessionArchive
        store = SessionArchive(client,bucket,attempt)
    elif data.get("sessionZip",False) is False:
        store = Evidence(client,bucket,attempt)
    else:
        raise ValueError("Unknown evidence format")
    if journal.exists():
        context = transfer_context(data["variant"],data["hashes"],data["environment"])
        if (status["recordingStored"] is not True or run["phase"]!="cleanup" or len(events)!=release or
                events[release-2]["sequence"]!=release-2 or events[release-2]["action"]!="recording" or
                events[release-1]["sequence"]!=release-1 or
                events[release-1]["action"]!=("failed" if interrupted else "collected")):
            raise ValueError("Unconfirmed collected evidence")
        return store.resume_cleanup(journal,verify,expected=dict(digest=data["digest"],release=release,context=context))
    return store.commit(data["digest"],data["variant"],data["hashes"],send,
                        data["environment"],verify,journal)
