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
    if send("status")["run"]["id"]!=str(attempt):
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
        if receipt["digest"]!=data["digest"] or receipt["release"]!=(4 if data["variant"]=="Exit" else 6):
            raise ValueError("Unexpected cleanup receipt")
        return store.resume_cleanup(journal)
    return store.commit(data["digest"],data["variant"],data["hashes"],send,
                        data["environment"],verify,journal)
