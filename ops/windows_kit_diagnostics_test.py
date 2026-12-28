"""Queue and play signed diagnostic requests. No real desktop interaction or user recording."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from unittest.mock import patch
from urllib.error import HTTPError
from uuid import uuid4
from zipfile import ZipFile

import guest_fixture as guest
import windows_kit_runner as kit
from visual_studio import Lease
from windows_kit_portable import DIST

# Only the UI, pipe receipt, timing and movie are synthetic. Use the shipped Python,
# real preparation, actual DLL and symbols, and the same post-save checks as the recorder.
SYNTHETIC = """
import json, os, subprocess, guest_recorder, guest_fixture
from hashlib import sha256
def save(folder,timeout,*,attempt,variant,agent,payload):
    assert agent and variant in ("Original","Fixed")
    subject = folder/"subject"
    hashes = guest_recorder.prepare_subject(subject,attempt,variant,payload)
    subprocess.run([os.environ["TEST_PWSH"],"-NoProfile","-NonInteractive","-File",os.environ["TEST_SAVE"],
                    "-Directory",subject,"-Attempt",str(attempt),"-Variant",variant],check=True,timeout=15)
    trace = guest_fixture.observation(subject,attempt,variant)
    video = folder/"capture.mp4"
    color = "orange" if trace else "green"
    subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","color=c="+color+":s=360x180:r=8",
                    "-t","1","-an","-c:v","libx264","-bf","0","-movflags","+faststart",video],check=True,timeout=10)
    receipt = dict(attempt=str(attempt),transport="named-pipe",actions=["ResetFixture","SaveFixture"],exitCode=0)
    info = dict(attempt=str(attempt),variant=variant,agent=receipt,hashes=hashes,exitCode=0,exception=trace,
                sha256=sha256(video.read_bytes()).hexdigest(),epoch="2026-01-01T00:00:00Z",
                firstFrameMs=0,invokeMs=125,observedMs=250,endMs=1000,durationMs=1000,
                outcome="保存失敗  ·  Draft title is empty." if trace else "保存完了  ·  無題")
    (folder/"steps.json").write_text(json.dumps(info),encoding="utf-8")
