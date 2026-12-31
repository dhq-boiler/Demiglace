"""Live signed device, temporary Docker/SilverHamu project, synthetic desktop only."""
from hashlib import sha256
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from aws_transfer_test import setup_project
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"runner"))
from device import Runner
from visual_studio import Lease
from windows_kit_runner import run_kit

PORTABLE = os.getenv("DG_KIT_BOOTSTRAP")=="1"
LAYOUT = os.getenv("DG_KIT_PORTABLE_LAYOUT")=="1"


def exercise_preflight(client, device, api, queue, batch, folder):
    from unittest.mock import patch
    import windows_kit_runner as kit

    def denied(action, message):
        try:
            action()
        except kit.KitPreflightError as error:
            assert message in str(error), str(error)
        else:
            raise AssertionError("Unexpected playback")

    with (patch.dict(os.environ, LOCALAPPDATA=str(folder)),
          patch.object(kit,"require_desktop",side_effect=AssertionError("Desktop requested")) as desktop,
          patch.object(kit,"run_capture",side_effect=AssertionError("Recorder started")) as recorder):
        pending = kit.pending_path(device)
        with patch.object(kit,"available_bytes",return_value=kit.REPLAY_BYTES-1):
            denied(lambda: kit.claim(Lease(client,device),None), "空き容量")
        assert api(queue)["batch"]==batch and not pending.exists()
        print("PASS low quota preserves untouched queue and device",flush=True)
        for reason in ("ビルド","空き容量"):
            if reason=="空き容量":
                batch = api(queue,"POST",dict(count=1,requestId=str(uuid4()),digest=batch["request"]["digest"],
                                              deviceId=device["device"]))
            lease = Lease(client,device)
            job = kit.claim(lease,None)
            assert pending.exists() and job["batchId"]==batch["id"]
            environment = job["version"]["recipe"]["environment"]
            environment["dpi"] = kit.ctypes.windll.user32.GetDpiForSystem()
            if reason=="ビルド":
                environment["buildHash"] = "0"*64
                denied(lambda: kit.execute(lease, job), reason)
            else:
                with patch.object(kit,"available_bytes",side_effect=[kit.REPLAY_BYTES,kit.CAPTURE_BYTES-1]):
                    denied(lambda: kit.execute(lease, job), reason)
            after = api(queue)
            run, = after["batch"]["runs"]
            assert after["batch"]["id"]==batch["id"] and after["batch"]["state"]=="failed"
            assert run["cleanup"]=="released" and run["verdict"]=="inconclusive"
            assert [e["action"] for e in run["events"]]==["claim","failed","released"]
            assert after["movies"]==[dict(id=run["id"],reason="absent",available=False)]
            assert not pending.exists() and not list(kit.trial_base().iterdir())
            desktop.assert_not_called()
            recorder.assert_not_called()
            print("PASS preflight rejected before restored, no recording, release confirmed",reason,flush=True)


def exercise_playback_cancel(client, device, api, queue, batch, folder):
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic, sleep
    from unittest.mock import patch
    import windows_kit_runner as kit

    marker = folder/"child-active"
    child = f"""import time
with open("in-use", "xb"):
    with open({str(marker)!r}, "xb"):
        time.sleep(10)
    open({str(folder/'too-late')!r}, "xb").close()
"""
    synthetic = f"""import subprocess, sys
subprocess.run([sys.executable, "-B", "-c", {child!r}], check=True)
"""
    with (patch.dict(os.environ, LOCALAPPDATA=str(folder)),
          patch.object(kit, "CAPTURE", synthetic), patch.object(kit, "require_desktop"),
          patch.object(kit.ctypes.windll.user32, "GetDpiForSystem", return_value=96),
          patch.object(kit, "collect", side_effect=AssertionError("Cancelled movie submitted")),
          ThreadPoolExecutor(1) as worker):
        lease = Lease(client, device)
        job = kit.claim(lease, None)
        assert job["batchId"] == batch["id"] and batch["request"]["count"] == 2
        task = worker.submit(kit.execute, lease, job)
        deadline = monotonic()+55
        while not marker.exists():
            if task.done():
                raise AssertionError(task.result())
            assert monotonic() < deadline, "Synthetic subprocess did not start"
            sleep(.05)
        start = monotonic()
        assert api(queue+"/"+batch["id"]+"/cancel", "POST")["state"] == "stopping"
        try:
            outcome = task.result(timeout=20)
        finally:
            print(f"Cancellation to release {monotonic()-start:.2f}s", flush=True)
        assert outcome == "cancelled" and monotonic()-start < 6
        marker.unlink()
        assert not (folder/"too-late").exists()
        latest = api(queue)
        run, = latest["batch"]["runs"]
        assert latest["batch"]["state"] == "cancelled" and run["cleanup"] == "released"
        assert [event["action"] for event in run["events"]] == ["claim","restored","stopped","released"]
        assert latest["movies"] == [dict(id=run["id"],reason="absent",available=False)]
        assert not kit.pending_path(device).exists() and not list(kit.trial_base().iterdir())
        assert kit.claim(Lease(client,device),None)["idle"]
        print("PASS cancelled inside recording, descendant closed, released once, no movie or repeat",flush=True)


