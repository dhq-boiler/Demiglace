"""Isolated Linux container, simulated inventory and unreachable loopback routes."""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import secrets
import subprocess as sp
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

from aws_watch_test import POC, stamp, utc, write


def fixture(folder):
    start = utc()-timedelta(minutes=2)
    key = dict(project=str(uuid4()),run=str(uuid4()),id=str(uuid4()),
               scope=dict(provider="Aws",accountRef="demiglace-trial",region="ap-northeast-1",zone="mock"))
    deadline = start+timedelta(minutes=30)
    plan = dict(key=key,sku="t3.medium",purchase="OnDemand",imageId="ami-test",recipeDigest="recipe",
                artifactDigest="app",symbolDigest="symbols",policyDigest="policy",quoteId="quote",
                quoteExpires=stamp(start+timedelta(minutes=10)),deadline=stamp(deadline))
    write(folder/"lease.json",dict(plan=plan,account="mock-account",submitted=stamp(start),
                                   instanceId="i-test",rootDiskId="vol-test",primaryNicId="eni-test"))
    routes = {k:dict(url="https://127.0.0.1:1/"+k,token=secrets.token_hex(32),certificateSha256="0"*64)
              for k in ("admin","webhook")}
    write(folder/"routes.json",routes)
    tags = dict(Project=key["project"].replace("-",""),Run=key["run"].replace("-",""),
                Attempt=key["id"].replace("-",""),Expires=str(int(deadline.timestamp())))
    vm = dict(kind="Vm",id="i-test",state="running",attached=False,
              tags=[dict(key=k,value=v) for k,v in tags.items()])

    def refresh():
        write(folder/"control.json",dict(attempt=key["id"],heartbeat=stamp(utc()),stop=False,cleanupFailed=False))
        write(folder/"scan.json",dict(key=key,account="mock-account",at=stamp(utc()),complete=True,
                                       creationSettled=True,instanceGone=False,resources=[vm]))
    refresh()
    return refresh


def check_inventory_timer(folder):
    refresh = fixture(folder)
    command = ["dotnet",POC/"bin/Release/net10.0/AwsPoc.dll","watch-once",folder]
    def tick():
        sp.run(command,check=True,timeout=10)
        return json.loads((folder/"journal.json").read_text())
    old = tick()
    del old["inventoryBaseline"]
    write(folder/"journal.json",old)
    partial = json.loads((folder/"scan.json").read_text())
    partial.update(complete=False,resources=[])
    write(folder/"scan.json",partial)
    migrated = tick()
    assert migrated["inventoryBaseline"]==migrated["at"] and not migrated["deliveries"]
    assert tick()["inventoryBaseline"]==migrated["inventoryBaseline"]
    time.sleep(.02)
    refresh()
    restored = tick()
    observed = json.loads((folder/"scan.json").read_text())["at"]
    assert datetime.fromisoformat(restored["inventoryBaseline"])==datetime.fromisoformat(observed)
    assert not restored["deliveries"] and restored["decision"]["action"]=="Monitor"
    print("PASS legacy journal, incomplete inventory baseline and fresh recovery",flush=True)


def check_windows_reader(folder):
    fixture(folder)
    command = ["dotnet",POC/"bin/Release/net10.0/AwsPoc.dll","watch-once",folder]
    sp.run(command,check=True,timeout=10)
    journal = folder/"journal.json"
    original = journal.read_bytes()
    with journal.open("rb") as reader:
        with sp.Popen(command) as child:
            try:
                deadline = time.monotonic()+8
                while not (folder/"journal.json.new").exists():
                    assert child.poll() is None and time.monotonic()<deadline
                    time.sleep(.002)
                time.sleep(.04)
                assert reader.read()==original
                reader.close()
                assert child.wait(timeout=5)==0
            finally:
                if child.poll() is None:
                    child.kill()
    assert json.loads(journal.read_text())["at"]!=json.loads(original)["at"]
    print("PASS Windows concurrent journal reader and atomic replacement",flush=True)


def exercise(folder):
    name = "dgsupervisor"+uuid4().hex
    app = POC/"bin/Release/net10.0"
    refresh = fixture(folder)

    def docker(*args):
        return sp.check_output(["docker",*args],text=True,timeout=15,
                               stderr=sp.PIPE if args[0]=="logs" else None).strip()

    def await_ticks(n,timeout=15):
        limit = time.monotonic()+timeout
        while time.monotonic()<limit:
            lines = docker("logs",name).splitlines()
            if lines.count("tick")>=n:
                pid = [line.split()[1] for line in lines if line.startswith("worker ")][-1]
                assert pid.isdigit() and int(pid)>1
                return pid,json.loads((folder/"journal.json").read_text())
            time.sleep(.4)
        raise TimeoutError("Missing monitor cycle")

    try:
        docker("run","--pull=never","--network=none","--read-only","--tmpfs","/tmp",
               "--cap-drop=ALL","--name",name,"-d","-v",f"{app}:/app:ro","-v",f"{folder}:/state",
               "mcr.microsoft.com/dotnet/aspnet:10.0","dotnet","/app/AwsPoc.dll","supervise","/state")
        pid,initial = await_ticks(1)
        assert initial["decision"]["action"]=="Monitor"
        duplicate = sp.run(["docker","exec",name,"dotnet","/app/AwsPoc.dll","supervise","/state"],timeout=8)
        assert duplicate.returncode==2
        docker("exec",name,"sh","-c",'kill -KILL "$1"',"sh",pid)
        second,restored = await_ticks(2)
        assert second!=pid and restored["decision"]["action"]=="Terminate"
        assert restored["lease"]==initial["lease"]
        assert [d["body"]["reason"] for d in restored["deliveries"]]==["monitor-stopped"]
        print("PASS lock, worker death, recovery on same lease, termination decision",flush=True)
        docker("exec",name,"sh","-c",'kill -STOP "$1"',"sh",second)
        limit = time.monotonic()+75
        while docker("inspect","-f","{{.State.Running}}",name)=="true":
            if time.monotonic()>=limit:
                raise TimeoutError("Stalled worker was not detected")
            time.sleep(2)
        assert docker("inspect","-f","{{.State.ExitCode}}",name)=="2"
        assert (folder/"supervisor.active").exists()
        assert docker("logs",name).count("worker ")==2
        print("PASS stalled worker detected and restart limit enforced",flush=True)
        refresh()
        docker("start",name)
        _,after = await_ticks(3)
        assert after["decision"]["action"]=="Terminate" and after["deliveries"]==restored["deliveries"]
        assert not any(after["deliveries"][0][k] for k in ("admin","webhook"))
        print("PASS container restart, pending notices retained and no false closure")
    finally:
        docker("rm","-f",name)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    with TemporaryDirectory() as tmp:
        check_inventory_timer(Path(tmp))
    if os.name=="nt":
        with TemporaryDirectory() as tmp:
            check_windows_reader(Path(tmp))
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp))
