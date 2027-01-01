"""Run the real rehearsal client against two disposable local stacks."""
import argparse
import base64
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from uuid import uuid4

import backup
from handoff_supervisor import private_store, interrupt, recover
from cloud_quote_test import sample_launch_checks, sample_quote

source = "dgdispatch"+uuid4().hex
target = source+"restore"


def compose(name, *args):
    return subprocess.check_output(["docker", "compose", "-p", name, *args],
                                   cwd=backup.ROOT, text=True).strip()


def connect(name):
    global port, tls, pin
    port = int(compose(name,"port","silverhamu","8443").rsplit(":",1)[1])
    pem = compose(name,"exec","-T","web","cat","/vault/server.pem")
    tls = ssl.create_default_context(cadata=pem)
    pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest().upper()


def api(path, data=None, expect=200, actor=None, method=None):
    req = Request(f"https://127.0.0.1:{port}/api/projects"+path,
                  None if data is None else json.dumps(data).encode(),
                  {"Authorization":"Bearer "+(actor or owner),"Content-Type":"application/json"},method=method)
    try:
        with urlopen(req,context=tls,timeout=12) as res:
            assert res.status==expect
            if expect!=204:
                return json.load(res)
    except HTTPError as error:
        if error.code!=expect:
            raise


def client(provider, hold, fresh, expected):
    fixture = dict(Port=port, Pin=pin, Token=owner, Project=project, Attempt=hold["attempt"],
                   Quote=hold["quote"], Refresh=fresh, Provider=provider, Held=hold["heldYen"], Run=hold.get("monitorRun"))
    fixture["IssuedAt"]=datetime.now(timezone.utc).isoformat()
    result = subprocess.run(["dotnet","experiments/cloud-contract/bin/Release/net10.0/Contract.dll",
                             "--dispatch-loopback"],input=json.dumps(fixture)+"\n",
                            text=True,capture_output=True,timeout=25,check=True)
    if expected=="accepted" and fixture["Run"]:
        receipt=json.loads(result.stdout)
        packet=base64.b64decode(receipt["Packet"],validate=True)
        assert owner.encode() not in packet and b"Bearer" not in packet
        assert hashlib.sha256(packet).hexdigest().upper()==receipt["Digest"]
        entry=json.loads(packet)
        assert entry["acceptedRefresh"]==fresh and entry["operation"]
        return dict(Packet=receipt["Packet"],Digest=receipt["Digest"],IssuedAt=fixture["IssuedAt"],Refresh=fresh)
    assert result.stdout.strip()==expected


def bind(stack, binding):
    subprocess.run(["docker","compose","-p",stack,"exec","-T","-u","0","web","sh","-ec",
                    "mkdir -p /run/secrets && cat > /run/secrets/demiglace-recovery.json"],
                   input=json.dumps(binding),text=True,check=True)


