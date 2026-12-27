"""Device-side, fixed Windows Kit only. No server-supplied commands or paths."""
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from windows_kit_workspace import recover, run_child, trial_base, workspace
from uuid import UUID

from aws_transfer import collect
from windows_kit_receive import DIGEST, extract, receive
from visual_studio import Lease, require_desktop, run_once
from windows_kit_workspace import _exclusive, _plain
from windows_probe import protect

ARCHIVE = Path(__file__).resolve().parents[1]/"artifacts"/f"windows-kit-{DIGEST[:12]}.zip"
CAPTURE = """from pathlib import Path
from uuid import UUID
from sys import argv
from aws_recorder import record
record(Path.cwd(),35,attempt=UUID(argv[1]),variant="Original",agent=True)
"""


def record(root, attempt, lease, lock):
    with ARCHIVE.open("rb") as source:
        receive(source, root/"kit.zip")
    extract(root/"kit.zip", root)
    (root/"kit.zip").unlink()
    subject = root/"experiments/replay-poc/Fixture/bin/Release/net10.0-windows/publish"
    hashes = {path.name: sha256(path.read_bytes()).hexdigest() for path in subject.iterdir()}
    env = {k:v for k,v in os.environ.items() if k.upper() in (
        "SYSTEMROOT", "WINDIR", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "SYSTEMDRIVE", "COMSPEC")}
    env.update(TMP=str(root), TEMP=str(root), DOTNET_ROOT=str(root/"dotnet"),
               DOTNET_ROOT_X64=str(root/"dotnet"), DOTNET_MULTILEVEL_LOOKUP="0",
               PATH=os.pathsep.join(map(str, (root/"python", root/"media", root/"dotnet",
                                              Path(os.environ["SystemRoot"])/"System32"))))
    lease.guard()
    require_desktop()
    lease.send("restored")
    run_child(lock, [root/"python/python.exe", "-B", "-X", "utf8", "-c", CAPTURE, str(attempt)],
                   env=env, cwd=root, timeout=50, stdin=subprocess.DEVNULL)
    return json.loads((root/"steps.json").read_bytes()), (root/"capture.mp4").read_bytes(), hashes


def pending_path(state):
    return trial_base().parent/f"pending-{UUID(state['device'])}.bin"


def cleared(attempt):
    root = trial_base()/attempt.hex
    for path in (root, root.with_suffix(".lease")):
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        return False
    return True


def reconcile(client, state):
    recover()
    path = pending_path(state)
    try:
        _plain(path, False)
    except FileNotFoundError:
        return
    with _exclusive(path, False) as file:
        recovered = resolve_pending(client, state, json.loads(protect(file.read(), True)))
    path.unlink()
    if recovered:
        print("Recovered Windows Kit", recovered, flush=True)


def resolve_pending(client, state, data):
    if data["server"] != client.server or data["device"] != state["device"]:
        raise ValueError("Wrong recovery target")
    lease = Lease(client, state)
    lease.lease = str(UUID(data["lease"]))
    if data.get("claiming") is True:
        status = lease.send("resolveClaim", windowsKit=True)
        if status == {"unclaimed": True}:
            return False
        data["run"] = status["run"]["id"]
        data["batch"] = status["batchId"]
        if data.get("continueBatch") and data["continueBatch"] != data["batch"]:
            raise ValueError("Unexpected continuation")
    else:
        status = None
    lease.run = str(UUID(data["run"]))
    if not cleared(UUID(lease.run)):
        raise RuntimeError("Trial cleanup pending")
    if status is None:
        status = lease.send("status")
    run = status["run"]
    if (status["batchId"], run["id"], run["deviceId"]) != (data["batch"], lease.run, state["device"]):
        raise ValueError("Unexpected trial")
    lease.sequence = len(run["events"])-1
    if run["phase"] not in ("cleanup", "finished"):
        lease.send("stopped" if status["state"]=="stopping" else "failed")
    if run["phase"] != "finished":
        run = lease.send("released")["run"]
    if run["phase"] != "finished" or run["cleanup"] != "released":
        raise RuntimeError("Unconfirmed cleanup")
    return lease.run


def persist(path, data, *, replace=False):
    temp = path.with_suffix(".writing")
    # Only the device lock owner can replace a staging file left before publication.
    if os.path.lexists(temp):
        _plain(temp, False)
        temp.unlink()
    with _exclusive(temp, True) as file:
        file.write(protect(json.dumps(data).encode()))
        file.flush()
        os.fsync(file.fileno())
    if replace:
        temp.replace(path)
    else:
        temp.rename(path)


def claim(lease, batch):
    path = pending_path(lease.state)
    data = dict(server=lease.client.server, device=lease.state["device"], lease=lease.lease)
    persist(path, dict(data, claiming=True, continueBatch=batch))
    job = lease.send("claim", continueBatch=batch, windowsKit=True)
    if job.get("idle") is True:
        path.unlink()
    else:
        persist(path, dict(data, batch=job["batchId"], run=job["run"]["id"]), replace=True)
    return job


def execute(lease, job):
    path = pending_path(lease.state)
    result = run_trial(lease, job)
    if result["run"]["phase"] == "finished" and result["run"]["cleanup"] == "released":
        path.unlink()
    return result["state"]


def run_trial(lease, job):
    lease.run = job["run"]["id"]
    lease.thread.start()
    attempt = UUID(lease.run)
    try:
        env = job["version"]["recipe"]["environment"]
        if (env["fixtureHash"] != DIGEST or not env["recording"] or job.get("agent")
                or env["dpi"] != ctypes.windll.user32.GetDpiForSystem()):
            raise ValueError("Kit environment mismatch")
        with workspace(attempt) as (root, lock):
            info, clip, hashes = record(root, attempt, lease, lock)
        if env["buildHash"] != hashes["Fixture.dll"]:
            raise ValueError("Wrong build")
        lease.guard()

        def send(action, sequence, **fields):
            if sequence != lease.sequence+1:
                raise ValueError("Dispatch out of order")
            lease.send(action, **fields)

        def verify(movie, digest):
            if not lease.send("status").get("recordingStored"):
                raise ValueError("Video unavailable in vault")

        collect(send, info, clip, attempt, "Original", hashes, env, verify)
        print("PASS Windows Kit", attempt, info["sha256"])
    finally:
        result = lease.finish(cleared(attempt))
    return result


def run_kit(client, state, wait):
    guard = pending_path(state).with_suffix(".lock")
    try:
        lock = _exclusive(guard, True)
    except FileExistsError:
        _plain(guard, False)
        lock = _exclusive(guard, False)
    with lock:
        reconcile(client, state)
        if not ARCHIVE.is_file() or shutil.disk_usage(trial_base()).free < 1024**3:
            raise ValueError("Kit missing or insufficient space")
        return run_once(client, state, wait, kit=execute, kit_claim=claim)
