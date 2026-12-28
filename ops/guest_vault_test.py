"""Signed layout playback in the disposable Web/SilverHamu stack. No desktop or cloud."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import time
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from uuid import uuid4

import guest_fixture_build
import guest_runtime as runtime
import guest_vault as vault
from visual_studio import Lease


def exercise_vault(client, device, other, api, base, folder, compose, owner, reader):
    def browser(**fields):
        subprocess.run(["node","ops/windows_kit_ux.cjs"],check=True,timeout=60,
            env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
            input=json.dumps(dict(url=client.server,key=owner,device=device["device"],**fields)).encode())

    def refused(code, send, action, **fields):
        try:
            send(action, **fields)
        except HTTPError as error:
            assert error.code == code, (action,error.code)
        else:
            raise AssertionError("Unexpected success: "+action)

    caps = vault.CAPABILITIES
    wrong = dict(caps, layoutImage="0"*64)
    def register(action, **fields):
        return client.send("probe",client.sign(other,"fixture",[],command=dict(action=action,**fields)))

    refused(400, register, "registerLayout", **wrong)
    refused(400, register, "registerLayout", **dict(caps,kitSymbols="0"*64))
    api(base+"/fixture?kit=1&variant=ExitLayout",expect=400)
    scratch = vault.kit.trial_base()
    assert scratch.is_relative_to(folder.resolve())
    saved = []
    with TemporaryDirectory(dir=folder) as tmp:
        source = Path(tmp)
        guest_fixture_build.build(source/"fixture")
        release = source/"release"
        pins = runtime.build(release,source/"fixture")
        vault.announce(client,device,release,pins)
        for version, variant in enumerate(("OriginalLayout","FixedLayout"),1):
            browser(version=version, variant=variant)
            queue = base+f"/{version}/queue"
            batch = api(queue)["batch"]
            assert batch["request"]["deviceId"] == device["device"]
            config = api(base+f"/playback?version={version}")
            assert config["offscreen"] and config["kitVariant"] == variant
            assert [item["id"] for item in config["devices"]] == [device["device"]]
            assert Lease(client,other).send("claim",**caps)["idle"]
            for options in (wrong, dict(caps, layoutImage=None), dict(caps,kitSymbols="0"*64)):
                assert Lease(client,device).send("claim",**options)["idle"]
            assert not api(queue)["batch"]["runs"]
            if version == 1:
                with patch.object(vault.shutil,"disk_usage",return_value=type("Disk",(),{"free":0})):
                    try:
                        vault.run_once(client,device,release,pins)
                    except OSError as exc:
                        assert "Insufficient space" in str(exc)
                    else:
                        raise AssertionError("Not enough space")
                with patch.object(runtime.shutil,"which",return_value=None):
                    try:
                        vault.run_once(client,device,release,pins)
                    except ValueError as exc:
                        assert "Missing controller encoder" in str(exc)
                    else:
                        raise AssertionError("Missing encoder")
                assert api(queue)["batch"] == batch
                print("PASS disk or encoder unavailable leaves reservation unclaimed", flush=True)
            real_send = Lease.send
            uploads = []
            submitted = {}

            def checked_send(self, action, **fields):
                def try_send(name, **data):
                    return real_send(self,name,**data)
                if action == "diagnosed":
                    proof = fields["layout"]
                    for change in ({"attempt":str(uuid4())}, {"variant":"Exit"}, {"image":"1"*64},
                                   {"durationMs":proof["durationMs"]+80}):
                        refused(400,try_send,action,**dict(fields,layout=dict(proof,**change)))
                    refused(400,try_send,action,**dict(fields,layout=None))
                    submitted.update(proof)
                if action == "recording":
                    movie = fields["movie"]
                    for change in ({"stepMs":movie["stepMs"]+1}, {"data":"YWJj"}):
                        refused(409,try_send,action,movie=dict(movie,**change))
                if action == "collected":
                    refused(409,try_send,action,windowsKit=True,recordingDigest="0"*64)
                    assert any(scratch.glob("*/evidence/capture.mp4"))
                result = try_send(action,**fields)
                if action == "recording":
                    uploads.append(self.run)
                    if version == 2:
                        raise ConnectionError("Simulated lost upload reply")
                return result

            with patch.object(Lease,"send",checked_send):
                result = vault.run_once(client,device,release,pins)
            assert result["state"]=="completed" and not list(scratch.iterdir())
            current = api(queue)
            run, = current["batch"]["runs"]
            movie, = current["movies"]
            assert uploads == [run["id"]]
            assert movie["offscreen"] and movie["stepMs"]==submitted["stepMs"]
            assert run["id"]==submitted["attempt"]==movie["id"] and run["deviceId"]==device["device"]
            assert run["collection"]=="collected" and run["cleanup"]=="released"
            if version == 1:
                assert run["verdict"]=="reproduced" and run["trace"]["line"]==4
            else:
                assert run["verdict"]=="notReproduced" and run.get("trace") is None
            api(queue,"POST",dict(count=1,requestId=str(uuid4()),digest=batch["request"]["digest"],
                                 deviceId=other["device"]),expect=409)
            url = f"{queue}/{batch['id']}/runs/{run['id']}/video"
            saved.append((url,queue,version,variant,current,submitted))
            print("PASS",variant,"signed evidence, wrong bindings refused, sealed before teardown",flush=True)
        print("PASS lost MP4 response resolved by receipt, one upload",flush=True)

        def reserve(variant):
            generation = api(base)["generation"]
            recipe = api(base+"/fixture?kit=1&variant="+variant)
            api(base+"/draft","PUT",dict(generation=generation,recipe=recipe))
            published = api(base+"/publish","POST",dict(generation=generation+1))
            queue = base+f"/{published['version']}/queue"
            batch = api(queue,"POST", dict(count=1,requestId=str(uuid4()),digest=published["digest"],
                                          deviceId=device["device"]))
            return queue, batch

        queue, batch = reserve("OriginalTrace")
        assert vault.run_once(client,device,release,pins) is None
        assert api(queue)["batch"] == batch
        assert api(queue+"/"+batch["id"]+"/cancel","POST")["state"] == "cancelled"
        print("PASS layout runner cannot claim a signed desktop job",flush=True)

        queue, batch = reserve("FixedLayout")
        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(vault.run_once,client,device,release,pins)
            deadline = time.monotonic()+45
            while not any(scratch.glob("*/guest trial */dg-guest-*/subject/frame00.png")):
                if task.done():
                    raise AssertionError(task.result())
                assert time.monotonic()<deadline
                time.sleep(.02)
            assert api(queue+"/"+batch["id"]+"/cancel","POST")["state"]=="stopping"
            cancelled = task.result(timeout=20)
        assert cancelled["state"]=="cancelled" and not list(scratch.iterdir())
        stopped = api(queue)
        run, = stopped["batch"]["runs"]
        assert [item["action"] for item in run["events"]]==["claim","restored","stopped","released"]
        assert not stopped["movies"][0]["available"] and run["cleanup"]=="released"
        print("PASS cancellation during actual WPF render, released with no video or retry", flush=True)
        from guest_recovery_test import exercise_recovery
        exercise_recovery(client,device,folder,release,pins,reserve,api)

    assert not release.exists() and not list(scratch.iterdir())
    compose("up","-d","--no-deps","--force-recreate","--wait","web")
    assert len({proof["sha256"] for *_,proof in saved})==2
    for url,queue,version,variant,current,proof in saved:
        api(url,expect=403,user=reader)
        data = api(url)
        assert sha256(data).hexdigest() == proof["sha256"]
        assert api(url,partial=True,expect=206) == data[16:48]
        subprocess.run(["ffmpeg","-v","error","-nostdin","-xerror","-i","pipe:0","-f","null","-"],
                       input=data,check=True,timeout=15)
        browser(variant=variant,version=version,playback="restored",stepMs=proof["stepMs"])
        assert api(queue)["batch"] == current["batch"] and api(queue)["total"] == 1
        print("PASS after deletion and Web replacement",variant,proof["attempt"],proof["sha256"],
              "seek",proof["stepMs"],"duration",proof["durationMs"],flush=True)