def exercise_vault_receipt(client, device, api, queue, digest, folder, compose, project, owner):
    from unittest.mock import patch
    import windows_kit_runner as kit

    clip = subprocess.check_output(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
        "testsrc2=s=360x180:r=8","-t","1","-an","-c:v","libx264","-bf","0","-movflags",
        "frag_keyframe+empty_moov+default_base_moof","-f","mp4","pipe:1"],timeout=20)
    movie_digest = sha256(clip).hexdigest()

    def check_player(mode):
        subprocess.run(["node","ops/windows_kit_ux.cjs"],check=True,timeout=45,
            env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
            input=json.dumps(dict(url=client.server,key=owner,playback=mode)).encode())

    def recording(root, attempt, lease, lock, expected_build, variant, *, diagnostics):
        assert not diagnostics
        assert variant=="Original"
        lease.send("restored")
        hashes = {"Fixture.dll":expected_build}
        agent = dict(attempt=str(attempt),transport="named-pipe",actions=["ResetFixture","SaveFixture"],exitCode=0)
        info = dict(attempt=str(attempt),agent=agent,hashes=hashes,variant="Original",exitCode=0,
                    outcome="保存失敗  ·  Draft title is empty.",sha256=movie_digest,epoch="2026-01-01T00:00:00Z",
                    firstFrameMs=0,invokeMs=125,observedMs=250,endMs=1000,durationMs=1000)
        return info, clip, hashes

    with (patch.dict(os.environ,LOCALAPPDATA=str(folder)), patch.object(kit,"record",side_effect=recording),
          patch.object(kit.ctypes.windll.user32,"GetDpiForSystem",return_value=96)):
        previous = None
        for scenario in ("match","previous","omitted","altered"):
            batch = api(queue,"POST",dict(count=1,requestId=str(uuid4()),digest=digest,deviceId=device["device"]))
            lease = Lease(client,device)
            job = kit.claim(lease,None)
            send = lease.send
            messages = []
            def dispatch(action, **options):
                nonlocal previous
                reply = send(action,**options)
                if action=="collected":
                    messages.append(options)
                if action=="status" and options.get("windowsKit"):
                    if scenario=="match":
                        previous = reply["recordingReceipt"]
                    elif scenario=="previous":
                        assert previous["run"]!=lease.run
                        reply["recordingReceipt"] = previous
                    elif scenario=="omitted":
                        del reply["recordingReceipt"]
                    else:
                        reply["recordingReceipt"]["sha256"] = "0"*64
                return reply
            with patch.object(lease,"send",side_effect=dispatch):
                try:
                    assert kit.execute(lease,job)=="completed" and scenario=="match"
                except kit.KitReceiptError:
                    assert scenario!="match"
            current = api(queue)["batch"]
            run, = current["runs"]
            assert current["id"]==batch["id"] and run["id"]==lease.run and run["cleanup"]=="released"
            assert run["verdict"]=="reproduced" and not kit.pending_path(device).exists()
            assert not list(kit.trial_base().iterdir())
            if scenario=="match":
                assert messages==[dict(windowsKit=True,recordingDigest=movie_digest)]
                assert run["collection"]=="collected" and current["state"]=="completed"
                assert api(f"{queue}/{batch['id']}/runs/{lease.run}/video")==clip
                meta, = api(queue)["movies"]
                path = f"/attachments/{UUID(project[1:])}-{UUID(meta['file'])}"
                compose("exec","-T","web","mv","--",path,path+".away")
                try:
                    check_player("missing")
                finally:
                    compose("exec","-T","web","mv","--",path+".away",path)
                check_player("restored")
                assert api(queue)["batch"]==current
            else:
                assert not messages and run["collection"]=="missing" and current["state"]=="failed"
            print("PASS Kit device vault receipt",scenario,"with confirmed release",flush=True)


