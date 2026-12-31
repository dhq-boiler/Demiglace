"""Stop only the synthetic sender. Recorded media is a generated test pattern."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"runner"))
from device import Runner
import windows_kit_runner as kit


def sender():
    scenario, state = json.load(sys.stdin)
    assert urlsplit(state["server"]).hostname == "127.0.0.1"
    root = Path(os.environ["LOCALAPPDATA"])
    client = Runner(state["server"], str(root/"server.pem"))
    clip = (root/"pattern.mp4").read_bytes()
    dispatch = client.send
    uploads = 0

    def deliver(action, body):
        nonlocal uploads
        event = json.loads(body["payload"])["command"]["action"]
        if event == "recording":
            uploads += 1
            assert uploads == 1
        if event == "recording" and scenario == "before":
            os._exit(71)
        result = dispatch(action, body)
        if event == "recording" and scenario == "timeout":
            raise TimeoutError("lost upload reply")
        if event == "recording" and scenario == "gateway":
            raise HTTPError(client.server, 502, "lost upstream reply", {}, None)
        if event == scenario or (event == "recording" and scenario == "cancel"):
            os._exit(71)
        return result

    def recording(work, attempt, lease, lock, build, variant, *, diagnostics):
        assert not diagnostics
        lease.send("restored")
        outcome = {"Original":"保存失敗  ·  Draft title is empty.", "Fixed":"保存完了  ·  無題", "Exit":None}[variant]
        code = 73 if variant == "Exit" else 0
        hashes = {"Fixture.dll":build}
        agent = dict(attempt=str(attempt), transport="named-pipe", actions=["ResetFixture","SaveFixture"], exitCode=code)
        return (dict(attempt=str(attempt), agent=agent, variant=variant, exitCode=code, hashes=hashes,
                     outcome=outcome, sha256=sha256(clip).hexdigest(), epoch="2026-01-01T00:00:00Z",
                     firstFrameMs=0, invokeMs=125, observedMs=250, endMs=1000, durationMs=1000), clip, hashes)

    with (kit.device_lock(state), patch.object(client,"send",side_effect=deliver),
          patch.object(kit,"record",side_effect=recording),
          patch.object(kit.ctypes.windll.user32,"GetDpiForSystem",return_value=96)):
        lease = kit.Lease(client,state)
        result = kit.execute(lease,kit.claim(lease,None))
        assert scenario in ("timeout","gateway") and result == "completed" and uploads == 1


def exercise_upload(client, state, api, base, folder, compose):
    clip = subprocess.check_output(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
        "testsrc2=s=360x180:r=8","-t","1","-an","-c:v","libx264","-bf","0","-movflags",
        "frag_keyframe+empty_moov+default_base_moof","-f","mp4","pipe:1"], timeout=20)
    (folder/"pattern.mp4").write_bytes(clip)
    saved = []
    with patch.dict(os.environ, LOCALAPPDATA=str(folder)):
        pending = kit.pending_path(state)
        for variant, scenario in [("Original","recording"), ("Exit","recording"), ("Fixed","recording"),
                                  ("Original","before"), ("Original","cancel"), ("Fixed","collected"),
                                  ("Original","released"), ("Fixed","timeout"), ("Original","gateway")]:
            assert not pending.exists()
            generation = api(base)["generation"]
            recipe = api(base+"/fixture?kit=1&variant="+variant)
            api(base+"/draft","PUT",dict(generation=generation,recipe=recipe))
            published = api(base+"/publish","POST",dict(generation=generation+1))
            queue = base+f"/{published['version']}/queue"
            batch = api(queue,"POST",dict(count=1,requestId=str(uuid4()),digest=published["digest"],
                                           deviceId=state["device"]))
            child = subprocess.run([sys.executable,"-B","-X","utf8",__file__],timeout=30,
                                   input=json.dumps([scenario,state]).encode())
            live = scenario in ("timeout","gateway")
            assert child.returncode == (0 if live else 71), child.returncode
            before = api(queue)
            run, = before["batch"]["runs"]
            assert before["batch"]["id"] == batch["id"]
            if scenario == "cancel":
                assert api(queue+"/"+batch["id"]+"/cancel","POST")["state"] == "stopping"
            if not live:
                assert pending.exists()
                data = json.loads(kit.protect(pending.read_bytes(), True))
                assert data["run"] == run["id"] and len(pending.read_bytes()) < 2048
                if (variant,scenario) == ("Exit","recording"):
                    wrong = dict(data, movie=dict(data["movie"], reason=None))
                    kit.persist(pending, wrong, replace=True)
                    try:
                        kit.reconcile(client,state)
                    except kit.KitReceiptError:
                        assert pending.exists() and api(queue)["batch"] == before["batch"]
                    else:
                        raise AssertionError("An interrupted movie cannot prove a complete recording")
                    kit.persist(pending, data, replace=True)
                with patch.object(kit, "run_once") as poll:
                    kit.run_kit(client,state,0)
                if scenario == "recording":
                    actual = api(queue)["batch"]["runs"][0]["collection"]
                    assert actual == "collected", (variant,scenario,actual)
                poll.assert_not_called()
                proof = data["movie"]
                expected = dict(sha256=sha256(clip).hexdigest(), bytes=len(clip), durationMs=1000, stepMs=125)
                if variant == "Exit":
                    expected["reason"] = "interrupted"
                assert proof == expected
            assert not pending.exists() and not list(kit.trial_base().iterdir())
            after = api(queue)
            result, = after["batch"]["runs"]
            assert result["id"] == run["id"] and result["cleanup"] == "released"
            events = ["claim","restored"]+([] if variant == "Exit" else ["played","diagnosed"])
            if scenario != "before":
                events.append("recording")
                url = f"{queue}/{batch['id']}/runs/{run['id']}/video"
                assert api(url) == clip
                saved.append((url,queue,after["batch"]))
            else:
                assert not after["movies"][0]["available"]
            final = {"before":"failed","cancel":"stopped"}.get(scenario, "collected")
            assert [e["action"] for e in result["events"]] == events+[final,"released"]
            assert result["collection"] == ("collected" if final=="collected" else "missing")
            expected_state = "failed" if variant=="Exit" else {"before":"failed","cancel":"cancelled"}.get(scenario,"completed")
            assert after["batch"]["state"] == expected_state
            assert result["verdict"] == {"Original":"reproduced","Fixed":"notReproduced","Exit":"inconclusive"}[variant]
            if variant == "Exit":
                assert result["execution"] == "failed" and after["movies"][0]["reason"] == "interrupted"
            assert kit.reconcile(client,state) is None and api(queue)==after
            print("PASS upload recovery",variant,scenario,expected_state,final,flush=True)
    compose("up","-d","--no-deps","--force-recreate","--wait","web")
    for url, queue, batch in saved:
        assert api(url)==clip and api(queue)["batch"]==batch
    print("PASS",len(saved),"synthetic recordings and single-trial histories after Web replacement")


if __name__=="__main__":
    sender()