def confirm(path, binding, token, restored, handoff, *, late_closure=False):
    def stamp():
        return datetime.now(timezone.utc).isoformat()
    def report(data, status):
        api("/recovery-alerts",data,status,token)
    record=api(path)
    first=datetime.now(timezone.utc)
    rev=record["revision"]
    base={k:binding[k] for k in ("provider","attempt","run","region")}
    alert=dict(base,reason="resources-present",remaining=["Disk"],elapsedSeconds=0,at=stamp(),observed=None)
    report(dict(alert,provider="azure" if base["provider"]=="gcp" else "gcp"),403)
    report(dict(alert,run=str(uuid4())),403)
    report({k:v for k,v in alert.items() if k!="provider"},403)
    for remaining in ([],["Unknown"],["private-id"]):
        report(dict(alert,remaining=remaining),400)
    assert api(path)==record and api(ledger)["balance"]["reserved"]==record["heldYen"]
    report(alert,204)
    report(alert,204)
    history=api(ledger+"/history?withRecovery=true")["items"][0]
    assert history["lastInterruption"]["reason"]=="resources-present"
    assert history["lastInterruption"]["remaining"]==["Disk"]
    assert [w["reason"] for w in history["recoveryWarnings"]].count("resources-present")==1
    gap=dict(alert,reason="invalid-input",remaining=["Unknown"],at=stamp())
    report(gap,204)
    after_disk=stamp()
    time.sleep(.02)
    later=dict(gap,at=stamp())
    for warning in (later,gap,later):
        report(warning,204)
    after_gap=stamp()
    time.sleep(.02)
    uncertain=dict(alert,reason="cleanup-failed",at=stamp(),remaining=["Unknown"])
    for warning in (uncertain,alert,uncertain):
        report(warning,204)
    unregistered_empty=stamp()
    blocked=api(path)
    assert blocked["state"]=="blocked" and blocked["revision"]==rev+(not restored)
    api(path,dict(action="released",revision=blocked["revision"]),409)
    close=dict(alert,reason="closed",remaining=[],creationSettled=True,firstEmpty=first.isoformat(),
               observed=stamp(),at=stamp())
    report(close,409)
    time.sleep(max(0,30.2-(datetime.now(timezone.utc)-datetime.fromisoformat(unregistered_empty)).total_seconds()))
    close.update(observed=stamp(),at=stamp(),elapsedSeconds=31)
    # The reported disk invalidates the first empty observation even when the second is clean.
    report(close,409)
    assert api(path)==blocked and api(ledger)["balance"]["reserved"]==record["heldYen"]
    print("PASS",base["provider"],"disk between empty scans keeps budget frozen",restored,flush=True)
    report(dict(close,firstEmpty=after_disk),409)
    assert api(path)==blocked and api(ledger)["balance"]["reserved"]==record["heldYen"]
    print("PASS",base["provider"],"repeated unknown inventory resets empty scans",restored,flush=True)
    report(dict(close,firstEmpty=after_gap),409)
    assert api(path)==blocked and api(ledger)["balance"]["reserved"]==record["heldYen"]
    print("PASS",base["provider"],"unknown cleanup failure invalidates prior empty scan",restored,flush=True)
    for bad in (dict(close,creationSettled=False),dict(close,remaining=["Address"]),
                dict(close,firstEmpty=(datetime.fromisoformat(record["heldAt"])-timedelta(seconds=1)).isoformat())):
        report(bad,409)
    if not restored:
        report(dict(close,firstEmpty=unregistered_empty),409)
        assert api(path)==blocked and api(ledger)["balance"]["reserved"]==record["heldYen"]
        print("PASS",base["provider"],"closure cannot bypass first empty registration",flush=True)
    before=api(ledger)
    assert before["busy"] and before["balance"]["reserved"]==record["heldYen"]
    if late_closure:
        clean=datetime.now(timezone.utc)
        if not restored:
            api("/recovery-progress",dict(base,observed=clean.isoformat()),204,token)
        observed=clean+timedelta(seconds=30)
        delayed=dict(close,firstEmpty=clean.isoformat(),observed=observed.isoformat(),at=observed.isoformat())
        # Stay within the watch window so delivery age alone determines whether this proof can release funds.
        time.sleep(max(0,(observed+timedelta(seconds=30.2)-datetime.now(timezone.utc)).total_seconds()))
        received=datetime.now(timezone.utc)
        assert received-observed>=timedelta(seconds=30)
        assert restored or received-clean<timedelta(seconds=72), "Missed the watch window for the delayed closure test"
        report(delayed,409)
        assert api(path)==blocked and api(ledger)==before
        print("PASS",base["provider"],"late closure preserves the slot and balance",restored,flush=True)
        report(dict(gap,at=stamp()),204)
    fixture=dict(Port=port,Pin=pin,Token=token,Project=project,Attempt=record["attempt"],
                 Quote=record["quote"],**handoff,Provider=base["provider"],
                 Held=record["heldYen"],Run=base["run"],Monitor=True,WatchSilence=not restored)
    for wrong in (dict(fixture,LookupOnly=not fixture.get("LookupOnly",False)),
                  dict(fixture,Digest="0"*64),dict(fixture,Run=str(uuid4())),
                  dict(fixture,Refresh=str(uuid4())),dict(fixture,Attempt=str(uuid4()))):
        refused=subprocess.run(["dotnet","experiments/cloud-contract/bin/Release/net10.0/Contract.dll",
                               "--dispatch-loopback"],input=json.dumps(wrong)+"\n",
                               text=True,capture_output=True,timeout=10,check=True)
        assert refused.stdout.strip()=="rejected"
    assert api(path)==blocked
    print("PASS",base["provider"],"handoff digest, run, refresh, attempt rejection",restored,flush=True)
    result=subprocess.run(["dotnet","experiments/cloud-contract/bin/Release/net10.0/Contract.dll",
                           "--dispatch-loopback"],input=json.dumps(fixture)+"\n",
                          text=True,capture_output=True,timeout=60)
    if result.returncode or result.stdout.strip()!="confirmed":
        raise RuntimeError(result.stderr[-1250:])
    confirmed=api(path)
    assert confirmed["state"]=="pending" and confirmed["confirmedAt"]
    assert datetime.fromisoformat(confirmed["confirmedAt"])>datetime.fromisoformat(close["observed"])
    report(close,204)
    if late_closure:
        report(delayed,204)
    assert api(path)==confirmed
    print("PASS",base["provider"],"C# inventory to HTTPS closure, restored",restored,flush=True)
    result=api(path)
    after=api(ledger)
    assert result["state"]=="pending" and not after["busy"]
    assert after["balance"]==dict(before["balance"],reserved=0,
                                 pending=before["balance"]["pending"]+record["heldYen"],
                                 remaining=before["balance"]["remaining"])
    print("PASS",base["provider"],"monitor identity, uncertain creation, manual denial, two scans, restored",restored,flush=True)
    return result["revision"]


