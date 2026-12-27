"""Manual billing evidence must not change saved quotes or simulation balances."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4


def exercise_billing(compose,api,project,url,owner,reader,quote,expired):
    audit=compose("exec","-T","web","dotnet","Demiglace.dll","user","create","bill_audit")
    api(project+"/members/bill_audit","PUT",dict(roles=["audit"],sensitive=[],revision=4),204)
    api(project+"/accept?revision=5","POST",{},204,user=audit)
    quotes=project+"/cloud/quotes/"
    path=quotes+quote["id"]
    bill=path+"/billing"
    balance=api(project+"/cloud/rehearsals")
    request=dict(candidate=quote["selected"],count=2,billedYen=990,otherYen=10,revision=0,
                 digest=sha256(b"synthetic").hexdigest())
    assert not api(path+"?withTrial=true").get("billing")
    for user in (reader,audit):
        api(bill,"POST",request,403,user=user)
    api(quotes+expired["id"]+"/billing","POST",request,409)
    api(quotes+str(uuid4())+"/billing","POST",request,404)
    for change in (dict(count=1),dict(candidate="other"),dict(revision=1)):
        api(bill,"POST",dict(request,**change),409)
    for change in (dict(digest="x"*64),dict(digest=None),dict(otherYen=None),dict(billedYen=-1),
                   dict(otherYen=.000000001),dict(otherYen=1000000001)):
        api(bill,"POST",dict(request,**change),400)
    if quote["selected"].endswith("-m7i-large"):
        api(bill,"POST",dict(request,candidate=quote["selected"].removesuffix("-m7i-large")),409)
        print("PASS invoice refuses a different SKU in the selected region",flush=True)
    first=api(bill,"POST",request)
    assert first["differenceYen"]==0 and first["estimateYen"]==first["totalYen"]==1000
    assert api(bill,"POST",request)==first
    api(bill,"POST",dict(request,billedYen=1001),409)
    api(bill+"/1",expect=403,user=reader)
    assert api(bill+"/1",user=audit)==first
    print("PASS billing scope, role, precision, stale revision, idempotent entry",flush=True)
    subprocess.run(["node","ops/billing_ux.cjs"],check=True,
        env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
        input=json.dumps(dict(url=url.removesuffix("/api/projects"),owner=owner,audit=audit)).encode())
    revised=api(bill+"/2",user=audit)
    assert revised["differenceYen"]==12.25 and revised["input"]["digest"]==sha256(b"invoice fixture").hexdigest()
    assert api(project+"/cloud/rehearsals")==balance and api(path)==quote
    rows=api(project+"/journal",user=audit)["rows"]
    changes=[r["entry"] for r in rows if r["entry"]["action"]=="cloud.billing.compare"]
    assert len(changes)==2 and all(r["target"]==quote["id"] for r in changes)
    assert revised["input"]["digest"] not in json.dumps(changes)
    compose("restart","web")
    compose("up","--wait","--no-recreate","web")
    assert api(path+"?withTrial=true",user=audit)["billing"]==revised
    assert api(bill+"/1",user=audit)==first and api(path)==quote
    assert api(bill,"POST",dict(request,revision=2,billedYen=0,otherYen=0))["differenceYen"]==-1000
    print("PASS billing audit, unchanged budget and quote, zero, revisions after restart",flush=True)
    check_history(compose,api,project,audit,quote["id"],request,expired["id"])


def check_history(compose,api,project,audit,quote,request,other):
    import re
    db=compose("ps","-q","silverhamu")
    name=subprocess.check_output(["docker","inspect","--format",
        '{{index .Config.Labels "com.docker.compose.project"}}',db],text=True).strip()
    if not re.fullmatch("dgprices[0-9a-f]{32}",name):
        raise RuntimeError("Disposable pricing fixture required")
    script="""
