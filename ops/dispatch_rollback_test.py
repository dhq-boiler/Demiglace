"""Exercise isolated DB rollback, paired DB/vault rollback, and independent log faults."""
import json
import os
from pathlib import Path
import re
import subprocess
from uuid import uuid4

import dispatch_restore_test as d


def database(mode):
    assert re.fullmatch("dgdispatch[0-9a-f]{32}", d.source)
    d.compose(d.source, "stop", "worker","web")
    d.compose(d.source, "stop", "silverhamu")
    assert not d.compose(d.source, "ps", "--services", "--status", "running")
    program = {
        "save":"cp -p demiglace.ndb /copy/before",
        "rollback":"cp -p demiglace.ndb /copy/after && cp -p /copy/before demiglace.ndb",
        "recover":"cp -p /copy/after demiglace.ndb",
    }[mode]
    subprocess.run(["docker","run","--rm","--network=none","--pull=never",
                    "-v",d.source+"_database:/db","-v",d.source+"_copy:/copy",
                    "-w","/db","python:3.12-slim-bookworm","sh","-ec",program],check=True)
    d.compose(d.source,"up","--no-build","--pull","never","--wait")
    d.connect(d.source)


def test():
    os.environ["DEMIGLACE_PORT"]="0"
    d.compose(d.source,"up","--build","--wait")
    d.connect(d.source)
    d.owner=d.compose(d.source,"exec","-T","web","dotnet","Demiglace.dll","user","create-admin","test")
    d.project=d.api("",dict(name="Rollback"))["id"]
    d.root="/"+d.project
    d.ledger=d.root+"/cloud/rehearsals"
    def vault(script):
        d.compose(d.source,"exec","-T","web","sh","-ec","cd /vault && "+script)

    def journal(script):
        return d.compose(d.source,"exec","-T","web","sh","-ec","cd /dispatch-log && "+script)

    for provider in ("azure","gcp"):
        hold,fresh,spare=d.reserve(provider)
        path=d.ledger+"/"+hold["attempt"]
        vault("if test -f rehearsal.head; then cp rehearsal.head before; fi")
        database("save")
        assert not d.api(d.ledger)["dispatchBlocked"]
        d.client(provider,hold,fresh,"accepted")
        assert d.api(path)["state"]=="submitted"
        database("rollback")
        assert d.api(path)==hold
        assert d.api(d.ledger)["dispatchBlocked"]
        d.client(provider,hold,fresh,"refused")
        for action in ("submit","dispatch"):
            d.api(path,dict(action=action,revision=1,refresh=fresh),409)
        d.api(path,dict(action="void",revision=1),409)
        d.api(d.ledger,dict(attempt=str(uuid4()),quote=spare),409)
        assert d.api(path)==hold and d.api(d.ledger)["balance"]["reserved"]==hold["heldYen"]
        if provider=="azure":
            env=dict(os.environ)
            env.setdefault("NODE_PATH",str(Path("artifacts/ui/node_modules").resolve()))
            subprocess.run(["node","ops/trial_monitor_ux.cjs"],env=env,check=True,timeout=25,
                           input=json.dumps(dict(url=f"https://127.0.0.1:{d.port}",owner=d.owner,rollback=True)),text=True)
        print("PASS",provider,"direct DB rollback retains hold, refuses send, void and reserve",flush=True)
        vault("mv rehearsal.head after; if test -f before; then mv before rehearsal.head; fi")
        try:
            assert d.api(path)==hold
            assert d.api(d.ledger)["dispatchBlocked"]
            d.client(provider,hold,fresh,"refused")
            for action in ("submit","dispatch"):
                d.api(path,dict(action=action,revision=1,refresh=fresh),409)
            d.api(path,dict(action="void",revision=1),409)
            assert d.api(path)==hold and d.api(d.ledger)["balance"]["reserved"]==hold["heldYen"]
            assert int(journal("wc -c < accepted.bin"))==(64 if provider=="azure" else 128)
            print("PASS",provider,"paired DB and vault rollback denied with independent history intact",flush=True)
        finally:
            vault("mv after rehearsal.head")
        database("recover")
        assert not d.api(d.ledger)["dispatchBlocked"]
        d.client(provider,hold,fresh,"refused")
        d.api(path,dict(action="released",revision=2))
        d.api(path,dict(action="settle",revision=3,actualYen=0))
        print("PASS",provider,"consistent DB restores settlement but does not permit retry",flush=True)

    journal("mv accepted.bin saved")
    try:
        for fault in ("missing","empty","old","tampered","extra"):
            if fault=="empty":
                journal(": > accepted.bin")
            if fault=="old":
                journal("head -c 64 saved > accepted.bin")
            if fault=="tampered":
                journal("head -c 64 /dev/zero > accepted.bin; tail -c 64 saved >> accepted.bin")
            if fault=="extra":
                journal("cat saved saved > accepted.bin")
            assert d.api(d.ledger)["dispatchBlocked"] and not d.api(d.ledger)["busy"]
            d.api(d.ledger,dict(attempt=str(uuid4()),quote=spare),409)
            print("PASS free slot refuses reservation with",fault,"independent history",flush=True)
    finally:
        journal("mv saved accepted.bin")
    assert not d.api(d.ledger)["dispatchBlocked"]
    vault("mv rehearsal.head rehearsal.saved")
    try:
        for fault in ("missing","truncated","different"):
            if fault=="truncated":
                vault("printf short > rehearsal.head")
            if fault=="different":
                vault("head -c 32 /dev/zero > rehearsal.head")
            assert d.api(d.ledger)["dispatchBlocked"] and not d.api(d.ledger)["busy"]
            d.api(d.ledger,dict(attempt=str(uuid4()),quote=spare),409)
            print("PASS free slot refuses new reservation with",fault,"witness",flush=True)
    finally:
        vault("mv rehearsal.saved rehearsal.head")
    assert not d.api(d.ledger)["dispatchBlocked"]
    d.api(d.ledger,dict(attempt=str(uuid4()),quote=spare))


if __name__=="__main__":
    subprocess.run(["docker","volume","create",d.source+"_copy"],check=True)
    try:
        test()
    finally:
        try:
            d.compose(d.source,"down","-v","--rmi","local")
        finally:
            subprocess.run(["docker","volume","rm",d.source+"_copy"],check=True)