def reserve(provider, monitor=None, monitor_token=None, *, quote_body=None):
    now = datetime.now(timezone.utc)
    month = now.astimezone(timezone(timedelta(hours=9))).date().replace(day=1).isoformat()
    if quote_body is None:
        body = sample_quote(now,month)
        body["demand"].update(manual={"azure":"Y","gcp":"Z"}[provider],gpu=False)
        for offer in body["offers"]:
            offer.update(seconds=600,upperSeconds=600)
    else:
        body = quote_body
    spare = api(root+"/cloud/quotes",body)["id"]
    quote = api(root+"/cloud/quotes",body)["id"]
    request=dict(attempt=str(uuid4()),quote=quote)
    if monitor:
        monitor.update(attempt=request["attempt"],rehearsalQuote=quote,provider=provider,run=str(uuid4()))
        bind(source,dict(monitor,provider="aws"))
        request["monitorRun"]=monitor["run"]
        api(ledger,request,409)
        bind(source,monitor)
        api(ledger,dict(request,monitorRun=None),409)
    hold = api(ledger,request)
    body["previous"] = quote
    if monitor and monitor_token:
        offers=[dict(o,fit=dict(o["fit"],gpu=not o["fit"]["gpu"]))
                if o["scope"]["provider"]==provider else o for o in body["offers"]]
        changed=api(root+"/cloud/quotes",dict(body,offers=offers))
        assert changed["selected"]==body["demand"]["manual"]
        assert "confirmation" not in api(root+"/cloud/quotes/"+changed["id"]+"?withTrial=true")
        probe={k:monitor[k] for k in ("attempt","run","region","provider")}
        api("/recovery-ready",dict(probe,refresh=changed["id"]),409,actor=monitor_token)
        client(provider,hold,changed["id"],"refused")
        assert api(ledger+"/"+hold["attempt"])==hold
        print("PASS",provider,"changed GPU cannot use held confirmation, probe or dispatch",flush=True)
    fresh = api(root+"/cloud/quotes",body)["id"]
    assert hold["scope"]["provider"]==provider
    return hold, fresh, spare


def start_rehearsal():
    global owner, project, root, ledger
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        os.environ["DEMIGLACE_PORT"]=str(sock.getsockname()[1])
    compose(source,"up","--build","--wait","--wait-timeout","90")
    connect(source)
    owner = compose(source,"exec","-T","web","dotnet","Demiglace.dll","user","create-admin","trialtest")
    project = api("",dict(name="Dispatch rollback"))["id"]
    root = "/"+project
    auditor = compose(source,"exec","-T","web","dotnet","Demiglace.dll","user","create","trialaudit")
    api(root+"/members/trialaudit",dict(revision=1,roles=["audit"],sensitive=[]),204,owner,"PUT")
    api(root+"/accept?revision=2",{},204,auditor)
    ledger = root+"/cloud/rehearsals"
    return auditor


def new_monitor(provider):
    token=secrets.token_hex(32)
    members=api(root+"/members")["members"]
    recipient=next(k for k,v in members.items() if v["name"]=="trialtest")
    issue=api(root+"/issues",dict(fields=dict(title="Recovery "+provider)))["id"]
    return dict(project=project,issue=issue,recipient=recipient,region="test",
                tokenHash=hashlib.sha256(token.encode()).hexdigest(),
                until=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()), token


