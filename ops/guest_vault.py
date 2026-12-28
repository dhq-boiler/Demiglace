"""Run a synthetic Windows layout reservation on a local, paired controller."""
import argparse
import base64
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit
from uuid import UUID

import guest_fixture as fixture
import guest_fixture_build
import guest_runtime as runtime

sys.path.insert(0, str(runtime.BASE/"runner"))
from device import Runner
from visual_studio import Lease, LeaseInactive
from windows_kit_runner import verify_vault
from windows_probe import LOCAL, protect

CAPABILITIES = dict(windowsKit=True, supportsVariants=True, kitSymbols=fixture.SYMBOLS,
                    layoutImage=runtime.IMAGE_SHA256)


def announce(client, state, release, pins):
    if urlsplit(client.server).hostname != "127.0.0.1":
        raise ValueError("Local trial only")
    if runtime.inventory(release) != pins or pins[runtime.DATA] != runtime.IMAGE_SHA256:
        raise ValueError("Controller release changed")
    runtime.controller_media()
    command = dict(action="registerLayout", **CAPABILITIES)
    result = client.send("probe", client.sign(state, "fixture", [], command=command))
    if result != dict(id=state["device"], image=runtime.IMAGE_SHA256):
        raise ValueError("Layout registration mismatch")


def collect(lease, batch, environment, info, clip):
    # No interactive agent receipt exists for this mode. Submit the actual layout trace.
    digest = sha256(clip).hexdigest()
    if (info["mode"] != "offscreen" or info["attempt"] != lease.run or info["sha256"] != digest
            or info["build"] != environment["buildHash"] or info["symbols"] != fixture.SYMBOLS
            or info["image"] != runtime.IMAGE_SHA256):
        raise ValueError("Mismatched layout evidence")
    start = datetime.fromisoformat(info["epoch"])
    step = dict(step=1, actual=info["outcome"], matches=1, ready=True,
                start=(start+timedelta(milliseconds=info["invoked"])).isoformat(),
                end=(start+timedelta(milliseconds=info["observed"])).isoformat())
    trial = dict(status="completed", environment=environment, restored=True, observations=[step])
    proof = dict(attempt=lease.run, variant=info["variant"], image=info["image"], sha256=digest,
                 stepMs=info["invoked"]//40*40, durationMs=info["durationMs"])
    trace = None
    if fault := info["exception"]:
        trace = dict(line=fault["line"], frames=[fault["method"]], emptyTitle=True, symbolDigest=fault["symbols"])
    movie = dict(data=base64.b64encode(clip).decode("ascii"), stepMs=proof["stepMs"], durationMs=proof["durationMs"])
    lease.guard()
    lease.send("played")
    lease.send("diagnosed", trial=trial, trace=trace, layout=proof)
    lease.upload(movie)
    verify_vault(lease, batch, movie, digest, len(clip))
    lease.send("collected", windowsKit=True, recordingDigest=digest)


def run_once(client, state, release, pins, scratch, batch=None, *, wait=0):
    announce(client, state, release, pins)
    needed = (release/runtime.DATA).stat().st_size*2 + 64*1024**2
    deadline = time.monotonic()+wait
    while True:
        if shutil.disk_usage(scratch).free < needed:
            raise OSError("Insufficient space for guest and evidence")
        lease = Lease(client,state)
        job = lease.send("claim", continueBatch=batch, **CAPABILITIES)
        if job.get("idle") is not True:
            break
        if time.monotonic() >= deadline:
            return None
        time.sleep(2)
    lease.run = job["run"]["id"]
    lease.renew_seconds = 1
    lease.thread.start()
    workspace = None
    try:
        attempt = UUID(lease.run)
        recipe = job["version"]["recipe"]
        env = recipe["environment"]
        variant = {"ResetFixture / "+v: v for v in ("Original","Fixed")}.get(recipe["restore"])
        if (str(attempt) != lease.run or job["run"]["deviceId"] != state["device"] or job.get("agent")
                or recipe["capabilities"] != "Windows Kit" or variant is None
                or env["tools"] != ".NET 10 WPF Offscreen / Portable PDB" or env["window"] != "WPF 画面外描画"
                or env["fixtureHash"] != fixture.ARTIFACT or env["buildHash"] != fixture.FILES["Fixture.dll"]
                or env["recording"] is not True or env["dpi"] != 96):
            raise ValueError("Unexpected layout job")
        workspace = TemporaryDirectory(dir=scratch, prefix="trial-")
        root = Path(workspace.name)
        target = shutil.copytree(release,root/"guest")
        lease.guard()
        lease.send("restored")
        raw = runtime.execute(target, pins, attempt, variant, cancelled=lease.done.is_set)
        lease.guard()
        info = runtime.receive(raw, attempt, variant, root/"evidence")
        clip = fixture.read_file(root/"evidence/capture.mp4", 1048576)
        collect(lease, job["batchId"], env, info, clip)
    except (InterruptedError, LeaseInactive):
        if lease.send("status")["state"] != "stopping":
            raise
    finally:
        try:
            if workspace is not None:
                workspace.cleanup()
        finally:
            status = lease.finish(workspace is None or not Path(workspace.name).exists())
    return status


def main(args):
    client = Runner(args.server, args.cert)
    state = json.loads(protect((LOCAL/"Demiglace/devices"/f"{args.device}.bin").read_bytes(), True))
    if state["device"] != str(args.device) or state["server"] != client.server:
        raise ValueError("Device or server mismatch")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        guest_fixture_build.build(work/"fixture")
        release = work/"release"
        pins = runtime.build(release, work/"fixture")
        batch = None
        while True:
            result = run_once(client, state, release, pins, work, batch, wait=args.wait)
            if result is None:
                print("予約なし")
                return
            print(result["run"]["id"], result["state"], result["run"]["verdict"], flush=True)
            if result["state"] != "waiting":
                if result["state"] != "completed":
                    raise SystemExit(1)
                return
            batch = result["batchId"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server",default="https://127.0.0.1:5188")
    parser.add_argument("--device",type=UUID,required=True)
    parser.add_argument("--cert",type=Path,required=True)
    parser.add_argument("--wait",type=int,default=0)
    main(parser.parse_args())