def exercise_variants(client, device, api, base, folder, compose, owner, reader):
    from unittest.mock import patch
    import windows_kit_runner as kit

    def browser(**options):
        subprocess.run(["node","ops/windows_kit_ux.cjs"],check=True,timeout=50,
            env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
            input=json.dumps(dict(url=client.server,key=owner,device=device["device"],**options)).encode())

    def capture(lock, python, script, attempt, *, cwd, env, **options):
        assert env["DG_KIT_VARIANT"]==variant and script==kit.CAPTURE
        code = 73 if variant=="Exit" else 0
        subject = cwd/"experiments/replay-poc/Fixture/bin/Release/net10.0-windows/publish"
        hashes = {file.name:sha256(file.read_bytes()).hexdigest() for file in subject.iterdir()}
        agent = dict(attempt=str(attempt),transport="named-pipe",actions=["ResetFixture","SaveFixture"],exitCode=code)
        info = dict(attempt=str(attempt),agent=agent,hashes=hashes,variant=variant,exitCode=code,
                    outcome=None if code else "保存完了  ·  無題",sha256=sha256(clip).hexdigest(),
                    epoch="2026-01-01T00:00:00Z",firstFrameMs=0,invokeMs=125,observedMs=250,endMs=1000,durationMs=1000)
        (cwd/"steps.json").write_text(json.dumps(info),encoding="utf-8")
        (cwd/"capture.mp4").write_bytes(clip)

    saved = []
    with (patch.dict(os.environ,LOCALAPPDATA=str(folder)),patch.object(kit,"require_desktop"),
          patch.object(kit.ctypes.windll.user32,"GetDpiForSystem",return_value=96),
          patch.object(kit,"run_capture",side_effect=capture) as recorder):
        for version,variant,color in ((2,"Fixed","green"),(3,"Exit","orange")):
            clip = subprocess.check_output(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
                f"color=c={color}:s=360x180:r=8","-t","1","-an","-c:v","libx264","-bf","0","-movflags",
                "frag_keyframe+empty_moov+default_base_moof","-f","mp4","pipe:1"],timeout=20)
            browser(variant=variant,version=version)
            queue = base+f"/{version}/queue"
            batch = api(queue)["batch"]
            assert batch["request"]["count"]==1
            assert Lease(client,device).send("claim",windowsKit=True)["idle"]
            lease = Lease(client,device)
            job = kit.claim(lease,None)
            assert job["batchId"]==batch["id"] and job["version"]["recipe"]["restore"]=="ResetFixture / "+variant
            result = kit.execute(lease,job)
            current = api(queue)
            run, = current["batch"]["runs"]
            movie, = current["movies"]
            assert movie["id"]==run["id"]==lease.run and movie["available"] and movie["stepMs"]==125
            assert run["cleanup"]=="released" and run["collection"]=="collected"
            if variant=="Exit":
                assert (result,run["execution"],run["verdict"])==("failed","failed","inconclusive")
                assert movie["reason"]=="interrupted" and all(e["action"]!="diagnosed" for e in run["events"])
            else:
                assert (result,run["execution"],run["verdict"])==("completed","completed","notReproduced")
                assert movie.get("reason") is None
            assert not kit.pending_path(device).exists() and not list(kit.trial_base().iterdir())
            saved.append((queue,version,variant,f"{queue}/{batch['id']}/runs/{lease.run}/video",clip,current["batch"]))
        assert recorder.call_count==2
    compose("up","-d","--no-deps","--force-recreate","--wait","web")
    for queue,version,variant,url,clip,batch in saved:
        api(url,expect=403,user=reader)
        assert api(url,partial=True,expect=206)==clip[16:48]
        data = api(url)
        assert data==clip
        subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-i","pipe:0","-f","null","-"],
                       input=data,check=True,timeout=10)
        browser(variant=variant,version=version,playback="restored")
        assert api(queue)["batch"]==batch and api(queue)["total"]==1
        print("PASS",variant,"synthetic recording after restart, permission, Range, decode and no rerun",flush=True)


