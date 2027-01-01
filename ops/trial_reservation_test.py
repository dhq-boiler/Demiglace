"""Cross-project rehearsal ledger. Synthetic estimates and no provider requests."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import uuid4
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json


def exercise_reservations(call, owner, auditor, reader, project, other, base, port, tls):
    def ledger(p):
        return p+"/cloud/rehearsals"

    def price(p, provider, amount, previous=None, **override):
        request = deepcopy(base)
        request["demand"]["manual"] = provider
        request["demand"]["gpu"] = False
        request["previous"] = previous
        for offer in request["offers"]:
            offer.update(seconds=60,upperSeconds=60)
            offer["rate"]["computePerMinute"] = amount
        request.update(override)
        return call(owner,p+"/cloud/quotes","POST",request)["id"]

    def request(q):
        return dict(attempt=str(uuid4()),quote=q)

    def reserve(p, hold, expect=200):
        return call(owner,ledger(p),"POST",hold,expect)

    def change(p,hold,revision,action,expect=200,**extra):
        return call(owner,ledger(p)+"/"+hold["attempt"],"POST",
                    dict(revision=revision,action=action,**extra),expect)

    call(reader,ledger(project),expect=403)
    assert call(auditor,ledger(project))["balance"]["remaining"]==3000
    holds = [(p,request(price(p,sku,10.01))) for p,sku in [(project,"X"),(other,"Y")]]
    for token in (auditor,reader):
        call(token,ledger(project),"POST",holds[0][1],403)
    reserve(other,holds[0][1],404)
    reserve(project,request(price(project,"X",20,demand=dict(base["demand"],count=2))),409)
    reserve(project,request(price(project,"X",20,ledger=dict(base["ledger"],pending=20))),409)

    barrier = Barrier(2)
    def compete(pair, suffix=""):
        p,hold=pair
        req=Request(f"https://127.0.0.1:{port}/api/projects"+ledger(p)+suffix,json.dumps(hold).encode(),
                    {"Authorization":"Bearer "+owner,"Content-Type":"application/json"},method="POST")
        barrier.wait(timeout=5)
        try:
            with urlopen(req,timeout=10,context=tls) as response:
                return response.status
        except HTTPError as error:
            return error.code
    with ThreadPoolExecutor(2) as pool:
        codes=list(pool.map(compete,holds))
    assert sorted(codes)==[200,409],codes
    p,won=holds[codes.index(200)]
    loser,lost=holds[codes.index(409)]
    held=reserve(p,won)
    query="/cloud/quotes/"+won["quote"]+"?withTrial=true"
    assert call(owner,p+query)["trialState"]=="held"
    call(owner,loser+query,expect=404)
    assert held["heldYen"]==11 and held["simulationOnly"] and held["state"]=="held"
    foreign=call(owner,ledger(loser))
    assert foreign["busy"] and not foreign.get("own") and won["attempt"] not in json.dumps(foreign)
    call(owner,ledger(loser)+"/"+won["attempt"],expect=404)
    change(p,won,1,"released",409)
    change(p,won,1,"void")
    assert call(owner,p+query)["trialState"]=="void"
    reserve(p,request(won["quote"]),409)
    reserve(p,request(won["quote"]),409)
    assert reserve(p,won)["state"]=="void" and not call(owner,ledger(p))["busy"]
    reserve(loser,lost)
    change(loser,lost,1,"void")
    print("PASS cross-project concurrency, isolation, reservation rounding, cancellation and replay",flush=True)

    history=ledger(project)+"/history"
    initial=call(auditor,history)["total"]
    cancelled=[]
    for _ in range(13):
        hold=request(price(project,"X",1))
        reserve(project,hold)
        reserve(project,hold)
        change(project,hold,1,"void")
        cancelled.append(hold["attempt"])
    first=call(auditor,history)
    saved=project+"/cloud/quotes/"+hold["quote"]
    assert call(auditor,saved+"?withTrial=true")==dict(quote=call(owner,saved),trialState="void")
    call(reader,saved+"?withTrial=true",expect=403)
    assert first["total"]==initial+13 and len(first["items"])==12
    assert set(first)=={"summary","items","total","next"}
    assert all(set(row)=={"trial","estimate","synthetic","readiness","lastInterruption","confirmationTarget"}
               for row in first["items"])
    assert call(auditor,history+"?withRecovery=false")==first
    detailed=call(auditor,history+"?withRecovery=true")
    assert detailed.pop("asOf")
    for row in detailed["items"]:
        assert "recoveryWarnings" in row
        del row["recoveryWarnings"]
    assert detailed==first
    call(reader,history+"?withRecovery=true",expect=403)
    print("PASS trial history retains its original shape until recovery times and warnings are requested",flush=True)
    second=call(auditor,history+"?before="+str(first["next"]))
    rows=first["items"]+second["items"]
    assert [x["trial"]["attempt"] for x in rows[:13]]==cancelled[::-1]
    assert all(x["trial"]["state"]=="void" for x in rows[:13])
    print("PASS trial history pagination and idempotent reservation index",flush=True)

    pending=[]
    for i in range(6):
        p=project if i%2==0 else other
        sku="XYZ"[i%3]
        hold=request(price(p,sku,500))
        reserve(p,hold)
        fresh=price(p,sku,500,hold["quote"])
        if i in (1,2):
            path="/"+hold["attempt"]
            data=dict(revision=1,action="dispatch",refresh=fresh)
            call(owner,ledger(other if p==project else project)+path,"POST",data,404)
            if p==project:
                for token in (auditor,reader):
                    call(token,ledger(p)+path,"POST",data,403)
            change(p,hold,1,"dispatch",409,refresh=hold["quote"])
            with ThreadPoolExecutor(2) as pool:
                results=list(pool.map(lambda _:compete((p,data),path),range(2)))
            assert sorted(results)==[200,409],results
            change(p,hold,1,"dispatch",409,refresh=fresh)
            change(p,hold,1,"submit",409,refresh=fresh)
            submitted=call(owner,ledger(p)+path)
            assert submitted["state"]=="submitted" and submitted["simulationOnly"]
            change(p,hold,2,"released")
            pending.append((p,hold))
            continue
        if i==0:
            change(p,hold,1,"dispatch",409,refresh=fresh)
        submitted=change(p,hold,1,"submit",refresh=fresh)
        assert submitted["state"]=="submitted"
        assert change(p,hold,1,"submit",refresh=fresh)==submitted
        change(p,hold,1,"void",409)
        change(p,hold,2,"void",409)
        change(p,hold,2,"released")
        pending.append((p,hold))
    assert call(auditor,ledger(project))["balance"]["pending"]==3000
    waiting=request(price(project,"Y",10))
    reserve(project,waiting,429)
    p,hold=pending[0]
    change(p,hold,3,"settle",actualYen=490)
    assert call(owner,ledger(other))["balance"]["remaining"]==10
    change(p,hold,3,"settle",409,actualYen=0)
    reserve(project,waiting)
    change(project,waiting,1,"submit",409,refresh=price(project,"Y",11,waiting["quote"]))
    change(project,waiting,1,"submit",409,refresh=price(project,"Y",10))
    fresh=price(project,"Y",10,waiting["quote"])
    change(project,waiting,1,"dispatch",refresh=fresh)
    change(project,waiting,1,"dispatch",409,refresh=fresh)
    change(project,waiting,2,"unknown")
    blocked=change(project,waiting,3,"blocked")
    assert blocked["state"]=="blocked" and blocked["revision"]==4
    reserve(other,request(price(other,"Z",1)),409)
    call(auditor,ledger(project)+"/"+waiting["attempt"],"POST",dict(action="released",revision=4),403)
    status=call(auditor,ledger(project))
    assert status["busy"] and status["own"]==blocked and status["balance"]==dict(
        settled=490,reserved=10,pending=2500,remaining=0)
    assert any(x["entry"]["action"]=="cloud.rehearsal.blocked" and
               x["entry"]["target"]==waiting["attempt"] for x in call(auditor,project+"/journal")["rows"])
    print("PASS shared monthly cap across three providers, refresh, pending costs and uncertain creation",flush=True)

    call(reader,history,expect=403)
    call(owner,history+"?before=0",expect=400)
    snapshot=call(auditor,history)
    assert snapshot["summary"]==status and snapshot["items"][0]["trial"]==blocked
    assert all(x["trial"]["project"]==project.removeprefix("/") for x in snapshot["items"])
    assert waiting["attempt"] not in json.dumps(call(owner,ledger(other)+"/history"))

    def persisted():
        assert call(auditor,history)==snapshot
        assert call(auditor,ledger(project))==status
        change(project,waiting,1,"dispatch",409,refresh=fresh)
        assert any(x["entry"]["action"]=="cloud.rehearsal.dispatch" and
                   x["entry"]["target"]==waiting["attempt"] for x in call(auditor,project+"/journal")["rows"])
        print("PASS single-use Azure and Google dispatch, replay denial after restart and audit",flush=True)
        assert reserve(project,waiting)==blocked
        change(project,waiting,4,"released")
        final=change(project,waiting,5,"settle",actualYen=12)
        assert change(project,waiting,5,"settle",actualYen=12)==final
        released=next(item for item in call(auditor,history+"?withRecovery=true")["items"]
                      if item["trial"]["attempt"]==waiting["attempt"])
        assert released["trial"]["state"]=="settled" and "recoveryTiming" not in released
        after=call(owner,ledger(other))
        assert not after["busy"] and after["balance"]==dict(settled=502,pending=2500,reserved=0,remaining=-2)
        reserve(other,request(price(other,"X",1)),429)
        print("PASS blocked slot across restart, release, actual overrun and exactly-once settlement",flush=True)
    return persisted
