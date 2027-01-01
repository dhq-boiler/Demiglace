"""A08: compare the product's serialized amounts with exact rational arithmetic."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
import json
from math import ceil
import os
from pathlib import Path
import random
import ssl
import subprocess
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from cloud_quote_test import sample_quote


def amount(x):
    return Fraction(str(x))


def expected(offer, request, quoted_jst):
    rate = offer["rate"]
    unit = amount(rate["computePerMinute"])
    if not rate["windowsIncluded"]:
        unit += amount(rate["windowsPerMinute"])
    fixed = sum(amount(rate[k]) for k in ("diskImage", "software", "ipTransfer", "videoStorage",
                                         "videoTransfer", "ai"))
    fx = amount(request["yenPerUnit"][rate["currency"]])
    step = rate["stepSeconds"]

    def bill(seconds):
        billed = ceil(Fraction(max(rate["minimumSeconds"], seconds), step)) * step
        return billed, (billed * unit / 60 + fixed) * fx

    seconds, single = bill(offer["seconds"])
    count = request["demand"]["count"]
    upper = bill(offer["upperSeconds"])[1]
    ledger = request["ledger"]
    spent = sum(amount(ledger[k]) for k in ("settled", "reserved", "pending"))
    finish = quoted_jst + timedelta(seconds=offer["upperSeconds"] * count)
    if (finish.year, finish.month) != (quoted_jst.year, quoted_jst.month):
        reason = "monthBoundary"
    else:
        reason = "trialCap" if upper > 500 else "monthlyCap" if spent + ceil(upper) * count > 3000 else None
    return reason, dict(billedSeconds=seconds, trialYen=single, totalYen=single*count,
                        upperYen=upper*count, requiredYen=ceil(upper)*count)


def check_numbers(request, result):
    assert result["simulationOnly"] and not result["incomplete"]
    quoted_jst = datetime.fromisoformat(result["at"]).astimezone(timezone(timedelta(hours=9)))
    ranked = []
    for offer, row in zip(request["offers"], result["rows"], strict=True):
        reason, values = expected(offer, request, quoted_jst)
        assert row["id"] == offer["scope"]["id"] and row.get("excluded") == reason, (row, reason)
        for field, value in values.items():
            difference = abs(Fraction(row[field]) - value)
            # Finite decimal results must survive JSON exactly, including cancellation across trials.
            tolerance = 0 if 10**24 % value.denominator == 0 else Fraction(1, 10**22)
            assert difference <= tolerance, (row["id"], field, row[field], value)
        if not reason:
            ranked.append((values["totalYen"], offer["seconds"], offer["priority"], row["id"]))
    assert result.get("selected") == (min(ranked)[-1] if ranked else None), (result, ranked)


def exercise_prices(port, tls, project, owner, *, dedicated_ledger=False):
    base = f"https://127.0.0.1:{port}/api/projects{project}/cloud/"

    def api(path, body=None, status=200):
        request = Request(base+path, json.dumps(body).encode() if body is not None else None,
                          headers={"Authorization":"Bearer "+owner, "Content-Type":"application/json"})
        try:
            response = urlopen(request, context=tls, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            assert response.status == status, (path, response.status, status)
            if status == 200:
                return json.loads(response.read(), parse_float=Decimal)

    now = datetime.now(timezone.utc)
    month = now.astimezone(timezone(timedelta(hours=9))).date().replace(day=1).isoformat()
    template = sample_quote(now, month)
    template["demand"].update(count=3, gpu=False, deadline=(now+timedelta(hours=12)).isoformat())
    for i, offer in enumerate(template["offers"], 1):
        offer.update(seconds=1, upperSeconds=2)
        offer["rate"].update(stepSeconds=1, computePerMinute=i)
    first = api("quotes", template)
    check_numbers(template, first)
    assert api("quotes/"+first["id"]) == first
    assert api("quotes")["items"][0]["totalYen"] == Decimal("0.05")
    print("PASS exact three-trial totals and persisted history", flush=True)

    rng = random.Random(808)
    for index in range(40):
        request = deepcopy(template)
        request["demand"]["count"] = index % 10 + 1
        request["yenPerUnit"]["USD"] = rng.choice([100, 132.25, 150.001])
        request["ledger"].update(settled=rng.choice([0, 1350, 2850]), pending=index, reserved=5)
        for i, offer in enumerate(request["offers"]):
            seconds = rng.choice([1, 59, 60, 61, 121, 1799, 1800])
            offer.update(seconds=seconds, upperSeconds=min(1800, seconds+index), priority=rng.randrange(3))
            offer["rate"].update(currency=rng.choice(["USD", "JPY"]), windowsIncluded=(index+i)%2==0,
                windowsPerMinute=.005, computePerMinute=rng.choice([.01, .05, .10001, 1, 20]),
                minimumSeconds=rng.choice([0, 60, 121]), stepSeconds=rng.choice([1, 30, 60, 90]),
                software=.03, diskImage=.001, ipTransfer=.02, videoTransfer=.01, videoStorage=.003, ai=.005)
        rng.shuffle(request["offers"])
        check_numbers(request, api("quotes", request))
    print("PASS 120 candidate calculations with separate OS charges, billing steps, FX and caps", flush=True)

    for price, count, spent, reason in [(500,1,2500,None),(500.00000001,1,0,"trialCap"),
            (500,6,0,None),(500,6,.00000001,"monthlyCap"),(300,10,0,None),(300,10,.00000001,"monthlyCap")]:
        request = deepcopy(template)
        request["demand"]["count"] = count
        request["ledger"]["pending"] = spent
        for offer in request["offers"]:
            offer.update(seconds=60,upperSeconds=60)
            offer["rate"].update(computePerMinute=price)
        result = api("quotes", request)
        check_numbers(request, result)
        assert all(row.get("excluded")==reason for row in result["rows"])
    print("PASS 500 and 3000 yen boundaries including pending 0.00000001 yen", flush=True)

    for count, spent, reason in [(1,2998,None),(1,2998.00000001,"monthlyCap"),
                                 (3,2994,None),(3,2995,"monthlyCap")]:
        request = deepcopy(template)
        request["demand"]["count"] = count
        request["ledger"]["settled"] = spent
        for offer in request["offers"]:
            offer.update(seconds=60,upperSeconds=61)
            offer["rate"].update(computePerMinute=1)
        result = api("quotes",request)
        check_numbers(request,result)
        assert all(r.get("excluded")==reason for r in result["rows"])
    print("PASS per-attempt whole-yen holds for partial minutes and multiple trials", flush=True)

    # AWS probe timings span submission through the second empty scan, so use
    # them only as synthetic assumptions for these quotes.
    for seconds in (437, 591):
        request = deepcopy(template)
        request["offers"] = request["offers"][:2]
        request["ledger"]["settled"] = 3000 - 3 * ceil(Fraction(seconds, 2))
        for offer, step in zip(request["offers"], (1, 60), strict=True):
            offer.update(seconds=seconds, upperSeconds=seconds)
            offer["rate"].update(computePerMinute=30, stepSeconds=step)

        exact = api("quotes", request)
        check_numbers(request, exact)
        assert exact["selected"] == "X" and exact["rows"][1]["excluded"] == "monthlyCap", exact
        for offer in exact["input"]["offers"]:
            assert offer["timingSource"] == "assumption" and offer.get("timingAttempt") is None, offer

        for offer in request["offers"]:
            offer["upperSeconds"] = seconds - 1
        short = api("quotes", request)
        assert short["simulationOnly"] and short["incomplete"] and short.get("selected") is None, short
        for row in short["rows"]:
            assert row["excluded"] == "timing" and row.get("requiredYen") is None, row
    print("PASS synthetic 437s and 591s quotes: billing steps, budget and upper-second boundaries", flush=True)

    single = deepcopy(template)
    single["demand"].update(count=1, manual="Y")
    initial = api("quotes", single)
    assert initial["selected"]=="Y"
    for group, field, value, reason in [
            ("rate","windowsIncluded",None,"price"), ("rate","computePerMinute",None,"price"),
            ("rate","expires",now.isoformat(),"expired"), ("rate","currency","EUR","basis"),
            ("fit","approvedRegion",False,"scope"), ("fit","capacity",False,"capacity"),
            ("fit","tested",False,"unverified"), ("rate","retry",.01,"policy")]:
        revised = deepcopy(single)
        revised["previous"] = initial["id"]
        revised["offers"][1][group][field] = value
        rejected = api("quotes",revised)
        assert not rejected.get("selected") and rejected["rows"][1]["excluded"]==reason
        api("rehearsals",dict(quote=rejected["id"],attempt=str(uuid4())),409)
    for change in ("image","account","sku","purchase","region","provider"):
        changed = deepcopy(single)
        changed["previous"] = initial["id"]
        changed["offers"][1]["scope"][change] = "spot" if change=="purchase" else "changed"
        api("quotes",changed,409)
    for offer in single["offers"]:
        offer["scope"]["purchase"]="spot"
    single["demand"]["manual"]=None
    denied = api("quotes",single)
    assert all(r["excluded"]=="policy" for r in denied["rows"]) and not denied.get("selected")
    api("rehearsals",dict(quote=denied["id"],attempt=str(uuid4())),409)
    assert api("quotes/"+initial["id"])==initial
    print("PASS fixed provider refresh without fallback, immutable scope, Spot and invalid holds denied",flush=True)

    from concurrent.futures import ThreadPoolExecutor
    demand = sample_quote(datetime.now(timezone.utc), month)
    original = api("quotes", demand)
    old = str(uuid4())
    assert api("rehearsals", dict(quote=original["id"], attempt=old))["heldYen"] == 15
    demand["previous"] = original["id"]
    def replace(quote, attempt=None, status=200):
        return api("rehearsals", dict(quote=quote["id"], attempt=attempt or str(uuid4()), replaces=old), status)

    demand["offers"][1]["rate"]["software"] = 8
    replace(api("quotes", demand), status=409)
    demand["offers"][1]["fit"]["capacity"] = False
    demand["offers"][2]["fit"]["gpu"] = True
    replace(api("quotes", demand), status=409)
    assert api("rehearsals")["balance"]["reserved"] == 15
    demand["offers"][2]["rate"]["computePerMinute"] = 25
    fallback = api("quotes", demand)
    assert fallback["selected"] == "X"
    changed = deepcopy(demand)
    changed["offers"][0]["fit"]["cpu"] = 8
    replace(api("quotes", changed), status=409)
    assert api("rehearsals/"+old)["state"] == "held"
    assert api("rehearsals")["balance"]["reserved"] == 15
    def race(attempt):
        try:
            return replace(fallback, attempt)
        except AssertionError as error:
            assert error.args[0] == ("rehearsals", 409, 200)
            return None
    with ThreadPoolExecutor(2) as pool:
        winners = list(filter(None, pool.map(race, [str(uuid4()), str(uuid4())])))
    new, = winners
    assert new["replaces"] == old and new["state"] == "held" and new["heldYen"] == 20
    assert new["initialQuote"] == original["id"]
    assert replace(fallback, new["attempt"]) == new
    api("rehearsals", dict(quote=fallback["id"], attempt=new["attempt"]), 409)
    assert api("rehearsals/"+old)["state"] == "void"
    assert api("rehearsals")["balance"]["reserved"] == 20
    api("rehearsals/"+old, dict(action="submit", revision=1, refresh=fallback["id"]), 409)
    path = "rehearsals/"+new["attempt"]
    api(path, dict(action="submit", revision=1, refresh=fallback["id"]), 409)
    demand["previous"] = fallback["id"]
    demand["offers"][0]["fit"]["capacity"] = False
    widened = api("quotes", demand)
    assert widened["selected"] == "Z"
    api("rehearsals", dict(quote=widened["id"], attempt=str(uuid4()), replaces=new["attempt"]), 409)
    assert api(path) == new
    demand["offers"][0]["fit"]["capacity"] = True
    for field, value in (("cpu", 3), ("memoryMiB", 8192)):
        changed = deepcopy(demand)
        changed["offers"][0]["fit"][field] = value
        different = api("quotes", changed)
        assert different["selected"] == "X"
        api(path, dict(action="submit", revision=1, refresh=different["id"]), 409)
        assert api(path) == new and api("rehearsals")["balance"]["reserved"] == 20
    print("PASS replacement and submission reject changed machine profiles without releasing the reservation",flush=True)
    fresh = api("quotes", demand)
    assert api(path, dict(action="submit", revision=1, refresh=fresh["id"]))["state"] == "submitted"
    demand["offers"][0]["fit"]["capacity"] = False
    demand["offers"][1]["fit"]["capacity"] = True
    api("rehearsals", dict(quote=api("quotes", demand)["id"], attempt=str(uuid4()), replaces=new["attempt"]), 409)
    assert api(path)["state"] == "submitted"
    api(path, dict(action="released", revision=2))
    api(path, dict(action="settle", revision=3, actualYen=0))
    summary = api("rehearsals")
    assert not summary["busy"] and summary["balance"]["remaining"] == 3000
    print("PASS capacity replacement, original eligibility, single winner, budget, replay and fresh submission",flush=True)
    untrusted = sample_quote(datetime.now(timezone.utc), month)
    untrusted["offers"][0].update(timingSource="measured",seconds=1)
    api("quotes",untrusted,400)
    untrusted["demand"]["workloadDigest"]="A"*64
    untrusted["offers"][0]["timingAttempt"]=new["attempt"]
    api("quotes",untrusted,400)
    untrusted["demand"]["workloadDigest"]="a"*64
    api("quotes",untrusted,409)
    print("PASS unverified measurement and manual releases cannot supply monitored duration",flush=True)
    if not dedicated_ledger:
        return old
    # The shared suite needs an empty ledger for its cross-project scenarios.
    demand = sample_quote(datetime.now(timezone.utc), month)
    paid = api("quotes", demand)
    spent = str(uuid4())
    api("rehearsals", dict(quote=paid["id"], attempt=spent))
    demand["previous"] = paid["id"]
    endpoint = "rehearsals/"+spent
    api(endpoint, dict(action="submit", revision=1, refresh=api("quotes", demand)["id"]))
    api(endpoint, dict(action="released", revision=2))
    api(endpoint, dict(action="settle", revision=3, actualYen=2985))
    demand.pop("previous")
    original = api("quotes", demand)
    old = str(uuid4())
    held = api("rehearsals", dict(quote=original["id"], attempt=old))
    demand["previous"] = original["id"]
    demand["offers"][1]["fit"]["quota"] = False
    replace(api("quotes", demand), status=429)
    summary = api("rehearsals")
    assert summary["own"]==held and summary["balance"]["remaining"]==0
    assert summary["balance"]["reserved"]==15
    print("PASS rollback on replacement exceeding available monthly budget",flush=True)
    if os.environ.get("DG_HISTORY_LOAD")=="1":
        from time import perf_counter
        baseline=api("quotes")["total"]
        created=[api("quotes",template)["id"] for _ in range(256)]
        observed=[]
        timings=[]
        url="quotes"
        while url:
            start=perf_counter()
            page=api(url)
            timings.append(round(1000*(perf_counter()-start)))
            assert page["total"]==baseline+len(created)
            observed.extend(row["id"] for row in page["items"])
            url="quotes?before="+str(page["next"]) if page.get("next") else None
        assert len(set(observed))==len(observed)==page["total"]
        assert observed[:len(created)]==created[::-1]
        print("PASS simulated quote history",len(observed),"rows, page times ms",timings,flush=True)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    name="dgmatrix"+uuid4().hex

    def compose(*args):
        return subprocess.check_output(["docker","compose","-p",name,*args],
            cwd=Path(__file__).resolve().parents[1], env=dict(os.environ,DEMIGLACE_PORT="0"),text=True).strip()

    try:
        compose("up","--build","--wait","--wait-timeout","90")
        port=compose("port","silverhamu","8443").rsplit(":",1)[1]
        tls=ssl.create_default_context(cadata=compose("exec","-T","web","cat","/vault/server.pem"))
        owner=compose("exec","-T","web","dotnet","Demiglace.dll","user","create-admin","price_owner")
        create=Request(f"https://127.0.0.1:{port}/api/projects",b'{"name":"A08"}',
                       headers={"Authorization":"Bearer "+owner,"Content-Type":"application/json"})
        with urlopen(create,context=tls,timeout=10) as response:
            project="/"+json.load(response)["id"]
        exercise_prices(port,tls,project,owner,dedicated_ledger=True)
    finally:
        compose("down","-v","--rmi","local")