def exercise_claim_loss(client, device, outsider, api, queue, digest, folder):
    from unittest.mock import patch
    from urllib.error import HTTPError
    import windows_kit_runner as kit

    def denied(lease, action, expected):
        try:
            lease.send(action,windowsKit=True)
        except HTTPError as e:
            assert e.code==expected, e.code
        else:
            raise AssertionError("Unexpected lease access")

    with patch.dict(os.environ, LOCALAPPDATA=str(folder)):
        path = kit.pending_path(device)
        assert kit.claim(Lease(client,device),None)["idle"] and not path.exists()
        batch = api(queue,"POST",dict(count=1,requestId=str(uuid4()),digest=digest,deviceId=device["device"]))
        for delivered in (False,True):
            lease = Lease(client, device)
            original = client.send
            def drop(action, msg):
                assert path.is_file() and lease.lease.encode() not in path.read_bytes()
                if delivered:
                    assert original(action,msg)["batchId"]==batch["id"]
                raise TimeoutError()
            with patch.object(client,"send",drop):
                try:
                    kit.claim(lease,None)
                except TimeoutError:
                    pass
                else:
                    raise AssertionError("Lost response accepted")
            assert path.exists()
            kit.reconcile(client,device)
            assert not path.exists()
            foreign = Lease(client, outsider)
            foreign.lease = lease.lease
            denied(foreign,"resolveClaim",403)
            if not delivered:
                assert lease.send("resolveClaim",windowsKit=True)=={"unclaimed":True}
                denied(lease,"claim",409)
                assert api(queue)["batch"]==batch
                print("PASS undelivered claim retired, late claim and foreign device denied",flush=True)
            else:
                after = api(queue)["batch"]
                run, = after["runs"]
                assert after["id"]==batch["id"] and after["state"]=="failed"
                assert run["cleanup"]=="released" and run["verdict"]=="inconclusive"
                assert [e["action"] for e in run["events"]]==["claim","failed","released"]
                print("PASS missing claim response reconciled without duplicate execution",flush=True)