import sys,json,socket
from pathlib import Path
s=socket.create_connection(('127.0.0.1',7400),timeout=5)
reader=s.makefile('rb')
def request(**args):
    data=json.dumps(args).encode()
    s.sendall(len(data).to_bytes(4,'big')+data)
    result=json.loads(reader.read(int.from_bytes(reader.read(4),'big')))
    assert result['ok']
    return result.get('value')
request(op='auth',version=1,token=Path('/keys/token').read_text().strip())
for line in sys.stdin:
    key,*values=json.loads(line)
    key=key.encode().hex()
    if not values:
        result=request(op='get_latest',key=key)
    elif values[0] is None:
        result=request(op='delete_commit',key=key)
    else:
        result=request(op='put_commit',key=key,value=values[0])
    print(json.dumps(result),flush=True)
"""
    def snapshot():
        return compose("exec","-T","web","sh","-c","ulimit -c 0 && exec dotnet Demiglace.dll verify-snapshot 2>&1")
    export=project+"/journal/export"
    path=project+"/cloud/quotes/"+quote
    amendment=dict(request,revision=3,billedYen=315)
    assert "Verified" in snapshot()
    assert api(export,"POST",{},user=audit)["rows"]
    with subprocess.Popen(["docker","run","--rm","--pull=never","-i","--user=1654",
            "--network","container:"+db,"--mount",f"type=volume,source={name}_credentials,target=/keys,readonly",
            "python:3.12-slim-bookworm","python","-I","-c",script],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as worker:
        def kv(suffix,*values,history=False,subject=quote):
            key="demiglace/v1/cloud/"+("history"+project if history else "quote"+project+"/"+subject)+suffix
            print(json.dumps([key,*values]),file=worker.stdin,flush=True)
            return json.loads(worker.stdout.readline())
        from time import perf_counter
        listing=project+"/cloud/quotes"
        def history(suffix,*values):
            return kv(suffix,*values,history=True)
        first=api(listing,user=audit)
        total=first["total"]
        assert total>12 and first["items"][0]["id"]==quote
        head="/"+str(total)
        latest=history(head)
        def replace(raw,**change):
            return json.dumps(dict(json.loads(bytes.fromhex(raw)),**change)).encode().hex()
        for suffix,changed in [(head,replace(latest,TotalYen=777)),(head,history("/"+str(total-1))),
                               (head,None),("",replace(history(""),Value=total-1)),
                               ("/1",replace(history("/1"),Count=999))]:
            original=history(suffix)
            try:
                history(suffix,changed)
                target=listing+("?before=2" if suffix=="/1" else "")
                api(target,expect=409,user=audit)
                api(target,expect=409)
                api(export,"POST",{},409,user=audit)
                if suffix==head and changed is None:
                    try:
                        snapshot()
                    except subprocess.CalledProcessError as error:
                        assert "VerifySummary" in error.output,error.output
                    else:
                        raise AssertionError("Snapshot accepted missing quote summary")
                assert api(path)["id"]==quote
            finally:
                history(suffix,original)
        assert api(listing,user=audit)==first
        print("PASS quote summary amount, substitution, missing row, count rollback, oldest page and recovery")
        durations=[]
        ids=[]
        target=listing
        while target:
            start=perf_counter()
            page=api(target,user=audit)
            durations.append(round(1000*(perf_counter()-start)))
            ids.extend(item["id"] for item in page["items"])
            target=listing+"?before="+str(page["next"]) if page.get("next") else None
        assert len(set(ids))==len(ids)==total
        print("PASS quote history",total,"rows; page times ms",durations,flush=True)
        check_trial_quotes(api,project,kv)
        for suffix,change in [("/billing/1",dict(TotalYen=999)),("/billing/2",None),
                              ("/billing",dict(Value=2)),("",dict(Selected="changed")),
                              ("/billing/4",dict(Revision=4))]:
            original=kv(suffix)
            try:
                if change is None:
                    kv(suffix,None)
                else:
                    data=json.loads(bytes.fromhex(original)) if original else {}
                    kv(suffix,json.dumps(dict(data,**change)).encode().hex())
                api(export,"POST",{},409,user=audit)
                api(path,expect=409)
                api(path+"?withTrial=true",expect=409,user=audit)
                api(path+"/billing/1",expect=409,user=audit)
                api(path+"/billing","POST",amendment,409)
                assert api(project+"/cloud/quotes/"+other)["id"]==other
                if suffix in ("/billing/1","/billing/2"):
                    api(project+"/journal",expect=409,user=audit)
                try:
                    snapshot()
                except subprocess.CalledProcessError as error:
                    assert "VerifyInvoice" in error.output, error.output
                else:
                    raise AssertionError(suffix)
            finally:
                kv(suffix,original)
            assert api(export,"POST",{},user=audit)["rows"]
            assert api(path+"?withTrial=true")["billing"]["revision"]==3
    assert api(path+"/billing","POST",amendment)["revision"]==4
    assert api(path+"/billing/4",user=audit)["totalYen"]==325
    print("PASS billing details and amendments blocked on inconsistency, other quote readable, correction after recovery")
    assert "Verified" in snapshot()
    print("PASS billing integrity: changed amount, missing version, stale head, changed quote, orphan and recovery")


def check_trial_quotes(api,project,kv):
    from cloud_quote_test import sample_quote
    from datetime import datetime,timezone,timedelta
    from contextlib import contextmanager
    now=datetime.now(timezone.utc)
    demand=sample_quote(now,now.astimezone(timezone(timedelta(hours=9))).date().replace(day=1).isoformat())
    quotes=project+"/cloud/quotes"
    ledger=project+"/cloud/rehearsals"
    initial=api(quotes,"POST",demand)["id"]
    attempt=str(uuid4())
    hold=dict(quote=initial,attempt=attempt)

    @contextmanager
    def altered(key):
        raw=kv("",subject=key)
        data=json.loads(bytes.fromhex(raw))
        data["Input"]["Offers"][1]["Rate"]["ComputePerMinute"]=2
        try:
            kv("",json.dumps(data).encode().hex(),subject=key)
            yield
        finally:
            kv("",raw,subject=key)

    before=api(ledger)
    with altered(initial):
        api(ledger,"POST",hold,409)
        api(quotes,"POST",dict(demand,previous=initial),409)
        assert api(ledger)==before
    held=api(ledger,"POST",hold)
    assert held["heldYen"]==15
    fresh=api(quotes,"POST",dict(demand,previous=initial))["id"]
    path=ledger+"/"+attempt
    submit=dict(action="submit",revision=1,refresh=fresh)
    for key in (fresh,initial):
        with altered(key):
            api(path,"POST",submit,409)
            assert api(path)==held and api(ledger)["balance"]["reserved"]==15
    assert api(path,"POST",submit)["state"]=="submitted"
    api(path,"POST",dict(action="released",revision=2))
    api(path,"POST",dict(action="settle",revision=3,actualYen=0))
    assert api(ledger)["balance"]==before["balance"]
    print("PASS original and refreshed price drift rejected, reservation unchanged, recovery and settlement",flush=True)
    original=api(quotes,"POST",demand)["id"]
    second=str(uuid4())
    api(ledger,"POST",dict(quote=original,attempt=second))
    demand["offers"][1]["rate"]["computePerMinute"]=2
    cheaper=api(quotes,"POST",dict(demand,previous=original))
    assert cheaper["selected"]=="Y" and next(row["totalYen"] for row in cheaper["rows"] if row["id"]=="Y")==10
    path=ledger+"/"+second
    assert api(path,"POST",dict(submit,refresh=cheaper["id"]))["state"]=="submitted"
    api(path,"POST",dict(action="released",revision=2))
    api(path,"POST",dict(action="settle",revision=3,actualYen=0))
    assert api(ledger)["balance"]==before["balance"]
    print("PASS independently recorded lower price accepted for the same machine",flush=True)
