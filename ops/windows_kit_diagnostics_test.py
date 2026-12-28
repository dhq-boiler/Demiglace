"""Queue and play signed diagnostic requests. No real desktop interaction or user recording."""
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch
from urllib.error import HTTPError
from uuid import uuid4
from zipfile import ZipFile

import guest_fixture as guest
import windows_kit_runner as kit
from visual_studio import Lease
from windows_kit_portable import DIST

# Only this isolated loopback test supplies a simulated external agent receipt.
OFFSCREEN = """
import json, guest_render
def save(folder,timeout,*,attempt,variant,agent,payload):
    assert agent
    data = guest_render.render(folder,attempt,variant,payload)
    assert data["mode"]=="offscreen"
    receipt = dict(attempt=str(attempt),transport="named-pipe",actions=data["actions"],exitCode=0)
    info = dict(attempt=str(attempt),variant=variant,agent=receipt,hashes=data["hashes"],exitCode=0,
                exception=data["exception"],sha256=data["sha256"],epoch=data["epoch"],firstFrameMs=0,
                invokeMs=data["invoked"],observedMs=data["observed"],endMs=data["durationMs"],
                durationMs=data["durationMs"],outcome=data["outcome"])
    (folder/"steps.json").write_text(json.dumps(info),encoding="utf-8")
import guest_recorder
guest_recorder.record = save
"""


def exercise_diagnostics(client, device, other, api, base, folder, compose, owner, reader):
    payload = folder/"kit-diagnostics"
    payload.mkdir()
    with ZipFile(DIST) as package:
        for filename in ("Fixture.zip","Fixture.pdb"):
            (payload/filename).write_bytes(package.read("artifacts/kit-diagnostics/"+filename))
        for filename in ("aws_recorder.py","guest_fixture.py","guest_render.py","windows_kit_runner.py","aws_transfer.py"):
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
        capture(lock,python,OFFSCREEN+script,attempt,cwd=cwd,env=env,**options)
        movies[str(attempt)] = (cwd/"capture.mp4").read_bytes()
        seeks[str(attempt)] = json.loads((cwd/"subject/layout.json").read_bytes())["times"][1]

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

    saved, movies, seeks = [], {}, {}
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
            print("PASS signed Kit",sample,"offscreen WPF Save and MP4, incorrect evidence refused",flush=True)
        assert recorder.call_count==desktop.call_count==len(movies)==2
        assert len(set(movies.values()))==2
    compose("up","-d","--no-deps","--force-recreate","--wait","web")
    for queue,version,sample,current,url,clip in saved:
        api(url,expect=403,user=reader)
        assert api(url,partial=True,expect=206)==clip[16:48] and api(url)==clip
        movie, = current["movies"]
        assert movie["id"]==current["batch"]["runs"][0]["id"] and 300<=movie["stepMs"]<movie["durationMs"]
        assert movie["stepMs"]==seeks[movie["id"]]
        browser(variant=sample,version=version,playback="restored",stepMs=movie["stepMs"])
        after = api(queue)
        assert after["batch"]==current["batch"] and after["total"]==current["total"]
        print("PASS",sample,"restart, movie grant, seek, trial-specific diagnosis and no repetition",flush=True)
