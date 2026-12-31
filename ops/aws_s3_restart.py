"""Windows controller checkpoint for a single synthetic transfer."""
from base64 import b64decode, b64encode
import json
from uuid import UUID

import win32crypt

from aws_s3 import Evidence, publish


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
    if status["run"]["id"]!=str(attempt):
        raise ValueError("Unexpected active run")
    if data.get("sessionZip",False) is True:
        from session_s3 import SessionArchive
        store = SessionArchive(client,bucket,attempt)
    elif data.get("sessionZip",False) is False:
        store = Evidence(client,bucket,attempt)
    else:
        raise ValueError("Unknown evidence format")
    if journal.exists():
        receipt = json.loads(journal.read_bytes())
        interrupted = data["variant"]=="Exit"
        release = 4 if interrupted else 6
        if receipt["digest"]!=data["digest"] or receipt["release"]!=release:
            raise ValueError("Unexpected cleanup receipt")
        events = status["run"]["events"]
        if (status["recordingStored"] is not True or len(events)<release or
                events[release-1]["sequence"]!=release-1 or
                events[release-1]["action"]!=("failed" if interrupted else "collected")):
            raise ValueError("Unconfirmed collected evidence")
        return store.resume_cleanup(journal,verify)
    return store.commit(data["digest"],data["variant"],data["hashes"],send,
                        data["environment"],verify,journal)
