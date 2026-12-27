"""Private Docker Desktop fixture with the external ledger on host loopback."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4

import dispatch_restore_test as d
from dispatch_witness import Witness, initialize, lookup, ZERO
from handoff_transport_test import certificate


@contextmanager
def serve(folder, port=0):
    with Witness(folder,("127.0.0.1",port)) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join(timeout=5)


def swap(mode):
    assert re.fullmatch("dgdispatch[0-9a-f]{32}",d.source)
    d.compose(d.source,"stop","worker","web")
    d.compose(d.source,"stop","silverhamu")
    assert not d.compose(d.source,"ps","--services","--status","running")
    script = """
import sys,shutil
from pathlib import Path
for name in ("database/demiglace.ndb","vault/rehearsal.head","dispatch_log/accepted.bin"):
    current=Path("/state")/name
    before=Path("/copy")/(current.name+".before")
    after=Path("/copy")/(current.name+".after")
    if sys.argv[1]=="save":
        if current.exists(): shutil.copy2(current,before)
    elif sys.argv[1]=="rollback":
        shutil.copy2(current,after)
        if before.exists(): shutil.copy2(before,current)
        else: current.unlink()
    elif sys.argv[1]=="recover":
        shutil.copy2(after,current)
"""
    mounts=[]
    for volume in ("database","vault","dispatch_log"):
        mounts.extend(["-v",d.source+"_"+volume+":/state/"+volume])
    subprocess.run(["docker","run","--rm","--network=none","--pull=never","--user","1654",
                    *mounts,"-v",d.source+"_copy:/copy","python:3.12-slim-bookworm",
                    "python","-c",script,mode],check=True)
    d.compose(d.source,"up","--no-build","--wait")
    d.connect(d.source)


def local_boundary(root):
    path=root/"race.db"
    initialize(path)
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda value:lookup(path,(ZERO+value*64).encode()),"AB"))
    assert results.count(None)==1 and lookup(path) in results
    assert lookup(path,lookup(path)+ZERO.encode()) is None
    path.unlink()
    try:
        lookup(path)
    except Exception as e:
        import sqlite3
        assert isinstance(e,sqlite3.OperationalError) and not path.exists()
    else:
        raise AssertionError("missing database accepted")
    print("PASS one winner, reused head rejected, no automatic reinitialization",flush=True)


def exercise(root):
    local_boundary(root)
    server=root/"server"
    client=root/"client"
    public=certificate(server,"host.docker.internal")
    (server/"peer.pem").write_bytes(certificate(client,"web"))
    (client/"peer.pem").write_bytes(public)
    database=server/"history.db"
    initialize(database)
    os.environ.update(DG_DISPATCH_CLIENT=str(client),DEMIGLACE_PORT="0",
                      COMPOSE_FILE=os.pathsep.join(("compose.yaml","compose.dispatch-witness.yaml")))
    with serve(server) as port:
        (client/"endpoint").write_text(f"https://host.docker.internal:{port}")
        d.compose(d.source,"up","--build","--wait")
        d.connect(d.source)
        d.owner=d.compose(d.source,"exec","-T","web","dotnet","Demiglace.dll","user","create-admin","test")
        d.project=d.api("",dict(name="Witness test"))["id"]
        d.root="/"+d.project
        d.ledger=d.root+"/cloud/rehearsals"
        assert not d.api(d.ledger)["dispatchBlocked"]
        (client/"peer.pem").write_bytes(certificate(root/"untrusted","host.docker.internal"))
        assert d.api(d.ledger)["dispatchBlocked"]
        (client/"peer.pem").write_bytes(public)
        assert not d.api(d.ledger)["dispatchBlocked"]
        print("PASS wrong server pin freezes dispatch",flush=True)
        for provider in ("azure","gcp"):
            hold,refresh,spare=d.reserve(provider)
            path=d.ledger+"/"+hold["attempt"]
            previous=lookup(database)
            swap("save")
            d.client(provider,hold,refresh,"accepted")
            committed=lookup(database)
            assert committed!=previous and d.api(path)["state"]=="submitted"
            swap("rollback")
            assert d.api(path)==hold and d.api(d.ledger)["dispatchBlocked"]
            d.client(provider,hold,refresh,"refused")
            for action in ("dispatch","submit"):
                d.api(path,dict(action=action,revision=1,refresh=refresh),409)
            d.api(path,dict(action="void",revision=1),409)
            assert lookup(database)==committed and d.api(path)==hold
            swap("recover")
            assert not d.api(d.ledger)["dispatchBlocked"]
            d.client(provider,hold,refresh,"refused")
            d.api(path,dict(action="released",revision=2))
            d.api(path,dict(action="settle",revision=3,actualYen=0))
            print("PASS",provider,"DB, vault and history rollback frozen; matched recovery and no duplicate",flush=True)
    assert d.api(d.ledger)["dispatchBlocked"]
    d.api(d.ledger,dict(attempt=str(uuid4()),quote=spare),409)
    with serve(server,port):
        assert not d.api(d.ledger)["dispatchBlocked"]
        d.api(d.ledger,dict(attempt=str(uuid4()),quote=spare))
    print("PASS outage denied, independent service restarted with persisted state",flush=True)


if __name__=="__main__":
    with TemporaryDirectory() as folder:
        subprocess.run(["docker","run","--rm","--network=none","--pull=never","-v",d.source+"_copy:/copy",
                        "python:3.12-slim-bookworm","chown","1654","/copy"],check=True)
        try:
            exercise(Path(folder))
        finally:
            try:
                d.compose(d.source,"down","-v","--rmi","local")
            finally:
                subprocess.run(["docker","volume","rm",d.source+"_copy"],check=True)

