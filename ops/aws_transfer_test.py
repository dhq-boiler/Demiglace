"""Isolated Docker/SilverHamu and disposable Windows guest simulation."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID,uuid4
import ctypes
import hashlib
import json
import os
import argparse
import subprocess as sp

from cryptography.hazmat.primitives import hashes
import requests

from aws_guest_test import Binding,issue,serve
from aws_recorder import ROOT,FILES,SUBJECT,record
from aws_transfer import fetch,validate,collect


def setup_project(compose,folder):
    url = "https://"+compose("port","silverhamu","8443")+"/api/projects"
    cert = folder/"server.pem"
    cert.write_text(compose("exec","-T","web","cat","/vault/server.pem")+"\n",encoding="ascii")
    web = requests.Session()
    web.trust_env = False
    web.verify = str(cert)
    owner,reader = [compose("exec","-T","web","dotnet","Demiglace.dll","user","create-admin" if name=="owner" else "create",name)
                    for name in ("owner","reader")]

    def api(path,method="GET",body=None,expect=200,user=owner,partial=False):
        headers = {"Authorization":"Bearer "+user}
        if partial:
            headers["Range"] = "bytes=16-47"
        r = web.request(method,url+path,json=body,headers=headers,allow_redirects=False,timeout=10)
        if r.status_code!=expect:
            raise RuntimeError((method,path,r.status_code,expect))
        if expect in (200,206):
            return r.content if path.endswith("/video") else r.json()

    project = "/"+api("","POST",dict(name="録画の回収試験"))["id"]
    own = next(iter(api(project+"/members")["members"].values()))
    api(project+"/members/owner","PUT",dict(roles=own["roles"],sensitive=["video"],revision=1),204)
    api(project+"/members/reader","PUT",dict(roles=["read"],sensitive=[],revision=2),204)
    api(project+"/accept?revision=3","POST",{},204,user=reader)
    return url, cert, web, api, project, reader, owner


def exercise(compose,folder,store=None,*,inbox=None,session_fixture=False,restart=False,session_dpi=None,
             guest_package=None,headless=False):
    url, cert, web, api, project, reader, owner = setup_project(compose, folder)
    if guest_package:
        import guest_fixture
        package = guest_fixture.load(guest_package)
        digests = guest_fixture.FILES.copy()
    else:
        digests = {name:hashlib.sha256((SUBJECT/name).read_bytes()).hexdigest() for name in FILES}
    receipts = []

    session=session_fixture or inbox is not None
    def run(variant):
        issue_id = api(project+"/issues","POST",dict(fields=dict(title="録画 "+variant)))["id"]
        base = project+"/issues/"+issue_id+"/recipes"
        recipe = api(base+"/fixture")
        recipe.update(restore="ResetFixture / "+variant,capabilities="WPF DesktopHelper WGC",timeoutSeconds=60)
        env = recipe["environment"]
        env.update(buildHash=digests["Fixture.dll"],fixtureHash=hashlib.sha256(variant.encode()).hexdigest(),
                   configuration="Release",window="Demiglace  /  Replay",machine="local guest simulation",
                   tools=".NET 10 DesktopHelper WGC",dpi=ctypes.windll.user32.GetDpiForSystem())
        if guest_package:
            env["fixtureHash"] = guest_fixture.ARTIFACT
            env["machine"] = "synthetic video and agent, real .NET Save" if headless else "local guest diagnostics"
        if session:
            recipe["timeoutSeconds"]=600
            if session_dpi is not None:
                env["dpi"]=session_dpi
            env["machine"]="synthetic session receipt" if session_fixture else "Session 0 lab import"
        recipe["steps"][0].update(expected="保存完了  ·  無題",symptom="保存失敗  ·  Draft title is empty.")
        api(base+"/draft","PUT",dict(generation=0,recipe=recipe))
        version = api(base+"/publish","POST",dict(generation=1))
        queue = base+"/1/queue"
        batch = api(queue,"POST",dict(count=1,requestId=str(uuid4()),digest=version["digest"]))["id"]
        lease = str(uuid4())
        attempt = UUID(int=0)

        def send(action,n=0,expect=200,**kw):
            if action=="diagnosed" and guest_package and variant=="Original" and expect==200:
                trace = kw["trace"]
                events = send("status")["run"]["events"]
                assert len(events)==n or (len(events)>n and events[n]["action"]=="diagnosed")
                # Replays must match the stored receipt before the trace can be validated again.
                refusal = 409 if len(events)>n else 400
                for wrong in (None,dict(trace,line=5),dict(trace,symbolDigest="0"*64)):
                    send(action,n,refusal,**dict(kw,trace=wrong))
                print("PASS invalid diagnostic trace refused",refusal,flush=True)
            body = dict(lease=lease,run=str(attempt),action=action,sequence=n,**kw)
            lines = compose("exec","-T","web","dotnet","Demiglace.dll","dispatch",
                            stdin=json.dumps(body)).splitlines()
            if int(lines[0])!=expect:
                raise RuntimeError((action,lines[0],expect))
            if expect==200:
                reply = json.loads(lines[1])
                assert reply["batchId"]==batch
                return reply

        job = send("claim")
        assert job["version"]["digest"]==version["digest"]
        attempt = UUID(job["run"]["id"])
        video = f"{queue}/{batch}/runs/{attempt}/video"

        def verify_stored(movie,digest):
            assert send("status")["recordingStored"]
            meta, = api(queue)["movies"]
            assert meta["available"] and meta["id"]==str(attempt)
            assert all(meta[k]==movie[k] for k in ("durationMs","stepMs","reason"))
            stored = api(video)
            assert hashlib.sha256(stored).hexdigest()==digest
            return stored

        if session:
            import session_vault
            source=inbox
            if session_fixture:
                from aws_session_test import complete, deliver, retain
                source=folder/"synthetic"
                source.mkdir()
                with TemporaryDirectory() as temp:
                    root=Path(temp)
                    if store:
                        from session_evidence_test import fixture
                        fixture(root,attempt)
                    else:
                        record(root,35,attempt=attempt,variant=variant,agent=True,queue_limit=True)
                        steps=root/"steps.json"
                        info=json.loads(steps.read_bytes())
                        info["desktopDpi"]=ctypes.windll.user32.GetDpiForSystem()
                        raw=json.dumps(info["agent"]).encode()
                        (root/"agent.json").write_bytes(raw)
                        info["sessions"]=dict(controller=0,desktop=2,attempt=str(attempt),
                            receipt=hashlib.sha256(raw).hexdigest().upper())
                        steps.write_text(json.dumps(info),encoding="utf8")
                    archive,checksum=retain(root,attempt,folder/"device")
                    complete(archive,attempt,checksum)
                    deliver(archive,attempt,checksum,source)
            archive,checksum=session_vault.wait_for_archive(source,attempt,send)
            if session_fixture:
                for wrong,identifier,conditions in [("0"*64,attempt,env),(checksum,uuid4(),env),
                                                    (checksum,attempt,dict(env,dpi=env["dpi"]+1))]:
                    try:
                        session_vault.transfer(archive,wrong,identifier,digests,conditions,send,verify_stored)
                    except ValueError:
                        placeholder,=api(queue)["movies"]
                        assert not placeholder["available"] and placeholder["reason"]=="pending"
                        assert send("status")["run"]["phase"]=="preparing"
                    else:
                        raise AssertionError("Mismatched ZIP accepted")
                print("PASS unrelated attempt, changed digest and different DPI refused before dispatch",flush=True)
            if store:
                from session_s3 import SessionArchive
                from aws_s3_restart_test import exercise_restart
                remote=SessionArchive(*store,attempt)
                for _ in range(2):
                    assert remote.stage(archive,checksum,digests)==checksum
                info,clip,_=remote.recover(checksum,variant,digests)
                journal=folder/f"{attempt}.json"
                try:
                    remote.commit(checksum,variant,digests,send,dict(env,dpi=env["dpi"]+1),verify_stored,journal)
                except ValueError as error:
                    assert str(error)=="Session recording environment mismatch"
                    assert send("status")["run"]["phase"]=="preparing"
                else:
                    raise AssertionError("Unexpected session DPI accepted")
                send("restored",1)
                release=exercise_restart(store,journal,attempt,lease,checksum,variant,digests,env,
                                         send,verify_stored,"recording",session_zip=True)
                events=send("status")["run"]["events"]
                assert [e["sequence"] for e in events]==list(range(release))
                assert sum(e["action"]=="recording" for e in events)==1
                assert store[0].list_objects_v2(Bucket=store[1])["KeyCount"]==0
                assert not root.exists()
                checked = remote.verify_playback(journal,verify_stored,digest=checksum,variant=variant,
                                                 hashes=digests,environment=env,info=info)
                assert checked["decoded"]==info["decoded"] and checked["sha256"]==info["sha256"]
                result=send("released",release)
                print("PASS session ZIP replayed once across two controller exits, bucket empty",flush=True)
            else:
                result,info,clip=session_vault.transfer(archive,checksum,attempt,digests,env,send,verify_stored)
            assert result["state"]=="completed" and result["run"]["verdict"]=="reproduced"
            assert result["run"]["cleanup"]=="released"
            receipts.append((video,queue,info["sha256"],info["invokeMs"],clip[16:48]))
            print("PASS ZIP to vault",env["machine"],attempt,flush=True)
            return
        with TemporaryDirectory() as guest, requests.Session() as client:
            root = Path(guest)
            ca = issue(root,"ca")
            issue(root,"guest",ca)
            issue(root,"other",ca)
            controller,_ = issue(root,"controller",ca)
            client.trust_env = False
            client.verify = str(root/"ca")
            client.cert = (str(root/"controller"),str(root/"controller.key"))
            binding = Binding(attempt,datetime.now(timezone.utc)+timedelta(minutes=2),
                              controller.fingerprint(hashes.SHA256()).hex(),root,variant if guest_package else None)
            errors = []
            receipts_s3 = []
            if store:
                from aws_s3 import Evidence
                transfer = Evidence(*store,attempt)
            def capture(folder,timeout,*,payload=None):
                try:
                    if headless:
                        from guest_fixture_test import headless as save_sample
                        save_sample(folder,attempt,variant,payload)
                    elif guest_package:
                        record(folder,timeout,attempt=attempt,variant=variant,agent=True,payload=payload)
                    else:
                        record(folder,timeout,attempt=attempt,variant=variant,agent=True)
                    if store:
                        receipts_s3.append(transfer.stage(folder,variant,digests))
                        for name in ("capture.mp4","steps.json"):
                            (folder/name).unlink()
                except Exception as exc:
                    errors.append(exc)
                    raise
            with serve(binding,capture) as replay:
                endpoint = replay.rsplit("/attempts/",1)[0]
                evidence = replay.removesuffix("replay")+"evidence/"
                assert client.get(evidence+"capture.mp4",timeout=5).status_code==404
                if guest_package:
                    body = guest_fixture.envelope(attempt,variant,*package)
                    def submit(data):
                        return client.post(replay,data=data,headers={"Content-Type":guest_fixture.MIME},
                                           timeout=20,allow_redirects=False)
                    for bad in (b"",uuid4().bytes+body[16:],body[:-1],body[:-1]+bytes([body[-1]^1]),
                                guest_fixture.envelope(attempt,"Exit" if variant!="Exit" else "Fixed",*package)):
                        assert submit(bad).status_code==400
                        assert not (root/str(attempt)).exists()
                    response = submit(body)
                    assert submit(body).status_code==409
                    print("PASS mTLS pinned binary and PDB, trial and variant binding, no duplicate launch",variant,flush=True)
                else:
                    response = client.post(replay,timeout=20,allow_redirects=False)
                if errors:
                    raise errors[0]
                assert response.status_code==204,response.status_code
                other = (str(root/"other"),str(root/"other.key"))
                assert client.get(evidence+"capture.mp4",cert=other,timeout=5).status_code==403
                assert client.get(evidence+"guest.key",timeout=5).status_code==404
                assert client.get(evidence.replace(str(attempt),str(uuid4()))+"steps.json",timeout=5).status_code==404
                if store:
                    assert client.get(evidence+"capture.mp4",timeout=5).status_code==404
                    digest, = receipts_s3
                    info,clip,_ = transfer.recover(digest,variant,digests)
                else:
                    info,clip = fetch(client,endpoint,attempt)
            for bad,data in [(dict(info,attempt=str(uuid4())),clip),(info,clip[:-1]),
                             (dict(info,invokeMs=info["durationMs"]),clip)]:
                try:
                    validate(bad,data,attempt,variant,digests)
                except ValueError:
                    continue
                raise AssertionError("Invalid transfer accepted")
            rejected = []
            def simulated_send(action,*args,**kwargs):
                rejected.append(action)
            def unavailable(*_):
                raise ValueError("unavailable")
            try:
                collect(simulated_send,info,clip,attempt,variant,digests,env,unavailable)
            except ValueError as exc:
                assert str(exc)=="unavailable" and rejected[-1]=="recording"
            else:
                raise AssertionError("Unverified evidence was accepted")
            send("restored",1)
            def verify(movie,digest):
                if "data" in movie:
                    number = 2 if variant=="Exit" else 4
                    send("recording",number,movie=movie)
                    send("recording",number,409,movie=dict(movie,stepMs=0))
                return verify_stored(movie,digest)
            if store:
                journal=folder/f"{attempt}.json"
                boundary={"Original":"recording","Fixed":"collected","Exit":"failed"}[variant]
                if restart:
                    from aws_s3_restart_test import exercise_restart
                    release=exercise_restart(store,journal,attempt,lease,digest,variant,digests,env,send,verify,boundary)
                else:
                    def lose_reply(action,*args,**kwargs):
                        reply=send(action,*args,**kwargs)
                        if action==boundary:
                            raise TimeoutError(boundary)
                        return reply
                    try:
                        transfer.commit(digest,variant,digests,lose_reply,env,verify,journal)
                    except TimeoutError as exc:
                        assert exc.args==(boundary,)
                    else:
                        raise AssertionError("Missing interruption")
                    assert not journal.exists() and send("status")["recordingStored"]
                    pending=json.loads(journal.with_name(journal.name+".pending").read_bytes())
                    assert pending["digest"]==digest
                    restarted=Evidence(*store,attempt)
                    release=restarted.commit(pending["digest"],variant,digests,send,env,verify,journal)
                events=send("status")["run"]["events"]
                assert [e["sequence"] for e in events]==list(range(release))
                assert sum(e["action"]=="recording" for e in events)==1
                print("PASS recovered lost",boundary,"reply without duplicate events",flush=True)
            else:
                release = collect(send,info,clip,attempt,variant,digests,env,verify)
        assert not root.exists()
        if store:
            checked = transfer.verify_playback(journal,verify_stored,digest=digest,variant=variant,
                                               hashes=digests,environment=env,info=info)
            assert checked["decoded"]>0 and checked["sha256"]==info["sha256"]
        result = send("released",release)
        verdict = dict(Original="reproduced",Fixed="notReproduced",Exit="inconclusive")[variant]
        assert result["run"]["verdict"]==verdict and result["run"]["cleanup"]=="released"
        assert result["state"]==("failed" if variant=="Exit" else "completed")
        if guest_package:
            if variant=="Original":
                assert result["run"]["trace"]==dict(line=4,frames=["Original.Draft.Save"],emptyTitle=True,
                                                   symbolDigest=guest_fixture.SYMBOLS)
            else:
                assert result["run"].get("trace") is None
        receipts.append((video,queue,info["sha256"],info["invokeMs"],clip[16:48]))
        print("PASS",variant,verdict,"verified, guest removed",flush=True)

    variants = ("Original",) if session else ("Fixed","Original") if headless else ("Original","Fixed","Exit")
    for variant in variants:
        run(variant)
    web.close()
    compose("up","-d","--no-deps","--force-recreate","--wait","web")
    for video,queue,digest,step,sample in receipts:
        before = api(queue)
        assert before["total"]==1 and before["movies"][0]["stepMs"]==step
        api(video,expect=403,user=reader)
        assert api(video,partial=True,expect=206)==sample
        data = api(video)
        assert hashlib.sha256(data).hexdigest()==digest
        sp.run(["ffmpeg","-nostdin","-v","error","-xerror","-i","pipe:0","-f","null","-"],
               input=data,check=True,timeout=10)
        assert api(queue)["batch"]==before["batch"]
    print("PASS post-removal playback, access denial, Range, decode and no re-execution",flush=True)
    if session or headless:
        mode = "guest-trace" if headless else "session-vault"
        sp.run(["node","ops/flow_playback.cjs",url.removesuffix("/api/projects"),cert,mode],
               input=owner.encode(),check=True,timeout=45,
               env=dict(os.environ,NODE_PATH=str(ROOT.parent/"artifacts/ui/node_modules")))
    web.close()


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--mock-s3-restart",action="store_true")
    mode.add_argument("--mock-s3",action="store_true")
    mode.add_argument("--session-inbox",type=Path)
    mode.add_argument("--session-s3-fixture",action="store_true")
    mode.add_argument("--guest-s3-fixture",type=Path,help="Use packaged .NET Save with synthetic video and mock S3 restarts")
    mode.add_argument("--session-fixture",action="store_true")
    mode.add_argument("--guest-diagnostics",type=Path,help="Run the packaged .NET Save method with synthetic video")
    mode.add_argument("--guest-desktop",type=Path,help="Record the packaged WPF fixture on the interactive desktop")
    parser.add_argument("--session-dpi",type=int)
    options = parser.parse_args()
    if options.session_dpi is not None and (not options.session_inbox or not 48<=options.session_dpi<=960):
        parser.error("Use the target desktop DPI with --session-inbox")
    if options.guest_desktop:
        import sys
        sys.path.insert(0,str(ROOT.parent/"runner"))
        from visual_studio import require_desktop
        require_desktop()
    prepared = (options.session_inbox or options.session_s3_fixture or options.guest_s3_fixture or
                options.guest_diagnostics or options.guest_desktop)
    for action,project in ([] if prepared else [("publish","replay-poc/Fixture"),("build","aws-agent")]):
        sp.run(["dotnet",action,ROOT/project,"-c","Release","-p:NuGetAudit=false","-v:q"],check=True)
    project="dgtransfer"+uuid4().hex
    def compose(*args,stdin=None):
        return sp.check_output(["docker","compose","-p",project,*args],cwd=ROOT.parent,input=stdin,
                               encoding="utf8",env=dict(os.environ,DEMIGLACE_PORT="0")).strip()
    try:
        compose("up","--build","--wait","--wait-timeout","90")
        with TemporaryDirectory() as tmp:
            if options.mock_s3 or options.mock_s3_restart or options.session_s3_fixture or options.guest_s3_fixture:
                from aws_s3_mock import bucket
                with bucket() as store:
                    exercise(compose,Path(tmp),store,restart=options.mock_s3_restart or bool(options.guest_s3_fixture),
                             session_fixture=options.session_s3_fixture,session_dpi=96 if options.session_s3_fixture else None,
                             guest_package=options.guest_s3_fixture,headless=bool(options.guest_s3_fixture))
                print("PASS empty mock S3 bucket removed")
            else:
                exercise(compose,Path(tmp),inbox=options.session_inbox,session_fixture=options.session_fixture,
                         session_dpi=options.session_dpi,guest_package=options.guest_diagnostics or options.guest_desktop,
                         headless=options.guest_diagnostics is not None)
    finally:
        compose("down","-v","--rmi","local")