def exercise(compose, folder, stack):
    url, cert, web, api, project, reader, owner = setup_project(compose, folder)
    client = Runner(url.removesuffix("/api/projects"), str(cert))
    if os.getenv("DG_KIT_NATIVE_DIAGNOSTICS")=="1":
        from windows_kit_interactive_test import exercise_native
        try:
            exercise_native(compose,folder,client.server,cert,api,project,owner,reader)
        finally:
            web.close()
        return
    def enroll(name):
        return client.enroll(name, api(project+"/devices/code","POST")["code"])

    other = enroll("Other")
    if PORTABLE:
        if os.getenv("DG_KIT_PAIR_RECOVERY")=="1":
            from windows_kit_enrollment_test import exercise_enrollment_loss
            try:
                exercise_enrollment_loss(compose,client,api,web,project,cert,folder)
            finally:
                web.close()
            return
        from windows_kit_bootstrap_test import install
        api(project+"/devices/starter",expect=403,user=reader)
        subprocess.run(["node","ops/windows_kit_ux.cjs"],check=True,
            env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
            input=json.dumps(dict(url=client.server,key=owner,starter=str(folder/"Start-Demiglace.zip"))).encode())
        if LAYOUT:
            from guest_portable_test import exercise_portable
            try:
                exercise_portable(compose, folder, client.server, cert, api, project, reader)
            finally:
                web.close()
            return
        transport = os.getenv("DG_KIT_TRANSPORT", "native")
        if transport in ("ssh","wsl"):
            from windows_kit_remote import remote_install
            disconnect = os.getenv("DG_KIT_DISCONNECT")=="1"
            if disconnect and os.getenv("DG_INSTALL_ONLY")!="1":
                raise ValueError("Disconnection test is only valid before a replay")
            state, launch = stack.enter_context(remote_install(client.server,cert,api,project,folder,
                                                               local=transport=="wsl",disconnect=disconnect))
        elif transport=="native":
            state, launch = install(client.server, cert, api, project, folder)
        else:
            raise ValueError("Unsupported transport")
        if os.getenv("DG_INSTALL_ONLY")=="1":
            if transport=="native":
                from windows_kit_revocation_test import exercise_revocation
                exercise_revocation(compose,client,api,web,project,reader,owner)
            web.close()
            return
    else:
        state = enroll("Windows Kit")
    issue = api(project+"/issues","POST",dict(fields=dict(title="Kit")))["id"]
    base = project+"/issues/"+issue+"/recipes"
    recipe = api(base+"/fixture?kit=1")
    assert recipe["safeRepeat"] and recipe["capabilities"]=="Windows Kit"
    if os.getenv("DG_KIT_UPLOAD_RECOVERY")=="1":
        assert not PORTABLE
        from windows_kit_upload_test import exercise_upload
        with web:
            exercise_upload(client, state, api, base, folder, compose)
        return
    if os.getenv("DG_KIT_GUEST_VAULT")=="1":
        from guest_vault_test import exercise_vault
        try:
            from unittest.mock import patch
            with patch.dict(os.environ, LOCALAPPDATA=str(folder)):
                exercise_vault(client,state,other,api,base,folder,compose,owner,reader)
        finally:
            web.close()
        return
    if os.getenv("DG_KIT_DIAGNOSTICS_ONLY")=="1":
        assert not PORTABLE
        from windows_kit_diagnostics_test import exercise_diagnostics
        exercise_diagnostics(client,state,other,api,base,folder,compose,owner,reader)
        web.close()
        return
    queue = base+"/1/queue"
    subprocess.run(["node","ops/windows_kit_ux.cjs"],check=True,
        env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
        input=json.dumps(dict(url=client.server,key=owner,device=state["device"])).encode())
    batch = api(queue)["batch"]
    assert batch["request"]["deviceId"]==state["device"] and batch["request"]["count"]==2
    api(queue,"POST",dict(count=1,requestId=str(uuid4()),digest=batch["request"]["digest"]),400)
    assert Lease(client,other).send("claim",windowsKit=True)["idle"]
    if not PORTABLE:
        assert Lease(client,state).send("claim",supportsVariants=True)["idle"]
    print("PASS explicit device and kit-only claims", flush=True)
    if os.getenv("DG_KIT_PREFLIGHT_ONLY")=="1":
        assert not PORTABLE
        exercise_playback_cancel(client,state,api,queue,batch,folder)
        batch = api(queue,"POST",dict(count=1,requestId=str(uuid4()),digest=batch["request"]["digest"],
                                      deviceId=state["device"]))
        exercise_preflight(client,state,api,queue,batch,folder)
        exercise_vault_receipt(client,state,api,queue,batch["request"]["digest"],folder,compose,project,owner)
        exercise_claim_loss(client,other,enroll("Outsider"),api,queue,batch["request"]["digest"],folder)
        exercise_variants(client,state,api,base,folder,compose,owner,reader)
        web.close()
        return
    if PORTABLE and transport=="native" and os.getenv("DG_KIT_LOCKED")=="1":
        import windows_probe
        assert not windows_probe.desktop(), "This test requires an unavailable desktop"
        try:
            launch()
        except subprocess.CalledProcessError as error:
            assert error.returncode==20, error.returncode
        else:
            raise AssertionError("Locked device accepted a job")
        after = api(queue)
        assert after["batch"]==batch and batch["state"]=="waiting" and not batch["runs"]
        assert not after["movies"]
        assert api(queue+"/"+batch["id"]+"/cancel","POST")["state"]=="cancelled"
        web.close()
        print("PASS unavailable desktop preserves queue, no run or recording, cancellation accepted",flush=True)
        return
    if PORTABLE and transport=="native" and os.getenv("DG_KIT_INTERRUPT")=="1":
        import time
        interrupted = launch(interrupt=True)
        deadline = time.monotonic()+45
        while (old:=api(queue)["batch"])["state"]!="blocked":
            assert time.monotonic()<deadline
            time.sleep(1)
        run, = old["runs"]
        assert run["id"].replace("-","")==interrupted and run["execution"]=="expired"
        launch(resume=True)
        old = api(queue)["batch"]
        run, = old["runs"]
        assert old["id"]==batch["id"] and old["state"]=="failed" and run["cleanup"]=="released"
        assert run["execution"]=="expired" and run["verdict"]!="reproduced"
        assert all(e["action"]!="recording" for e in run["events"])
        print("PASS expired trial released without replay or upload",flush=True)
        batch = api(queue,"POST",dict(count=2,requestId=str(uuid4()),digest=batch["request"]["digest"],
                                      deviceId=state["device"]))
    receipts = None
    if PORTABLE:
        receipts = launch()
    else:
        run_kit(client,state,0)
    before = api(queue)
    assert before["batch"]["state"]=="completed"
    assert len(before["movies"])==len(before["batch"]["runs"])==2
    web.close()
    compose("up","-d","--no-deps","--force-recreate","--wait","web")
    for run in before["batch"]["runs"]:
        assert run["verdict"]=="reproduced" and run["cleanup"]=="released"
        assert run["deviceId"]==state["device"] and run["collection"]=="collected"
        video = f"{queue}/{batch['id']}/runs/{run['id']}/video"
        api(video,expect=403,user=reader)
        data = api(video)
        if receipts is not None:
            assert len(receipts)==2 and receipts[run["id"]]==sha256(data).hexdigest()
        assert api(video,partial=True,expect=206)==data[16:48]
        subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-i","pipe:0","-f","null","-"],
                       input=data,check=True,timeout=10)
        print("PASS vault playback", run["id"], sha256(data).hexdigest(), flush=True)
    assert api(queue)["batch"]==before["batch"]
    if os.getenv("DG_KIT_CLAIM_LOSS")=="1":
        exercise_claim_loss(client,other,enroll("Outsider"),api,queue,batch["request"]["digest"],folder)
    web.close()


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    if LAYOUT and (not PORTABLE or not os.getenv("DG_KIT_DISTRIBUTION")
                   or os.getenv("DG_KIT_TRANSPORT", "native") != "native"
                   or any(k in os.environ for k in ("DG_KIT_RELEASE", "DG_KIT_TRUST",
                                                      "DG_KIT_NATIVE_DIAGNOSTICS", "DG_KIT_PAIR_RECOVERY"))):
        raise SystemExit("Portable layout requires a dedicated local test distribution and synthetic signing")
    if os.getenv("DG_KIT_PAIR_RECOVERY")=="1":
        from windows_kit_enrollment_test import require_enrollment_test
        require_enrollment_test()
    if os.getenv("DG_KIT_NATIVE_DIAGNOSTICS")=="1":
        from windows_kit_interactive_test import require_native_test
        require_native_test()
    name = "dgkit"+uuid4().hex
    files = ["-f","compose.yaml","-f","compose.windows-kit.yaml"] if PORTABLE else []
    def compose(*args):
        return subprocess.check_output(["docker","compose","-p",name,*files,*args],
            cwd=Path(__file__).resolve().parents[1], env=dict(os.environ,DEMIGLACE_PORT="0"),
            encoding="utf8").strip()
    with TemporaryDirectory() as scratch:
        if PORTABLE:
            from windows_kit_portable import DIST
            from windows_kit_bootstrap_test import synthetic_release
            starter = DIST.parent/"Start-Demiglace.exe"
            if "DG_KIT_RELEASE" in os.environ or "DG_KIT_TRUST" in os.environ:
                if not (os.getenv("DG_KIT_RELEASE") and os.getenv("DG_KIT_TRUST")):
                    raise SystemExit("Specify both DG_KIT_RELEASE and DG_KIT_TRUST")
                release,trust = Path(os.environ["DG_KIT_RELEASE"]),Path(os.environ["DG_KIT_TRUST"])
            else:
                release,trust = synthetic_release(Path(scratch),DIST,starter)
            for mount,source in [("SOURCE",DIST),("RELEASE",release),("TRUST",trust),("STARTER",starter)]:
                os.environ["DG_KIT_"+mount] = shutil.copyfile(str(source),str(Path(scratch)/mount))
        try:
            compose("up","--build","--wait","--wait-timeout","90")
            with TemporaryDirectory() as tmp, ExitStack() as stack:
                exercise(compose,Path(tmp),stack)
        finally:
            compose("down","-v","--rmi","local")
