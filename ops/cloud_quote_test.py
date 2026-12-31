"""Fixed synthetic prices only. No provider access or resource creation."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone


def exercise_cloud_quotes(call, key, owner, port, tls):
    project = "/" + call(owner,"","POST",dict(name="A08 料金比較"))["id"]
    path = project+"/cloud/quotes"
    auditor = key("quote_auditor")
    call(owner,project+"/members/quote_auditor","PUT",dict(revision=1,roles=["audit"],sensitive=[]),204)
    call(auditor,project+"/accept?revision=2","POST",expect=204)
    reader = key("quote_reader")
    call(owner,project+"/members/quote_reader","PUT",dict(revision=3,roles=["read"],sensitive=[]),204)
    call(reader,project+"/accept?revision=4","POST",expect=204)
    call(reader,path,expect=403)
    assert call(auditor,path)["total"]==0
    now = datetime.now(timezone.utc)
    month = now.astimezone(timezone(timedelta(hours=9))).date().replace(day=1).isoformat()
    base=sample_quote(now,month)

    def compare(body, selected, reason=None, index=1):
        result = call(owner,path,"POST",body)
        assert result["simulationOnly"] and result.get("selected")==selected, result["rows"]
        if reason:
            assert result["rows"][index]["excluded"]==reason, result["rows"]
        return result

    call(auditor,path,"POST",base,403)
    first = compare(base,"Y","gpu",2)
    assert [r.get("totalYen") for r in first["rows"]]==[20,15,None]
    url = path+"/"+first["id"]
    assert call(auditor,url)==first
    call(reader,url,expect=403)
    call(reader,path,"POST",base,403)
    call(owner,path+"?before=0",expect=400)
    assert any(x["entry"]["action"]=="cloud.simulate" and x["entry"]["target"]==first["id"]
               for x in call(auditor,project+"/journal")["rows"])
    other = "/"+call(owner,"","POST",dict(name="別見積"))["id"]
    call(owner,other+"/cloud/quotes/"+first["id"],expect=404)
    revised = deepcopy(base)
    revised["previous"] = first["id"]
    revised["offers"][1]["rate"]["software"] = 8
    second = compare(revised,"X")
    assert second["rows"][1]["totalYen"]==23 and second["id"]!=first["id"]
    revised["offers"][1]["scope"]["region"]="elsewhere"
    call(owner,path,"POST",revised,409)
    for group,field,value,reason in [
            ("fit","capacity",False,"capacity"),("fit","tested",False,"unverified"),
            ("fit","exportAllowed",False,"scope"),("fit","quota",False,"capacity"),
            ("fit","interactive",False,"capability"),("scope","purchase","spot","policy"),
            ("rate","retry",1,"policy"),("rate","tax","excluded","basis"),
            ("rate","ai",None,"price"),("rate","videoStorage",None,"price"),
            ("rate","currency","EUR","basis"),("rate","stepSeconds",0,"price"),
            ("rate","minimumSeconds",None,"price"),("rate","windowsIncluded",None,"price")]:
        req = deepcopy(base)
        req["offers"][1][group][field]=value
        if group=="scope":
            call(owner,path,"POST",dict(req,previous=first["id"]),409)
        else:
            req["previous"] = first["id"]
        result = compare(req,"X",reason)
        if reason in ("basis","price"):
            assert result["incomplete"]
    req = deepcopy(base)
    for item in req["offers"]:
        item["rate"]["expires"]=now.isoformat()
    assert compare(req,None,"expired")["incomplete"]
    req = deepcopy(base)
    req["fxAt"]=(now-timedelta(hours=1)).isoformat()
    compare(req,None,"basis")
    req = deepcopy(base)
    req["offers"][1]["rate"]["computePerMinute"]=4
    compare(req,"Y")
    req["offers"][1].update(seconds=600,upperSeconds=600,priority=0)
    req["offers"][1]["rate"]["computePerMinute"]=2
    compare(req,"Y")
    req["offers"].reverse()
    compare(req,"Y")
    req["offers"][1]["priority"]=1
    compare(req,"X")
    req = deepcopy(base)
    req["demand"].update(manual="Y",count=3)
    y = req["offers"][1]
    y.update(seconds=61,upperSeconds=181)
    y["rate"].update(minimumSeconds=121,stepSeconds=60,currency="USD",computePerMinute=.02,
                     windowsIncluded=False,windowsPerMinute=.01,videoTransfer=.02,videoStorage=.03,
                     diskImage=.01,ipTransfer=.01,ai=.01)
    result = compare(req,"Y","manual",0)["rows"][1]
    assert (result["billedSeconds"],result["trialYen"],result["totalYen"],result["upperYen"])==(180,25.5,76.5,90)
    req["ledger"].update(settled=2900,pending=5,reserved=5)
    compare(req,"Y")
    req["ledger"]["reserved"]=6
    compare(req,None,"monthlyCap")
    req["ledger"]["pending"]=None
    compare(req,None,"ledger")
    req["ledger"].update(pending=0,idle=False)
    compare(req,None,"busy")
    req["ledger"].update(idle=True,settled=0)
    y["fit"]["capacity"]=False
    compare(req,None,"capacity")
    y["fit"]["capacity"]=True
    y["rate"]["windowsPerMinute"]=None
    compare(req,None,"price")
    y["rate"].update(windowsPerMinute=0,software=4)
    compare(req,None,"trialCap")
    y["upperSeconds"]=1801
    compare(req,None,"deadline")
    req["demand"]["cloudAllowed"]=False
    compare(req,None,"local")
    call(owner,path,"POST",dict(base,offers=base["offers"]*2),400)
    print("PASS A08 simulated Windows quotes, refresh, scopes, manual, FX, costs, caps and audit",flush=True)

    from price_matrix_test import exercise_prices
    replaced = exercise_prices(port, tls, project, owner)
    events = [row["entry"] for row in call(auditor,project+"/journal")["rows"]]
    assert sum(e["action"]=="cloud.rehearsal.capacity" and e["target"]==replaced for e in events)==1
    print("PASS auditor finds exactly one capacity replacement",flush=True)
    import os
    rates = project+"/cloud/rates"
    call(reader,rates,expect=403)
    public = call(auditor,rates)
    assert public["referenceOnly"] and public["catalogs"]==call(owner,rates)["catalogs"]
    if os.getenv("DG_TEST_PUBLIC_RATES")=="1":
        from pathlib import Path
        import json
        for catalog in public["catalogs"]:
            provider = catalog["provider"]
            if provider=="gcp":
                assert catalog["state"]=="unconfigured" and not catalog["rows"]
                continue
            source = json.loads((Path(os.environ["DG_PUBLIC_RATES_DIR"])/(provider+".json")).read_text())
            expected = {(area["region"],sku):float(rate["usd"]) for area in source["areas"]
                        for sku,rate in area["rates"].items()
                        if rate["unit"]=="Hrs" or rate["unit"]=="1 Hour" and sku.startswith("Standard_")}
            assert expected and catalog["state"] in ("available","partial","expired"), provider
            observed = {(item["region"],item["sku"]):item["usdPerHour"] for item in catalog["rows"]
                        if item.get("usdPerHour") is not None}
            assert expected==observed,provider
        print("PASS mounted Windows public rates match local catalogs, no GCP price invented",flush=True)
    if os.getenv("DG_WORK_UI")=="1":
        import json, subprocess
        from pathlib import Path
        call(owner, project + "/workspace-display", "PUT", dict(revision=0, level=0, extras=["cloud"]))
        subprocess.run(["node","ops/cloud_quote_ux.cjs"],check=True,
            env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
            input=json.dumps(dict(port=int(port),owner=owner,auditor=auditor)).encode())

    def history_ids():
        ids = []
        cursor = path
        while cursor:
            page = call(auditor,cursor)
            ids.extend(item["id"] for item in page["items"])
            cursor = path+"?before="+str(page["next"]) if page.get("next") else None
        assert len(set(ids))==len(ids)==page["total"] and ids[-1]==first["id"]
        return ids

    from trial_reservation_test import exercise_reservations
    check_reservations=exercise_reservations(call,owner,auditor,reader,project,other,base,port,tls)
    saved = history_ids()
    def persisted():
        assert history_ids()==saved
        check_reservations()
        assert call(auditor,url)==first
        assert call(owner,path+"/"+second["id"])==second
        print("PASS immutable cloud comparisons after restart",flush=True)
    return persisted


def sample_launch_checks(**changes):
    checks=dict(canCreate=True,canInspect=True,canDelete=True,workSeconds=30,recoverySeconds=30)
    return dict(checks,**changes)


def sample_quote(now,month):
    def offer(name, provider, price, seconds, gpu=True):
        scope = dict(id=name,provider=provider,account="demiglace-trial",region="test",sku="vm",
                     image="windows-test",purchase="onDemand")
        fit = dict(connected=True,approvedRegion=True,exportAllowed=True,licensed=True,tested=True,
                   windows="test",architecture="x64",cpu=4,memoryMiB=4096,gpu=gpu,debugger=True,
                   interactive=True,capacity=True,quota=True)
        rate = dict(source="synthetic",currency="JPY",tax="included",asOf=now.isoformat(),
                    expires=(now+timedelta(minutes=12)).isoformat(),minimumSeconds=0,stepSeconds=60,
                    computePerMinute=price,windowsIncluded=True,windowsPerMinute=80,software=0,
                    diskImage=0,ipTransfer=0,videoTransfer=0,videoStorage=0,retry=0,ai=0)
        return dict(scope=scope,fit=fit,rate=rate,timingSource="assumption",seconds=seconds,
                    upperSeconds=seconds,priority=1)

    base = dict(demand=dict(count=1,deadline=(now+timedelta(hours=3)).isoformat(),windows="test",
                            architecture="x64",cpu=2,memoryMiB=4096,gpu=True,debugger=True,cloudAllowed=True),
                ledger=dict(month=month,settled=0,pending=0,reserved=0,idle=True,cleanupConfirmed=True),
                offers=[offer("X","aws",2,600),offer("Y","azure",3,300),offer("Z","gcp",1,60,False)],
                fxAt=now.isoformat(),yenPerUnit=dict(JPY=1,USD=150),tax="included")
    return base