def main(monitored, transfer=None, lookup_only=False, retained=False, *, late_closure=False):
    auditor=start_rehearsal()
    for provider in ("azure","gcp"):
        monitor=None
        if monitored:
            monitor,token=new_monitor(provider)
        hold,fresh,spare = reserve(provider,monitor,token if monitor else None)
        path = ledger+"/"+hold["attempt"]
        with tempfile.TemporaryDirectory() as temp, ExitStack() as receivers, ExitStack() as sender:
            store = sender.enter_context(private_store())
            archive = Path(temp)/"held.dgb"
            key = secrets.token_bytes(32)
            backup.create(argparse.Namespace(project=source,archive=archive),key)
            connect(source)
            if monitor:
                client(provider,dict(hold,monitorRun=str(uuid4())),fresh,"refused")
                client(provider,hold,fresh,"refused")
                assert api(path)["state"]=="held"
                request=dict(Port=port,Pin=pin,Token=owner,Project=project,Attempt=hold["attempt"],
                             Quote=hold["quote"],Refresh=fresh,Provider=provider,Held=hold["heldYen"],
                             Run=hold["monitorRun"],IssuedAt=hold["heldAt"])
                with private_store() as incomplete:
                    interrupt(dict(request,Store=incomplete),"partial")
                    assert recover(incomplete,monitor) is None and api(path)["state"]=="held"
                probe={k:monitor[k] for k in ("attempt","run","region","provider")}
                probe["refresh"]=fresh
                detail=root+"/cloud/quotes/"+fresh+"?withTrial=true"
                consent=api(detail)["confirmation"]
                assert consent["action"]=="confirm" and consent["attempt"]==hold["attempt"]
                assert "confirmation" not in api(detail,actor=auditor)
                api(ledger+"/confirmation",consent,403,auditor)
                approved=api(ledger+"/confirmation",consent)
                assert approved["confirmation"]["action"]=="withdraw"
                for quota,checks,reason in ((1,sample_launch_checks(canCreate=False),"permission"),
                                            (1,sample_launch_checks(workSeconds=571),"recovery-window"),
                                            (0,sample_launch_checks(),"quota"),
                                            (1,sample_launch_checks(workSeconds=570),None)):
                    challenge=api("/recovery-ready",probe,200,token)
                    assert challenge["scope"]==hold["scope"]
                    # The synthetic observation belongs to the container clock, not the Windows host clock.
                    observed=dict(scope=hold["scope"],observed=challenge["issued"],
                                  availableVms=1,quotaVms=quota,checks=checks)
                    answer=api("/recovery-ready",dict(probe,challenge=challenge["challenge"],observation=observed,
                                                     watchSilence=reason is None),
                               200 if reason else 204,token)
                    if reason:
                        assert answer=={"reason":reason}
                        client(provider,hold,fresh,"refused")
                        assert api(path)["state"]=="held"
                print("PASS",provider,"dispatch denied without readiness, permissions, recovery time or quota",flush=True)
                interrupt(dict(request,Store=store),"accepted" if lookup_only else "committed")
                del request
                binding=dict(monitor,lookupOnly=lookup_only)
                assert recover(store,dict(binding,run=str(uuid4()))) is None
                assert recover(store,dict(binding,lookupOnly=not lookup_only)) is None
                handoff=recover(store,binding)
                if lookup_only:
                    progress=json.loads(base64.b64decode(handoff["Packet"],validate=True))
                    assert progress["lookupOnly"] and progress["monitorRun"]==monitor["run"]
                    assert progress["operation"] is None and progress["notBefore"] is None
                    assert recover(store,binding)==handoff
                    assert api(ledger)["busy"] and api(ledger)["balance"]["reserved"]==hold["heldYen"]
                    print("PASS",provider,"accepted receipt, operation lost, lookup-only replay preserves hold",flush=True)
                assert handoff and owner.encode() not in base64.b64decode(handoff["Packet"])
                if retained:
                    import handoff_retained_test as retained_test
                    from handoff_supervisor import roots
                    volume = receivers.enter_context(retained_test.volume())
                    policy_path = Path(temp)/"monitor-policy.json"
                    retained_test.retain(volume,policy_path,binding,handoff)
                    del handoff
                    if lookup_only:
                        del progress
                    sender.close()
                    assert all(not p.exists() for p in roots(store)) and recover(store,binding) is None
                    handoff = retained_test.read_back(volume,policy_path.read_bytes())
                    print("PASS",provider,"dispatch journal and proof removed, read without sender",flush=True)
                elif transfer:
                    handoff=transfer(binding,handoff)
                print("PASS",provider,"interrupted supervisor, partial and wrong handoff mode refused",flush=True)
            else:
                client(provider,hold,fresh,"accepted")
            client(provider,hold,fresh,"refused")
            assert api(path)["state"]=="submitted"
            print("PASS",provider,"real client, fresh directories, duplicate refused",flush=True)
            if monitor:
                revision=confirm(path,monitor,token,False,handoff,late_closure=late_closure)
                del handoff
            else:
                revision=api(path,dict(action="released",revision=2))["revision"]
            api(path,dict(action="settle",revision=revision,actualYen=0))
            compose(source,"stop")
            try:
                backup.restore(argparse.Namespace(project=target,engine="docker",archive=archive),key)
                override = Path(temp)/"images.yaml"
                override.write_text("services:\n  silverhamu:\n    image: "+source+"-silverhamu:latest\n  web:\n    image: "+source+"-web:latest\n")
                opts = ("-f","compose.yaml","-f",str(override))
                compose(target,*opts,"up","--no-build","--pull","never","--wait","web")
                connect(target)
                restored = api(path)
                assert restored["state"]=="blocked" and restored["revision"]==2
                assert not restored.get("submittedAt") and not restored.get("refresh")
                status = api(ledger)
                assert status["busy"] and status["balance"]["reserved"]==hold["heldYen"]
                assert datetime.fromisoformat(restored["deadline"])>datetime.now(timezone.utc)
                client(provider,hold,fresh,"refused")
                for action in ("submit","dispatch"):
                    api(path,dict(action=action,revision=1,refresh=fresh),409)
                api(path,dict(action="void",revision=2),409)
                compose(target,*opts,"restart","web")
                compose(target,*opts,"up","--no-build","--pull","never","--wait","web")
                connect(target)
                assert api(path)==restored
                assert sum(x["entry"]["action"]=="cloud.rehearsal.restore.blocked"
                           for x in api(root+"/journal",actor=auditor)["rows"])==1
                if monitor:
                    bind(target,monitor)
                    if retained:
                        assert recover(store,binding) is None
                        restored_packet=retained_test.after_restore(volume,policy_path)
                    else:
                        restored_packet=recover(store,binding)
                        if transfer:
                            restored_packet=transfer(binding,restored_packet)
                    confirm(path,monitor,token,True,restored_packet,late_closure=late_closure)
                    del restored_packet
                else:
                    assert api(path,dict(action="released",revision=2))["state"]=="pending"
                api(ledger,dict(attempt=str(uuid4()),quote=spare),409)
                new_hold,_,_ = reserve(provider)
                assert api(ledger+"/"+new_hold["attempt"],dict(action="void",revision=1))["state"]=="void"
                print("PASS",provider,"pre-dispatch restore frozen, budget, restart, audit, release and quote cutoff",flush=True)
            finally:
                compose(target,"down","-v")
            compose(source,"up","--no-build","--wait")
            connect(source)


if __name__=="__main__":
    try:
        parser=argparse.ArgumentParser()
        parser.add_argument("--monitored",action="store_true")
        parser.add_argument("--lookup-only",action="store_true",help="Stop after monitored acceptance before an operation ID is recorded")
        parser.add_argument("--late-closure",action="store_true",help="Verify expired closure delivery before and after restore")
        mode=parser.add_mutually_exclusive_group()
        mode.add_argument("--transport",action="store_true")
        mode.add_argument("--retained",action="store_true",help="Replace the receiver and discard the dispatch journal before monitoring")
        mode.add_argument("--peer",choices=["local","ssh","wsl"])
        args=parser.parse_args()
        if args.peer:
            from functools import partial
            from handoff_peer_test import runtime, transport
            with runtime(args.peer) as image:
                main(True,partial(transport,args.peer,image),args.lookup_only,late_closure=args.late_closure)
        elif args.transport:
            from handoff_transport_test import transfer
            main(True,transfer,args.lookup_only,late_closure=args.late_closure)
        else:
            main(args.monitored or args.lookup_only or args.retained or args.late_closure,
                 lookup_only=args.lookup_only,retained=args.retained,late_closure=args.late_closure)
    finally:
        compose(source,"down","-v","--rmi","local")

