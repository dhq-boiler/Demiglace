"""Kill the synthetic layout controller at actual trial boundaries, then start a new process."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch
from uuid import UUID

import psutil
import guest_vault as vault

kit = vault.kit


def interrupted_controller():
    info = json.load(sys.stdin)
    root = Path(os.environ["LOCALAPPDATA"])
    state = json.loads(vault.protect((root/"Demiglace/devices"/(info["device"]+".bin")).read_bytes(), True))
    client = vault.Runner(state["server"], str(root/"server.pem"))
    send = vault.Lease.send

    def hold_response(lease, action, **options):
        result = send(lease, action, **options)
        if action == info["stop"]:
            (root/"accepted").touch(exist_ok=False)
            time.sleep(70)
        return result

    with patch.object(vault.Lease, "send", hold_response):
        vault.run_once(client, state, Path(info["release"]), info["pins"])
    raise AssertionError("Controller reached the end")


def exercise_recovery(client, device, folder, release, pins, reserve, api):
    scratch = kit.trial_base()
    assert scratch.is_relative_to(folder.resolve())
    pending = kit.pending_path(device)
    credentials = folder/"Demiglace/devices"
    credentials.mkdir()
    ident = device["device"]
    with (credentials/(ident+".bin")).open("xb") as f:
        f.write(vault.protect(json.dumps(device).encode()))
    cli = [sys.executable,"-B","-X","utf8",vault.__file__,"--server",client.server,
           "--cert",str(folder/"server.pem"),"--device",ident]
    completed = ["claim","restored","played","diagnosed","recording","collected","released"]
    for scenario in ("claim", "frame", "recording", "released", "cancelled", "expired"):
        stop = "recording" if scenario in ("cancelled","expired") else scenario
        queue, batch = reserve("OriginalLayout")
        signal = folder/"accepted"
        assert not signal.exists() and not pending.exists()
        children = []
        with subprocess.Popen([sys.executable,"-B","-X","utf8",__file__],stdin=subprocess.PIPE) as proc:
            try:
                proc.stdin.write(json.dumps(dict(device=ident,release=str(release),pins=pins,stop=stop)).encode())
                proc.stdin.close()
                deadline = time.monotonic()+50
                while not signal.exists():
                    assert proc.poll() is None, (stop,proc.returncode)
                    if stop == "frame" and any(scratch.glob("*/guest trial */dg-guest-*/subject/frame00.png")):
                        children = psutil.Process(proc.pid).children(recursive=True)
                        assert any(c.name().lower()=="dotnet.exe" for c in children)
                        break
                    assert time.monotonic()<deadline, stop
                    time.sleep(.015)
                try:
                    with kit.device_lock(device):
                        raise AssertionError("Second controller acquired an active device")
                except OSError as e:
                    assert e.winerror == 32
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=10)
        signal.unlink(missing_ok=True)
        data = pending.read_bytes()
        record = json.loads(vault.protect(data,True))
        assert record["lease"].encode() not in data and "key" not in record
        before = api(queue)["batch"]
        run, = before["runs"]
        assert before["id"] == batch["id"]
        if stop == "claim":
            assert record["claiming"] and "run" not in record
        else:
            assert (record["batch"],record["run"]) == (batch["id"],run["id"])
        if stop == "frame":
            path = scratch/UUID(run["id"]).hex
            assert path.exists()
            assert not psutil.wait_procs(children,timeout=20)[1]
        if stop in ("recording","released"):
            assert set(record["layoutMovie"]) == {"bytes","sha256","durationMs","stepMs"}
            assert [e["action"] for e in run["events"]]==completed[:5 if stop=="recording" else 7]
        if scenario == "expired":
            deadline = time.monotonic()+45
            while api(queue)["batch"]["state"] != "blocked":
                assert time.monotonic() < deadline
                time.sleep(.5)
            assert api(queue)["batch"]["runs"][0]["cleanup"]=="unknown"
        elif scenario == "cancelled":
            assert api(queue+"/"+batch["id"]+"/cancel","POST")["state"] == "stopping"
        elif scenario == "recording":
            with patch.object(client,"send",side_effect=TimeoutError()):
                try:
                    vault.run_once(client,device,release,pins)
                except TimeoutError:
                    pass
                else:
                    raise AssertionError("Recovery accepted without a reply")
            assert pending.read_bytes()==data and api(queue)["batch"]==before
        subprocess.run(cli if stop=="claim" else [*cli,"--recover-only"],check=True,timeout=25)
        assert not pending.exists() and not list(scratch.iterdir())
        current = api(queue)
        after, = current["batch"]["runs"]
        assert after["id"]==run["id"] and after["cleanup"]=="released"
        events = [event["action"] for event in after["events"]]
        if stop in ("claim","frame"):
            assert events==completed[:1 if stop=="claim" else 2]+["failed","released"]
            assert current["batch"]["state"]=="failed" and not current["movies"][0]["available"]
        else:
            if scenario == "expired":
                assert events==completed[:5]+["released"] and current["batch"]["state"]=="failed"
                assert after["collection"]=="unknown"
            elif scenario == "cancelled":
                assert events==completed[:5]+["stopped","released"] and current["batch"]["state"]=="cancelled"
                assert after["collection"]=="missing"
            else:
                assert events==completed and current["batch"]["state"]=="completed"
            url = queue+"/"+batch["id"]+"/runs/"+run["id"]+"/video"
            assert sha256(api(url)).hexdigest()==record["layoutMovie"]["sha256"]
        subprocess.run([*cli,"--recover-only"],check=True,timeout=20)
        assert api(queue)==current
        print("PASS controller killed at",stop,scenario,"single trial, verified recovery and repeat startup",flush=True)


if __name__ == "__main__":
    interrupted_controller()
