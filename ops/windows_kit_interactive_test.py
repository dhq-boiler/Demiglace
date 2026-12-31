"""Opt-in local trial using only the signed test kit and its own WPF windows."""
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import urlsplit
from zipfile import ZipFile

import guest_fixture as guest
from windows_kit_bootstrap_test import install
from windows_kit_portable import DIST
from visual_studio import require_desktop


def require_native_test():
    flags = ("DG_INSTALL_ONLY","DG_KIT_LOCKED","DG_KIT_INTERRUPT","DG_KIT_DISCONNECT",
             "DG_KIT_PREFLIGHT_ONLY","DG_KIT_DIAGNOSTICS_ONLY","DG_KIT_CLAIM_LOSS")
    if (os.getenv("DG_KIT_BOOTSTRAP")!="1" or os.getenv("DG_KIT_TRANSPORT")!="native"
            or not os.getenv("DG_KIT_DISTRIBUTION") or any(os.getenv(key)=="1" for key in flags)
            or "DG_KIT_RELEASE" in os.environ or "DG_KIT_TRUST" in os.environ):
        raise ValueError("Use only a native synthetic release in an isolated test")
    require_desktop()
    if ctypes.windll.user32.GetDpiForSystem()!=96 or ctypes.windll.kernel32.GetUserDefaultUILanguage()!=1041:
        raise ValueError("The fixed sample requires Japanese Windows at 96 dpi")
    with ZipFile(DIST) as archive:
        guest.check_package(archive.read("artifacts/kit-diagnostics/Fixture.zip"),
                            archive.read("artifacts/kit-diagnostics/Fixture.pdb"))
        for name in archive.namelist():
            if name.startswith(("ops/","runner/")):
                assert archive.read(name)==(Path(__file__).resolve().parents[1]/name).read_bytes()
    print("PASS native diagnostic sample, symbols and runner match this checkout",flush=True)


def exercise_native(compose,folder,server,cert,api,project,owner,reader):
    assert urlsplit(server).hostname=="127.0.0.1"

    def browser(**options):
        subprocess.run(["node","ops/windows_kit_ux.cjs"],check=True,timeout=50,
            env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
            input=json.dumps(dict(url=server,key=owner,**options)).encode())

    saved = []
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        machine = Path(tmp)
        browser(starter=str(machine/"Start-Demiglace.zip"))
        device,launch = install(server,cert,api,project,machine)
        issue = api(project+"/issues","POST",dict(fields=dict(title="Kit native WPF")))["id"]
        base = project+"/issues/"+issue+"/recipes"
        for version,variant in enumerate(("OriginalTrace","FixedTrace","Exit"),1):
            require_desktop()
            browser(variant=variant,version=version,device=device["device"])
            queue = base+f"/{version}/queue"
            batch = api(queue)["batch"]
            assert batch["request"]["count"]==1 and not batch["runs"]
            receipts = launch(once=True)
            current = api(queue)
            assert current["batch"]["id"]==batch["id"]
            run, = current["batch"]["runs"]
            movie, = current["movies"]
            expected = "failed" if variant=="Exit" else "completed"
            assert run["deviceId"]==device["device"] and run["execution"]==current["batch"]["state"]==expected
            assert run["cleanup"]=="released" and run["collection"]=="collected"
            assert run["id"]==movie["id"] and movie["available"]
            assert movie.get("reason")==("interrupted" if variant=="Exit" else None)
            assert 0<movie["stepMs"]<movie["durationMs"]
            if variant=="OriginalTrace":
                assert run["verdict"]=="reproduced"
                assert run["trace"]==dict(line=4,frames=["Original.Draft.Save"],emptyTitle=True,symbolDigest=guest.SYMBOLS)
            elif variant=="FixedTrace":
                assert run["verdict"]=="notReproduced" and run.get("trace") is None
            else:
                assert run["verdict"]=="inconclusive" and run.get("trace") is None
                assert all(event["action"]!="diagnosed" for event in run["events"])
            url = f"{queue}/{batch['id']}/runs/{run['id']}/video"
            clip = api(url)
            assert receipts=={run["id"]:sha256(clip).hexdigest()}
            saved.append((queue,version,variant,current,url,clip))
            print("PASS",variant,"native UI Automation, recorded, received and released",flush=True)

        require_desktop()
        browser(variant="Original",version=4,device=device["device"])
        stop_queue = base+"/4/queue"
        pending = api(stop_queue)["batch"]
        assert pending["request"]["count"]==2 and not pending["runs"]
        def cancel():
            assert api(stop_queue+"/"+pending["id"]+"/cancel","POST")["state"]=="stopping"
        attempt = launch(once=True,cancel=cancel)
        stopped = api(stop_queue)
        run, = stopped["batch"]["runs"]
        assert run["id"].replace("-","")==attempt and stopped["batch"]["id"]==pending["id"]
        assert stopped["batch"]["state"]=="cancelled" and run["cleanup"]=="released"
        assert [event["action"] for event in run["events"]]==["claim","restored","stopped","released"]
        assert stopped["movies"]==[dict(id=run["id"],reason="absent",available=False)]
    assert not machine.exists()
    assert len({item[-1] for item in saved})==3
    print("PASS removed trial workspaces, installed kit and test registration files",flush=True)
    compose("up","-d","--no-deps","--force-recreate","--wait","web")
    for queue,version,variant,current,url,clip in saved:
        run, = current["batch"]["runs"]
        movie, = current["movies"]
        api(url,expect=403,user=reader)
        assert api(url,partial=True,expect=206)==clip[16:48] and api(url)==clip
        subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-i","pipe:0","-f","null","-"],
                       input=clip,check=True,timeout=10)
        browser(variant=variant,version=version,device=device["device"],playback="restored",stepMs=movie["stepMs"])
        after = api(queue)
        assert after["batch"]==current["batch"] and after["total"]==current["total"]
        print("PASS",variant,"vault after removal and restart, permissions, Range, playback, no rerun",flush=True)
    after = api(stop_queue)
    assert after["batch"]==stopped["batch"] and after["movies"]==stopped["movies"]
    print("PASS cancellation retained across restart without a second run or incomplete video",flush=True)
    if os.getenv("DG_KIT_KEEP_SAMPLES")=="1":
        out = Path(tempfile.mkdtemp(prefix="54-wgc-",dir=Path(__file__).resolve().parents[1]/"artifacts"))
        for _,_,variant,current,_,clip in saved:
            run, = current["batch"]["runs"]
            movie, = current["movies"]
            info = dict(variant=variant,trial=run["id"],verdict=run["verdict"],trace=run.get("trace"),
                        execution=run["execution"],recordingReason=movie.get("reason"),cleanup=run["cleanup"],
                        stepMs=movie["stepMs"],durationMs=movie["durationMs"],sha256=sha256(clip).hexdigest())
            (out/(variant+".mp4")).write_bytes(clip)
            (out/(variant+".json")).write_text(json.dumps(info,indent=2),encoding="utf-8")
        print("Saved checked synthetic clips under",out.name,flush=True)
