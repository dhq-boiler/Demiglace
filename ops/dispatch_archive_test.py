"""A frozen ledger must not become writable through an encrypted backup and restore."""
import argparse
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import secrets
import tempfile
from uuid import uuid4

import backup
import dispatch_restore_test as d


def test():
    os.environ["DEMIGLACE_PORT"]="0"
    d.compose(d.source,"up","--build","--wait")
    d.connect(d.source)
    d.owner=d.compose(d.source,"exec","-T","web","dotnet","Demiglace.dll","user","create-admin","test")
    d.project=d.api("",dict(name="Archive guard"))["id"]
    d.root="/"+d.project
    issue=d.api(d.root+"/issues",dict(fields=dict(title="Visible after restore")))["id"]
    d.ledger=d.root+"/cloud/rehearsals"
    hold,refresh,_=d.reserve("azure")
    d.client("azure",hold,refresh,"accepted")
    path=d.ledger+"/"+hold["attempt"]
    d.api(path,dict(action="released",revision=2))
    d.api(path,dict(action="settle",revision=3,actualYen=0))
    assert not d.api(d.ledger)["dispatchBlocked"]
    d.compose(d.source,"exec","-T","web","sh","-ec","head -c 64 /dev/zero > /dispatch-log/accepted.bin")
    assert d.api(d.ledger)["dispatchBlocked"]
    with tempfile.TemporaryDirectory() as folder:
        key=secrets.token_bytes(32)
        archive=Path(folder)/"frozen.dgb"
        backup.create(argparse.Namespace(project=d.source,archive=archive),key)
        backup.restore(argparse.Namespace(project=d.target,engine="docker",archive=archive),key)
        override=Path(folder)/"images.yaml"
        override.write_text("services:\n  silverhamu:\n    image: "+d.source+"-silverhamu:latest\n  web:\n    image: "+d.source+"-web:latest\n")
        opts=("-f","compose.yaml","-f",str(override))
        for restart in (False,True):
            if restart:
                d.compose(d.target,*opts,"restart","web")
            d.compose(d.target,*opts,"up","--no-build","--pull","never","--wait","web")
            d.connect(d.target)
            assert d.api(d.root+"/issues/"+issue)["item"]["id"]==issue
            assert d.api(path)["state"]=="settled"
            status=d.api(d.ledger)
            assert status["dispatchBlocked"] and not status["busy"]
            now=datetime.now(timezone.utc)
            month=now.astimezone(timezone(timedelta(hours=9))).date().replace(day=1).isoformat()
            request=d.sample_quote(now,month)
            request["demand"].update(manual="Y",gpu=False)
            for offer in request["offers"]:
                offer.update(seconds=600,upperSeconds=600)
            quote=d.api(d.root+"/cloud/quotes",request)["id"]
            d.api(d.ledger,dict(attempt=str(uuid4()),quote=quote),409)
            assert not d.compose(d.target,"exec","-T","web","ls","-A","/dispatch-log")
            print("PASS readable issue, separate history not copied, mismatch survives restore, restart",restart,flush=True)


if __name__=="__main__":
    try:
        test()
    finally:
        try:
            d.compose(d.target,"down","-v")
        finally:
            d.compose(d.source,"down","-v","--rmi","local")