guest_recorder.record = save
"""


def exercise_diagnostics(client, device, other, api, base, folder, compose, owner, reader):
    payload = folder/"kit-diagnostics"
    payload.mkdir()
    with ZipFile(DIST) as package:
        for filename in ("Fixture.zip","Fixture.pdb"):
            (payload/filename).write_bytes(package.read("artifacts/kit-diagnostics/"+filename))
        for filename in ("aws_recorder.py","guest_fixture.py","windows_kit_runner.py","aws_transfer.py"):
            assert package.read("ops/"+filename)==Path(__file__).with_name(filename).read_bytes()
    guest.check_package(*guest.load(payload))

    def browser(**options):
        subprocess.run(["node","ops/windows_kit_ux.cjs"],check=True,timeout=50,
            env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
            input=json.dumps(dict(url=client.server,key=owner,device=device["device"],**options)).encode())

    capture = kit.run_capture
    def simulate(lock, python, script, attempt, *, cwd, env, **options):
        assert script==kit.DIAGNOSTIC_CAPTURE and env["DG_KIT_VARIANT"]==variant
        assert guest.load(cwd/"diagnostics")==guest.load(payload)
        env.update(TEST_PWSH=shutil.which("pwsh.exe"),TEST_SAVE=str(Path(__file__).with_name("Test-GuestSave.ps1")))
        capture(lock,python,SYNTHETIC+script,attempt,cwd=cwd,env=env,**options)
        movies[str(attempt)] = (cwd/"capture.mp4").read_bytes()

    def rejected_kit_claims():
        for candidate, flags in ((other,dict(windowsKit=True,supportsVariants=True,kitSymbols=guest.SYMBOLS)),
                                 (device,dict(windowsKit=True,supportsVariants=True)),
                                 (device,dict(windowsKit=True,kitSymbols=guest.SYMBOLS)),
                                 (device,dict(windowsKit=True,supportsVariants=True,kitSymbols="0"*64)),
                                 (device,dict(supportsVariants=True,kitSymbols=guest.SYMBOLS))):
            assert Lease(client,candidate).send("claim",**flags)=={"idle":True}
        status = api(queue)
        assert status["batch"]==batch and status["waitingFor"]=="kitSymbols"
        browser(variant=sample,version=version,playback="incompatible")
        print("PASS older, other, unknown-symbol and non-Kit devices leave reservation waiting",flush=True)

    def damaged_pdb():
        pdb = payload/"Fixture.pdb"
        good = pdb.read_bytes()
        def change():
            pdb.write_bytes(good[:-1]+bytes([good[-1]^1]))
        try:
            change()
            try:
                kit.claim(Lease(client,device),None)
            except kit.KitPreflightError as error:
                assert "シンボル" in str(error)
            else:
                raise AssertionError("Modified PDB advertised")
            assert api(queue)["batch"]==batch and not kit.pending_path(device).exists()
            pdb.write_bytes(good)
            lease = Lease(client,device)
            job = kit.claim(lease,None)
            change()
            try:
                kit.execute(lease,job)
            except kit.KitPreflightError as error:
                assert "シンボル" in str(error)
            else:
                raise AssertionError("Replaced PDB accepted")
            failed = api(queue)
            run, = failed["batch"]["runs"]
            assert [e["action"] for e in run["events"]]==["claim","failed","released"]
            assert run["cleanup"]=="released" and not failed["movies"][0]["available"]
            assert not kit.pending_path(device).exists() and not list(kit.trial_base().iterdir())
            desktop.assert_not_called()
            recorder.assert_not_called()
            print("PASS changed PDB before claim and after claim, no recording, release confirmed",flush=True)
        finally:
            pdb.write_bytes(good)

    saved, movies = [], {}
    with (patch.dict(os.environ,LOCALAPPDATA=str(folder)),patch.object(kit,"DIAGNOSTICS",payload),
          patch.object(kit.ctypes.windll.user32,"GetDpiForSystem",return_value=96),
          patch.object(kit,"require_desktop") as desktop, patch.object(kit,"run_capture",side_effect=simulate) as recorder):
        api(base+"/fixture?kit=1&variant=ExitTrace",expect=400)
        for version,variant in enumerate(("Original","Fixed"),1):
            sample = variant+"Trace"
            browser(variant=sample,version=version)
            queue = base+f"/{version}/queue"
            batch = api(queue)["batch"]
            assert api(queue)["waitingFor"]!="kitSymbols"
            rejected_kit_claims()
            if version==1:
                damaged_pdb()
                batch = api(queue,"POST",dict(count=1,requestId=str(uuid4()),digest=batch["request"]["digest"],
                                              deviceId=device["device"]))
                assert api(queue)["waitingFor"]!="kitSymbols"
            lease = Lease(client,device)
            job = kit.claim(lease,None)
            assert job["batchId"]==batch["id"]
            recipe = job["version"]["recipe"]
            assert recipe==api(base+"/fixture?kit=1&variant="+sample)
            assert recipe["environment"]["fixtureHash"]==guest.ARTIFACT
            send = lease.send
            rejected = []
            def dispatch(action,**options):
                if action in ("diagnosed","collected"):
                    if action=="diagnosed":
                        trace = dict(line=4,frames=["Original.Draft.Save"],emptyTitle=True,symbolDigest=guest.SYMBOLS)
                        bad = [dict(options,trace=t) for t in (
                            (None,dict(trace,line=28),dict(trace,symbolDigest="0"*64)) if variant=="Original" else (trace,))]
                    else:
                        bad = [dict(windowsKit=True),dict(windowsKit=True,recordingDigest="0"*64)]
                    for invalid in bad:
                        try:
                            send(action,**invalid)
                        except HTTPError as error:
                            assert error.code==(400 if action=="diagnosed" else 409)
                            rejected.append(action)
                        else:
                            raise AssertionError("Wrong evidence accepted")
                return send(action,**options)
            with patch.object(lease,"send",side_effect=dispatch):
                assert kit.execute(lease,job)=="completed"
            assert rejected==["diagnosed"]*(3 if variant=="Original" else 1)+["collected"]*2
            current = api(queue)
            run, = current["batch"]["runs"]
            assert run["collection"]=="collected" and run["cleanup"]=="released"
            assert not list(kit.trial_base().iterdir()) and not kit.pending_path(device).exists()
            if variant=="Original":
                assert run["verdict"]=="reproduced"
                assert run["trace"]==dict(line=4,frames=["Original.Draft.Save"],emptyTitle=True,symbolDigest=guest.SYMBOLS)
            else:
                assert run["verdict"]=="notReproduced" and run.get("trace") is None
            saved.append((queue,version,sample,current,f"{queue}/{batch['id']}/runs/{lease.run}/video",movies[lease.run]))
            print("PASS signed Kit",sample,"real .NET Save, synthetic video, incorrect evidence refused",flush=True)
        assert recorder.call_count==desktop.call_count==len(movies)==2
        assert len(set(movies.values()))==2
    compose("up","-d","--no-deps","--force-recreate","--wait","web")
    for queue,version,sample,current,url,clip in saved:
        api(url,expect=403,user=reader)
        assert api(url,partial=True,expect=206)==clip[16:48] and api(url)==clip
        browser(variant=sample,version=version,playback="restored")
        after = api(queue)
        assert after["batch"]==current["batch"] and after["total"]==current["total"]
        print("PASS",sample,"restart, movie grant, seek, trial-specific diagnosis and no repetition",flush=True)
