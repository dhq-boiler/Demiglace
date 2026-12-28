"""Run the monitor in a disposable offline container and observe from Windows."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess as sp
from tempfile import TemporaryDirectory
import time
import sys
from contextlib import ExitStack
from uuid import uuid4

from aws_supervisor_test import fixture, POC
from aws_pulse import ENGINES, command, pull, engine_command
from aws_watch_test import utc, stamp

APP = POC/"bin/Release/net10.0"

def exercise(target, tmp, fault):
    name="dgobserver"+uuid4().hex
    image="localhost/"+name+":"+name
    build=tmp/"build"
    build.mkdir()
    for file in ("AwsPoc.dll","AwsPoc.deps.json","AwsPoc.runtimeconfig.json","Contract.dll",
                 "AWSSDK.Core.dll","AWSSDK.EC2.dll","AWSSDK.SecurityToken.dll"):
        shutil.copyfile(APP/file,build/file)
    fixture(build)
    observer=tmp/"external"
    observer.mkdir()
    for file in ("lease.json","routes.json"):
        shutil.copyfile(build/file,observer/file)
    (build/"Dockerfile").write_text(
        "FROM mcr.microsoft.com/dotnet/aspnet:10.0\nCOPY . /fixture/\n"
        'CMD ["sh","-ec","cp /fixture/*.json /tmp/ && exec dotnet /fixture/AwsPoc.dll supervise-receipt /tmp"]\n')
    engine=ENGINES[target]

    def run(*args,timeout=20,**kw):
        return sp.check_output([*engine,*args],timeout=timeout,**kw)

    def observe(code):
        result=sp.run(["dotnet",APP/"AwsPoc.dll","observe-once",observer],timeout=15)
        assert result.returncode==code,(result.returncode,code)
        return json.loads((observer/"observer.json").read_text())

    run("version")
    if target=="ssh":
        source=sp.check_output(["docker","info","--format","{{.ID}}"]).strip()
        destination=run("info","--format","{{.ID}}").strip()
        assert source and destination and source!=destination
        print("PASS distinct Docker engines",flush=True)
    built=created=loaded=False
    try:
        sp.run(["docker","build","--network=none","--pull=false","-t",image,build],check=True,timeout=120)
        built=True
        image_id=sp.check_output(["docker","image","inspect","--format","{{.Id}}",image],text=True).strip().split(":")[1]
        if target!="local":
            archive=tmp/"image.tar"
            sp.run(["docker","save","-o",archive,image],check=True,timeout=120)
            with archive.open("rb") as stream:
                run("load",stdin=stream,timeout=180)
            loaded=True
            if target=="ssh":
                source=json.loads(sp.check_output(["docker","image","inspect",image]))[0]
                dest=json.loads(run("image","inspect",image))[0]
                assert all(source[field]==dest[field] for field in ("Os","Architecture","Config","RootFS"))
                image_id=dest["Id"].removeprefix("sha256:")
                print("PASS SSH image platform, config and layers",flush=True)
        container=run("run","--pull=never","--network=none","--read-only","--tmpfs","/tmp",
            "--user","1654","--cap-drop=ALL","--name",name,"-d",image_id).decode().strip()
        created=True
        cmd=command(target,container)
        for _ in range(20):
            if pull(observer,cmd)=="updated":
                break
            time.sleep(.5)
        else:
            raise RuntimeError("No initial report")
        initial=observe(0)
        assert initial["alarm"] is None and not initial["closed"]
        print("PASS",target,"fresh report accepted",flush=True)

        def wait_for(predicate,seconds):
            deadline=time.monotonic()+seconds
            while time.monotonic()<deadline:
                assert listener.poll() is None
                assert relay.poll() is None or (fault=="relay" and disconnected)
                state=json.loads((observer/"observer.json").read_bytes())
                if predicate(state):
                    return state
                time.sleep(.5)
            raise TimeoutError("Expected observer transition")

        def empty_inventory():
            snapshot=json.loads((build/"scan.json").read_bytes())
            snapshot.update(resources=[],instanceGone=True,at=stamp(utc()))
            control=dict(attempt=snapshot["key"]["id"],heartbeat=snapshot["at"],stop=True,cleanupFailed=False)
            for filename,body in [("control",control),("scan",snapshot)]:
                script=f"cat > /tmp/{filename}.tmp && mv /tmp/{filename}.tmp /tmp/{filename}.json"
                sp.run(engine_command(target,container,script,True),input=json.dumps(body).encode(),
                       check=True,timeout=8)
            return time.monotonic()

        first=empty_inventory() if fault in ("close","lost-ack","no-receipt") else None
        with ExitStack() as stack:
            def start(*args):
                process=stack.enter_context(sp.Popen(args))
                stack.callback(process.kill)
                return process
            listener=start("dotnet",APP/"AwsPoc.dll","observe",observer)
            relay=start(sys.executable,"-B",Path(__file__).with_name("aws_pulse.py"),target,container,observer)
            disconnected=False
            latest=wait_for(lambda state:state["last"]!=initial["last"],48)
            assert latest["alarm"] is None and not latest["closed"]
            print("PASS",target,"periodic report received by independent observer",flush=True)
            if first is not None:
                time.sleep(max(0,first+33-time.monotonic()))
                if fault in ("lost-ack","no-receipt"):
                    relay.kill()
                    relay.wait(timeout=5)
                empty_inventory()
                if fault=="no-receipt":
                    assert run("wait",container,timeout=110).strip()==b"3"
                    incident=json.loads((observer/"observer.json").read_bytes())
                    assert incident["alarm"]["body"]["reason"]=="monitor-unreachable"
                    assert not incident["closed"]
                    attempt=incident["lease"]["plan"]["key"]["id"]
                    veto=sp.run(["dotnet",APP/"AwsPoc.dll","cleanup-check",observer,attempt],timeout=10)
                    assert veto.returncode==5
                    print("PASS missing receipt, supervisor timeout, external alarm and cleanup veto",flush=True)
                    return
                if fault=="lost-ack":
                    for _ in range(45):
                        if pull(observer,cmd)=="closed":
                            break
                        time.sleep(1)
                    else:
                        raise TimeoutError("Missing final pulse")
                    assert listener.wait(timeout=15)==0
                    sp.run(engine_command(target,container,"echo stale > /tmp/pulse.ack"),check=True,timeout=5)
                    time.sleep(1)
                    assert pull(observer,cmd)=="closed"
                    relay=start(sys.executable,"-B",Path(__file__).with_name("aws_pulse.py"),target,container,observer)
                assert listener.wait(timeout=50)==0
                assert relay.wait(timeout=20)==0
                assert run("wait",container,timeout=15).strip()==b"0"
                final=observe(0)
                assert final["closed"] and final["alarm"] is None
                attempt=final["lease"]["plan"]["key"]["id"]
                sp.run(["dotnet",APP/"AwsPoc.dll","cleanup-check",observer,attempt],check=True,timeout=10)
                print("PASS",target,fault,"final report retained and verified after container exit",flush=True)
                return
            previous=(observer/"pulse.json").read_bytes()
            if fault=="relay":
                relay.kill()
                relay.wait(timeout=5)
                disconnected=True
            else:
                run("kill",name)
                assert pull(observer,cmd)=="unreachable"
            started=time.monotonic()
            incident=wait_for(lambda state:state["alarm"] is not None,80)
            if disconnected:
                assert pull(observer,cmd)=="gap"
                print("PASS live monitor, relay stopped, late report rejected",flush=True)
            assert (observer/"pulse.json").read_bytes()==previous
        initial=latest
        assert observe(3)==incident
        assert incident["last"]==initial["last"] and incident["alarm"]["body"]["reason"]=="monitor-unreachable"
        assert not incident["closed"] and not incident["alarm"]["admin"] and not incident["alarm"]["webhook"]
        (observer/"pulse.json").unlink()
        assert observe(3)==incident
        print("PASS",target,"host report lost, old pulse, restart and pending alarm",round(time.monotonic()-started,1),"s")
    finally:
        try:
            if created:
                run("rm","-f",name)
        finally:
            try:
                if loaded:
                    run("image","rm",image if target=="ssh" else image_id,timeout=60)
            finally:
                if built:
                    sp.run(["docker","image","rm",image],check=True,timeout=60)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser=argparse.ArgumentParser()
    parser.add_argument("--target",choices=["local","ssh","wsl"],default="local")
    parser.add_argument("--fault",choices=["monitor","relay","close","lost-ack","no-receipt"],default="monitor")
    options=parser.parse_args()
    with TemporaryDirectory() as folder:
        exercise(options.target,Path(folder),options.fault)
