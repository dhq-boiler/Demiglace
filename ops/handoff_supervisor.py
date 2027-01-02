"""Crash fixture for the private loopback rehearsal. No credentials in the recovery descriptor."""
import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from uuid import UUID, uuid4

CLIENT = ["dotnet", "experiments/cloud-contract/bin/Release/net10.0/Contract.dll"]
FIELDS = ("Store", "Project", "Attempt", "Run", "Quote", "Refresh", "IssuedAt", "Provider", "Held")


def roots(store):
    root = Path(tempfile.gettempdir()) / ("dg-relay-"+UUID(store).hex)
    return root, root.with_name(root.name+"-proof")


@contextmanager
def private_store():
    store = str(uuid4())
    created = []
    try:
        for folder in roots(store):
            folder.mkdir(mode=0o700)
            created.append(folder)
        yield store
    finally:
        for folder in created:
            for file in folder.iterdir():
                file.unlink()
            folder.rmdir()


def supervise():
    request = json.loads(sys.stdin.readline())
    stage = request.pop("stopAt")
    root, proof = roots(request["Store"])
    descriptor = {key:request[key] for key in FIELDS}
    if "Kit" in request:
        if stage != "accepted" or request["Provider"] != "azure" or not request["Kit"]:
            raise ValueError("Unexpected movie dispatch")
        descriptor["Kit"] = request["Kit"]
    raw = json.dumps(descriptor, sort_keys=True).encode()
    with (root/"context.json").open("xb") as output:
        output.write(raw)
        output.flush()
        os.fsync(output.fileno())
        if "Kit" in request:
            # The pre-armed Windows observer must not race the sender for the journal lock.
            # Windows releases this byte even when the controller never signals a handoff.
            import msvcrt
            output.seek(0)
            msvcrt.locking(output.fileno(), msvcrt.LK_NBLCK, 1)
        if stage in ("committed","accepted"):
            request["LookupOnly"] = stage=="accepted"
            with (proof/"context.sha256").open("xb") as seal:
                seal.write(hashlib.sha256(raw).digest())
                seal.flush()
                os.fsync(seal.fileno())
            child = subprocess.run(CLIENT+["--dispatch-loopback"], input=json.dumps(request)+"\n",
                                   text=True, capture_output=True, timeout=25, check=True)
            if child.stdout.strip()!=stage:
                raise RuntimeError("Unexpected dispatch checkpoint")
        # No handoff bytes are passed to the test orchestrator before the forced termination.
        (root/stage).touch(exist_ok=False)
        sys.stdin.readline()


def interrupt(request, stage):
    checkpoint = roots(request["Store"])[0]/stage
    with subprocess.Popen([sys.executable, __file__], stdin=subprocess.PIPE, text=True) as proc:
        try:
            proc.stdin.write(json.dumps(dict(request,stopAt=stage))+"\n")
            proc.stdin.flush()
            deadline = time.monotonic()+35
            while not checkpoint.exists():
                if proc.poll() is not None or time.monotonic()>=deadline:
                    raise RuntimeError("Supervisor failed before "+stage)
                time.sleep(.05)
            assert proc.poll() is None
            proc.kill()
            assert proc.wait(timeout=10)!=0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)


def recover(store, binding):
    root, proof = roots(store)
    try:
        raw = (root/"context.json").read_bytes()
        if hashlib.sha256(raw).digest()!=(proof/"context.sha256").read_bytes():
            return None
        context = json.loads(raw)
    except (OSError, ValueError):
        return None
    fields = set(FIELDS)
    if "kit" in binding:
        fields.add("Kit")
        if (not binding["kit"] or context.get("Kit") != binding["kit"] or
                binding.get("lookupOnly") is not True or binding.get("provider") != "azure"):
            return None
    if set(context)!=fields or context["Store"]!=store or any(
        context[key]!=binding[field] for key,field in (("Project","project"),("Run","run"),
        ("Attempt","attempt"),("Provider","provider"),("Quote","rehearsalQuote"))):
        return None
    if binding.get("lookupOnly") is True:
        context["LookupOnly"]=True
    result = subprocess.run(CLIENT+["--recover-handoff"], input=json.dumps(context)+"\n",
                            text=True, capture_output=True, timeout=12, check=True)
    if result.stdout.strip()=="unavailable":
        return None
    receipt = json.loads(result.stdout)
    packet = base64.b64decode(receipt["Packet"],validate=True)
    if hashlib.sha256(packet).hexdigest().upper()!=receipt["Digest"]:
        raise RuntimeError("Handoff changed in transit")
    if context.get("LookupOnly"):
        receipt["LookupOnly"]=True
    return dict(receipt,IssuedAt=context["IssuedAt"],Refresh=context["Refresh"])


if __name__=="__main__":
    supervise()
