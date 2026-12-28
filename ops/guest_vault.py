"""Run a synthetic Windows layout reservation on a local, paired controller."""
import argparse
import base64
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
import time
from urllib.parse import urlsplit
from uuid import UUID
from zipfile import BadZipFile, ZipFile

import guest_fixture as fixture
import guest_runtime as runtime

sys.path.insert(0, str(runtime.BASE/"runner"))
from device import Runner
from visual_studio import Lease, LeaseInactive
import windows_kit_runner as kit
from windows_kit_receive import EXPANDED, MIB
from windows_probe import LOCAL, protect

CAPABILITIES = dict(windowsKit=True, supportsVariants=True, kitSymbols=fixture.SYMBOLS,
                    layoutImage=runtime.IMAGE_SHA256)


def announce(client, state, release, pins, *, media=None):
    if urlsplit(client.server).hostname != "127.0.0.1":
        raise ValueError("Local trial only")
    if runtime.inventory(release) != pins or pins[runtime.DATA] != runtime.IMAGE_SHA256:
        raise ValueError("Controller release changed")
    runtime.controller_media(media)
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
    kit.persist(kit.pending_path(lease.state), dict(server=lease.client.server,
                device=lease.state["device"], lease=lease.lease, batch=batch, run=lease.run,
                layoutMovie=dict(sha256=digest, bytes=len(clip), durationMs=proof["durationMs"],
                                 stepMs=proof["stepMs"])), replace=True)
    lease.upload(movie)
    kit.verify_vault(lease, batch, movie, digest, len(clip))
    lease.send("collected", windowsKit=True, recordingDigest=digest)


def recover(client, state):
    if urlsplit(client.server).hostname != "127.0.0.1" or state["server"] != client.server:
        raise ValueError("Local trial only")
    return kit.reconcile(client, state)


def run_once(client, state, release, pins, batch=None, *, wait=0):
    with kit.device_lock(state):
        if recover(client, state):
            return None
        return run_locked(client, state, release, pins, batch, wait)


def run_locked(client, state, release, pins, batch, wait, *, media=None):
    announce(client, state, release, pins, media=media)
    scratch = kit.trial_base()
    needed = (release/runtime.DATA).stat().st_size*2 + 64*1024**2
    deadline = time.monotonic()+wait
    while True:
        if shutil.disk_usage(scratch).free < needed:
            raise OSError("Insufficient space for guest and evidence")
        lease = Lease(client,state)
        job = kit.claim_trial(lease, batch, **CAPABILITIES)
        if job.get("idle") is not True:
            break
        if time.monotonic() >= deadline:
            return None
        time.sleep(2)
    lease.run = job["run"]["id"]
    attempt = UUID(lease.run)
    lease.renew_seconds = 1
    lease.thread.start()
    settled = False
    try:
        recipe = job["version"]["recipe"]
        env = recipe["environment"]
        variant = {"ResetFixture / "+v: v for v in ("Original","Fixed")}.get(recipe["restore"])
        if (str(attempt) != lease.run or job["run"]["deviceId"] != state["device"] or job.get("agent")
                or recipe["capabilities"] != "Windows Kit" or variant is None
                or env["tools"] != ".NET 10 WPF Offscreen / Portable PDB" or env["window"] != "WPF 画面外描画"
                or env["fixtureHash"] != fixture.ARTIFACT or env["buildHash"] != fixture.FILES["Fixture.dll"]
                or env["recording"] is not True or env["dpi"] != 96):
            raise ValueError("Unexpected layout job")
        with kit.workspace(attempt) as (root, lock):
            target = shutil.copytree(release,root/"guest")
            lease.guard()
            lease.send("restored")
            raw = runtime.execute(target, pins, attempt, variant, cancelled=lease.done.is_set, lock=lock)
            lease.guard()
            info = runtime.receive(raw, attempt, variant, root/"evidence", lock=lock, media=media)
            clip = fixture.read_file(root/"evidence/capture.mp4", 1048576)
            collect(lease, job["batchId"], env, info, clip)
        settled = True
    except (InterruptedError, LeaseInactive):
        if lease.send("status")["state"] != "stopping":
            raise
        settled = True
    finally:
        clean = kit.cleared(attempt)
        if not settled and clean:
            # A failed reply can hide a committed movie. Reconcile before reporting failure.
            lease.done.set()
            lease.thread.join()
            recover(client, state)
        else:
            status = lease.finish(clean)
            run = kit.trial_reply(lease, job["batchId"], status)
            if clean and run["phase"] == "finished" and run["cleanup"] == "released":
                kit.pending_path(state).unlink()
            else:
                raise RuntimeError("Unconfirmed layout cleanup")
    return status


def main(args):
    client = Runner(args.server, args.cert)
    state = json.loads(protect((LOCAL/"Demiglace/devices"/f"{args.device}.bin").read_bytes(), True))
    if state["device"] != str(args.device) or state["server"] != client.server:
        raise ValueError("Device or server mismatch")
    with kit.device_lock(state):
        if recover(client, state) or args.recover_only:
            print("復旧処理を終了しました。新しい予約は取得していません。")
            return
        run_batch(client, state, args.wait)


def prepare_portable(work):
    kit.require_space(work, 3*EXPANDED + 64*MIB)
    try:
        subject = work/"subject"
        fixture.stage(subject, *kit.diagnostic_files())
        release = work/"release"
        release.mkdir()
        runtime.assemble(release/runtime.DATA, subject)
        # Run.exe holds the installed files against its embedded manifest until exit.
        launcher = fixture.read_file(runtime.BASE/"artifacts"/runtime.EXE, 8*MIB)
        (release/runtime.EXE).write_bytes(launcher)
        pins = {runtime.EXE: sha256(launcher).hexdigest(), runtime.DATA: runtime.IMAGE_SHA256}
        media = work/"media"
        media.mkdir()
        with ZipFile(runtime.KIT) as archive:
            for name in runtime.MEDIA:
                with archive.open("media/"+name) as src, (media/name).open("xb") as dest:
                    shutil.copyfileobj(src, dest)
        runtime.controller_media(media)
        return release, pins, media
    except (OSError, ValueError, KeyError, BadZipFile) as error:
        raise kit.KitPreflightError(
            "画面外描画の実行環境を準備できません。空き容量と Windows Kit の配布物を確認してください。") from error


def run_portable(client, state, wait):
    if urlsplit(client.server).hostname != "127.0.0.1" or state["server"] != client.server:
        raise kit.KitPreflightError("画面外描画は 127.0.0.1 の合成試験専用です。予約は取得していません。")
    with kit.device_lock(state):
        if recover(client, state):
            print("復旧処理を終了しました。新しい予約は取得していません。")
            return
        run_batch(client, state, wait, portable=True)


def run_batch(client, state, wait, *, portable=False):
    with kit.workspace() as (work, _):
        if portable:
            release, pins, media = prepare_portable(work)
        else:
            import guest_fixture_build
            guest_fixture_build.build(work/"fixture")
            release = work/"release"
            pins = runtime.build(release, work/"fixture")
            media = None
        batch = None
        while True:
            result = run_locked(client, state, release, pins, batch, wait, media=media)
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
    parser.add_argument("--recover-only", action="store_true", help="未処理の回収だけを照合し、新規予約を取得せずに終了")
    main(parser.parse_args())
