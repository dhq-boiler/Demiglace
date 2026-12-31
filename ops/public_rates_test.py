"""Check reference-only meter files in an isolated local Compose project."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from aws_transfer_test import setup_project


def crosses_month(now, minutes):
    local=now.astimezone(timezone(timedelta(hours=9)))
    return local.month!=(local+timedelta(minutes=minutes)).month


@contextmanager
def price_clock(base, now):
    # Two 30-minute trials must fit in one budget month. Allow an hour for fixture setup.
    if not crosses_month(now,120):
        yield [], datetime
        return

    import azure_rates, gcp_rates_test
    class PriceTime(datetime):
        @classmethod
        def now(cls,tz=None):
            return super().now(tz)+timedelta(hours=2)

    # Only the disposable web image reads the shifted clock. Keep the pricing rules,
    # session expiry, TLS and host clocks intact. quote_month_test covers the cutoff.
    source=Path(__file__).resolve().parents[1]
    before,after=(source/"Dockerfile").read_text(encoding="utf-8").split("RUN dotnet publish src ")
    dockerfile=before+"""RUN sed -i 's/var now=DateTimeOffset[.]UtcNow;/var now=DateTimeOffset.UtcNow.AddHours(2);/' src/PublicEstimate.cs src/PublicRates.cs
RUN dotnet publish src """+after
    overlay=base/"rates-clock.json"
    build={"dockerfile_inline":dockerfile.replace("$","$$")}
    overlay.write_text(json.dumps({"services":{"web":{"build":build}}}),encoding="utf-8")
    with patch.object(azure_rates,"datetime",PriceTime), patch.object(gcp_rates_test,"datetime",PriceTime):
        yield ["-f",str(overlay)], PriceTime


def exercise(compose, base, source, clock=datetime):
    folder=base/"public"
    url,cert,web,api,project,reader,owner=setup_project(compose,base)
    path=project+"/cloud/rates"

    def states():
        return {entry["provider"]:entry["state"] for entry in api(path)["catalogs"]}

    def check_rate_times(file, sku):
        original=file.read_bytes()
        provider=file.stem
        before=states()
        assert before[provider] in ("partial","available")
        def check(data, expected):
            file.write_text(json.dumps(data))
            actual=states()
            assert actual=={**before,provider:expected}, (provider,expected,actual)

        data=json.loads(original)
        price=data["areas"][0]["rates"][sku]
        if provider!="gcp":
            price["end"]=data["expires"]
        fields=[(data,"retrieved"),(data,"expires")]
        if provider!="aws":
            fields.append((price,"effective"))
        if provider!="gcp":
            fields.append((price,"end"))
        try:
            for entry,key in fields:
                valid=entry[key]
                stamp=datetime.fromisoformat(valid)
                entry[key]=stamp.astimezone(timezone(timedelta(hours=9))).isoformat()
                check(data,before[provider])
                entry[key]=stamp.astimezone(timezone.utc).replace(tzinfo=None).isoformat()
                check(data,"invalid")
                entry[key]=valid
            if provider=="aws":
                data["expires"]=data["retrieved"]
                check(data,"invalid")
                data["expires"]=price["end"]
                price["end"]=data["retrieved"]
                check(data,"invalid")
        finally:
            file.write_bytes(original)
        assert states()==before
        print("PASS",provider,"catalog times require a zone, respect expiry and isolate other providers",flush=True)

    try:
        api(path,user=reader,expect=403)
        server=datetime.fromisoformat(api(path)["at"])
        assert abs((server-clock.now(timezone.utc)).total_seconds())<30 and not crosses_month(server,60)
        print("PASS pricing fixture fits a full hour in one JST month",server.isoformat(),flush=True)
        assert set(states().values())=={"unconfigured"}
        estimates=project+"/cloud/reference-quotes"
        sample=dict(minutes=30,count=2,yenPerUsd=150,taxPercent=10,awsIp=.005,awsTransfer=.1,
                    azureTransfer=.2,videoStorage=.01,other=.02,usedYen=0)
        api(estimates,"POST",sample,expect=409)
        api(estimates,"POST",sample,expect=403,user=reader)
        aws=folder/"aws.json"
        az=folder/"azure.json"
        aws.write_bytes((source/"aws.json").read_bytes())
        az.write_bytes((source/"azure.json").read_bytes())
        assert states()["aws"] in ("partial","expired")
        assert states()["azure"] in ("available","partial","expired")
        print("PASS no files and loaded catalogs",flush=True)
        original=json.loads(az.read_bytes())
        for region,sku,fields in [(0,"Standard_B2s",("skuId","meterId")),
                                  (1,"Standard_D2s_v5",("skuId","meterId")),
                                  (1,"Standard_D2s_v5",("meterId",)),
                                  (1,"Standard_D2s_v5",("skuId",))]:
            altered=json.loads(az.read_bytes())
            for field in fields:
                altered["areas"][0]["rates"]["Standard_D2s_v5"][field]=original["areas"][region]["rates"][sku][field]
            az.write_text(json.dumps(altered))
            assert states()["azure"]=="invalid"
            refused=api(estimates,"POST",dict(sample,selection="azure"))
            assert not refused.get("selected") and len(refused["rows"])==8
            assert all(o["scope"]["provider"]=="aws" for o in refused["input"]["offers"])
            az.write_bytes((source/"azure.json").read_bytes())
        print("PASS Azure VM SKU and meter swaps across sizes and regions rejected without fallback",flush=True)
        for file,provider,cases in (
            (aws,"aws",[("m6i.large",0,"m7i.large"),("m7i.large",1,"m7i.large"),
                        ("gp3",1,"gp3"),("m6i.large",0,"gp3")]),
            (az,"azure",[("E10",1,"E10"),("IPv4",1,"IPv4"),("IPv4",0,"Standard_D2s_v5")])):
            raw=file.read_bytes()
            for target,index,source_key in cases:
                altered=json.loads(raw)
                meter=altered["areas"][0]["rates"][target]
                swapped=altered["areas"][index]["rates"][source_key]
                for key in (["rateCode"] if provider=="aws" else ["skuId","meterId"]):
                    meter[key]=swapped[key]
                file.write_text(json.dumps(altered))
                assert states()[provider]=="invalid"
                rejected=api(estimates,"POST",dict(sample,selection=provider))
                assert not rejected.get("selected") and rejected["rows"]
                assert all(o["scope"]["provider"]!=provider for o in rejected["input"]["offers"])
                file.write_bytes(raw)
        print("PASS AWS compute and disk, Azure disk and IPv4 meter substitutions rejected",flush=True)
        subprocess.run(["node","ops/public_rates_ux.cjs"],check=True,
            env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
            input=json.dumps(dict(url=url.removesuffix("/api/projects"),owner=owner)).encode())
        from decimal import Decimal as D, ROUND_CEILING
        for field in ("yenPerUsd","other","usedYen","taxPercent","azureTransfer","awsIp"):
            api(estimates,"POST",dict(sample,**{field:None}),expect=400)
        saved=api(estimates,"POST",sample)
        assert saved["simulationOnly"] and saved["incomplete"] and len(saved["rows"])==12
        assert saved["publicBasis"]["assumptions"]==sample
        assert not any(o["fit"]["tested"] or o["fit"]["connected"] for o in saved["input"]["offers"])
        verified=[]
        for offer,row in zip(saved["input"]["offers"],saved["rows"],strict=True):
            if row.get("excluded")=="expired":
                continue
            scope=offer["scope"]
            is_aws=scope["provider"]=="aws"
            area=next(a for a in json.loads((aws if is_aws else az).read_bytes())["areas"]
                      if a["region"]==scope["region"])
            rates=area["rates"]
            monthly=D(rates["gp3"]["usd"])*128 if is_aws else D(rates["E10"]["usd"])
            disk=(monthly/672).quantize(D(".00000001"),rounding=ROUND_CEILING)
            ip=D(".005") if is_aws else D(rates["IPv4"]["usd"])
            expected=(D(rates[scope["sku"]]["usd"])/2+disk+ip+D(".03")+D(".1" if is_aws else ".2"))*330
            assert abs(D(str(row["totalYen"]))-expected)<D(".000001")
            verified.append((expected,scope["id"],scope["sku"]))
            meter=saved["publicBasis"]["meters"][scope["id"]]
            assert meter["disk"]["reference"]==(rates["gp3"]["rateCode"] if is_aws else rates["E10"]["meterId"])
            if not is_aws:
                assert meter["ip"]["reference"]==rates["IPv4"]["meterId"]
            assert offer["rate"]["source"]==rates[scope["sku"]]["rateCode" if is_aws else "meterId"]
        if saved.get("selected"):
            assert api(estimates,"POST",dict(sample,usedYen=3000)).get("selected") is None
            assert api(estimates,"POST",dict(sample,other=10)).get("selected") is None
            if all(not row.get("excluded") for row in saved["rows"]):
                assert len(verified)==12 and saved["selected"]==min(verified)[1]
                print("PUBLIC REFERENCE",sorted(verified),flush=True)
                assert saved["selected"].startswith("aws-")
                flip=api(estimates,"POST",dict(sample,awsTransfer=1))
                assert flip["selected"].startswith("azure-")
                print("PASS twelve public yen estimates and transfer-cost reversal",flush=True)
        azure=json.loads(az.read_bytes())
        missing=json.loads(az.read_bytes())
        del missing["areas"][0]["rates"]["E10"]
        missing["areas"][0]["missing"]=["E10"]
        az.write_text(json.dumps(missing))
        result=api(estimates,"POST",sample)
        assert next(r for r in result["rows"] if r["id"]=="azure-japaneast")["excluded"]=="price"
        assert api(project+"/cloud/quotes/"+saved["id"])==saved
        azure["retrieved"]=(clock.now(timezone.utc)+timedelta(hours=1)).isoformat()
        azure["expires"]=(datetime.fromisoformat(azure["retrieved"])+timedelta(minutes=15)).isoformat()
        az.write_text(json.dumps(azure))
        assert states()["azure"]=="invalid"
        aws_data=json.loads(aws.read_bytes())
        aws_data["retrieved"]=(clock.now(timezone.utc)-timedelta(minutes=20)).isoformat()
        aws.write_text(json.dumps(aws_data))
        assert states()==dict(aws="expired",azure="invalid",gcp="unconfigured")
        expired=api(estimates,"POST",sample)
        assert not expired.get("selected") and all(r["excluded"]=="expired" for r in expired["rows"])
        print("PASS missing assumptions, permissions, missing disk, expiry, unchanged stored rates",flush=True)
        az.write_bytes(b"broken")
        assert states()["azure"]=="invalid"
        assert not api(path)["catalogs"][1]["rows"]
        az.write_bytes((source/"azure.json").read_bytes())
        valid=states()["azure"]
        for field,value in [("vcpu",1),("vcpu","2"),("memory","4 GiB"),("memory",None)]:
            altered=json.loads((source/"aws.json").read_bytes())
            meter=altered["areas"][0]["rates"]["m6i.large"]
            if value is None:
                del meter[field]
            else:
                meter[field]=value
            aws.write_text(json.dumps(altered))
            assert states()==dict(aws="invalid",azure=valid,gcp="unconfigured")
            assert not api(path)["catalogs"][0]["rows"]
            refused=api(estimates,"POST",dict(sample,selection="aws"))
            assert not refused.get("selected") and refused["publicBasis"]["catalogStates"]["aws"]=="invalid"
            assert all(o["scope"]["provider"]=="azure" for o in refused["input"]["offers"])
        print("PASS EC2 CPU and memory mismatch or missing, AWS quote refused, Azure isolated",flush=True)
        for field,value in [("unit","GB"),("usd","0"),("usd","-1"),("rateCode","wrong")]:
            aws_data["areas"][0]["rates"]["t3.medium"][field]=value
            aws.write_text(json.dumps(aws_data))
            assert states()==dict(aws="invalid",azure=valid,gcp="unconfigured")
            aws_data=json.loads((source/"aws.json").read_bytes())
        aws.write_bytes(b"x"*262145)
        assert states()["aws"]=="invalid"
        print("PASS stale, future, corrupt, oversized, meter, unit, price and provider isolation",flush=True)
        # The live snapshots expire. Keep the budget boundaries reproducible with synthetic prices.
        now=clock.now(timezone.utc)-timedelta(seconds=30)
        for file in (aws,az):
            data=json.loads((source/file.name).read_bytes())
            data["retrieved"]=now.isoformat()
            data["expires"]=(now+timedelta(minutes=15)).isoformat()
            for area in data["areas"]:
                for sku,meter in area["rates"].items():
                    meter["usd"]={"gp3":"0.0525","E10":"6.72","IPv4":"0.01"}.get(sku,"2")
                    meter["effective"]="2020-01-01" if file==aws else "2020-01-01T00:00:00Z"
                    meter["end"]=None
            file.write_text(json.dumps(data))
        check_rate_times(aws,"t3.medium")
        check_rate_times(az,"Standard_D2s_v5")
        original_azure=az.read_bytes()
        from azure_rates_test import synthetic_prices
        marked_azure=synthetic_prices(compare_spot=False)
        az.write_text(json.dumps(marked_azure))
        assert states()["azure"]=="available"
        valid_request=dict(sample,selection="azure",minutes=1,count=1)
        prior=api(estimates,"POST",valid_request)
        assert prior["selected"].startswith("azure-")
        assert len([row for row in prior["rows"] if row["id"].startswith("azure-")])==4
        partial=json.loads(json.dumps(marked_azure))
        observed=clock.now(timezone.utc)-timedelta(minutes=1)
        partial.update(retrieved=observed.isoformat(),expires=(observed+timedelta(minutes=15)).isoformat())
        del partial["areas"][0]["rates"]["E10"]
        partial["areas"][0]["missing"]=["E10"]
        partial["areas"][1]["rates"]["IPv4"]["end"]=(observed+timedelta(seconds=20)).isoformat()
        az.write_text(json.dumps(partial))
        assert states()["azure"]=="partial", states()
        by_id={r["id"]:r for r in api(estimates,"POST",valid_request)["rows"]}
        assert by_id["azure-japaneast"]["excluded"]=="price"
        assert by_id["azure-japanwest"]["excluded"]=="expired"
        assert not by_id["azure-eastus"].get("excluded")
        subprocess.run(["node","ops/public_rates_ux.cjs"],check=True,timeout=60,
            env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
            input=json.dumps(dict(url=url.removesuffix("/api/projects"),owner=owner,azurePartial=True)).encode())
        print("PASS missing E10 and expired IPv4 exclude only the two affected Azure regions",flush=True)
        az.write_text(json.dumps(synthetic_prices(compare_spot=True)))
        assert states()["azure"]=="invalid"
        assert not api(estimates,"POST",valid_request).get("selected")
        print("PASS all four Azure regions from collector accepted, separate Spot report refused",flush=True)
        for level,extra in [("catalog",dict(purchase="Spot")),("catalog",dict(spotPrices=[])),
                            ("area",dict(purchase="Reservation")),("area",dict(missing=["E10"])),
                            ("vm",dict(purchase="Spot")),("vm",dict(meterName="D2s v5 Spot")),
                            ("vm",dict(os="Linux")),("disk",dict(purchase="Spot")),
                            ("ip",dict(priority="Spot")),("rate",{"Standard_D2s_v5 Spot":{}}),
                            ("url",None),("region",None),("filter",None)]:
            altered=json.loads(original_azure) if level=="catalog" else json.loads(json.dumps(marked_azure))
            area=altered["areas"][0]
            rates=area["rates"]
            if level=="url":
                area["urls"][0]+="&purchase=Spot"
            elif level=="region":
                area["urls"][1]=altered["areas"][1]["urls"][1]
            elif level=="filter":
                area["urls"][2]=area["urls"][1]
            else:
                target={"catalog":altered,"area":area,"vm":rates["Standard_D2s_v5"],
                        "disk":rates["E10"],"ip":rates["IPv4"],"rate":rates}[level]
                target.update(extra)
            az.write_text(json.dumps(altered))
            assert states()["azure"]=="invalid", (level,extra,states())
            assert not api(path)["catalogs"][1]["rows"]
            refused=api(estimates,"POST",valid_request)
            assert not refused.get("selected") and refused["publicBasis"]["catalogStates"]["azure"]=="invalid"
            assert {o["scope"]["provider"] for o in refused["input"]["offers"]}=={"aws"}
        assert api(project+"/cloud/quotes/"+prior["id"])==prior
        az.write_bytes(original_azure)
        assert states()["azure"]=="available"
        print("PASS Azure Spot, conflicting missing meters and wrong filters refused without fallback or history changes",flush=True)
        original_aws=json.loads(aws.read_bytes())
        marked=dict(original_aws,purchase="OnDemand")
        aws.write_text(json.dumps(marked))
        valid_aws=states()["aws"]
        assert valid_aws in ("partial","available")
        for level,extra in [("catalog",dict(purchase="Spot")),("area",dict(historicalOnly=True)),
                            ("vm",dict(purchase="Spot")),("disk",dict(source="ec2:DescribeSpotPriceHistory")),
                            ("vm",dict(intervals=[])),("vm",dict(MarketOption="Spot"))]:
            altered=json.loads(json.dumps(marked))
            region=altered["areas"][0]
            target={"catalog":altered,"area":region,"vm":region["rates"]["m6i.large"],"disk":region["rates"]["gp3"]}[level]
            target.update(extra)
            aws.write_text(json.dumps(altered))
            assert states()["aws"]=="invalid", (level,extra)
            assert not api(path)["catalogs"][0]["rows"]
            refused=api(estimates,"POST",dict(sample,selection="aws"))
            assert not refused.get("selected") and refused["publicBasis"]["catalogStates"]["aws"]=="invalid"
            assert {o["scope"]["provider"] for o in refused["input"]["offers"]}=={"azure"}
        aws.write_text(json.dumps(original_aws))
        assert states()["aws"]==valid_aws
        print("PASS mixed Spot history rejected at catalog, region, instance and disk without fallback",flush=True)
        fixed=dict(sample,yenPerUsd=100,taxPercent=0,awsIp=.01,awsTransfer=0,azureTransfer=0,
                   videoStorage=0,other=3.98,usedYen=2000)
        fractional=api(estimates,"POST",dict(fixed,minutes=1,count=3,yenPerUsd=1,other=0,usedYen=0))
        assert all(row["totalYen"]==.16 and row["upperYen"]==.16 for row in fractional["rows"])
        assert all(row["requiredYen"]==3 for row in fractional["rows"])
        constrained=dict(fixed,minutes=1,count=3,yenPerUsd=1,other=0,usedYen=2997)
        assert api(estimates,"POST",constrained)["selected"]
        over=api(estimates,"POST",dict(constrained,usedYen=2997.00000001))
        assert not over.get("selected") and all(row["excluded"]=="monthlyCap" for row in over["rows"])
        assert api(project+"/cloud/quotes/"+over["id"])==over
        print("PASS 0.16 yen quote needs three one-yen holds at monthly cap",flush=True)
        limit=api(estimates,"POST",fixed)
        assert not crosses_month(datetime.fromisoformat(limit["at"]),fixed["minutes"]*fixed["count"])
        assert len(limit["rows"])==12 and limit["selected"]
        assert all(r["trialYen"]==500 and r["totalYen"]==1000 for r in limit["rows"])
        for change,reason in [({"other":3.98000001},"trialCap"),({"usedYen":2000.01},"monthlyCap")]:
            over=api(estimates,"POST",dict(fixed,**change))
            assert not over.get("selected") and all(r["excluded"]==reason for r in over["rows"])
        api(project+"/cloud/quotes","POST",dict(limit["input"],previous=limit["id"]),expect=409)
        print("PASS synthetic public-rate boundaries, no substitution via manual quote API",flush=True)
        def timed(**changes):
            return api(estimates,"POST",dict(fixed,**changes))
        def refresh(prior,**kwargs):
            return api(estimates+"/"+prior["id"]+"/refresh","POST",{},**kwargs)
        refresh(limit,user=reader,expect=403)
        refresh({"id":str(uuid4())},expect=404)
        assert "aiPerTrial" not in limit["publicBasis"]["assumptions"]
        assert all(o["rate"]["ai"]==0 for o in limit["input"]["offers"])
        for invalid in [{"aws":-1},{"azure":10001},{"gcp":.000000001},{"other":0}]:
            api(estimates,"POST",dict(fixed,aiPerTrial=invalid),expect=400)
        variable=dict(aws=.2,azure=0)
        ai=timed(aiPerTrial=variable,other=0,deadlineMinutes=90)
        assert ai["selected"].startswith("azure-")
        for row in ai["rows"]:
            assert row["totalYen"]==(244 if row["id"].startswith("aws-") else 204)
        again=refresh(ai)
        assert again["rows"]==ai["rows"] and again["publicBasis"]["assumptions"]["aiPerTrial"]==variable
        assert api(project+"/cloud/quotes/"+ai["id"])==ai
        unknown=timed(aiPerTrial={"aws":None,"azure":0})
        assert unknown["selected"].startswith("azure-")
        assert all(r["excluded"]=="price" for r in unknown["rows"] if r["id"].startswith("aws-"))
        assert not timed(aiPerTrial={}).get("selected")
        for fee,spent,reason in [(0,2000,None),(.00000001,2000,"trialCap"),(0,2000.01,"monthlyCap")]:
            result=timed(aiPerTrial={"aws":fee},usedYen=spent,selection="aws")
            assert all(r.get("excluded")==reason for r in result["rows"] if r["id"].startswith("aws-"))
        print("PASS separate AI assumptions: totals, ranking, unknown vs zero, caps, saved refresh and legacy",flush=True)
        baseline=aws.read_bytes()
        catalog=json.loads(baseline)
        area=catalog["areas"][0]
        region="aws-"+area["region"]
        newer=region+"-m7i-large"
        assert timed(selection=region)["selected"]==region
        pinned=timed(selection=region,deadlineMinutes=90)
        assert pinned["selected"]==region
        area["rates"]["m7i.large"]["usd"]="1"
        aws.write_text(json.dumps(catalog))
        changed=refresh(pinned)
        assert changed["selected"]==newer and changed["input"]["previous"]==pinned["id"]
        assert changed["simulationOnly"] and changed["incomplete"]
        assert changed["publicBasis"]["assumptions"]==pinned["publicBasis"]["assumptions"]
        for field in ("fxAt","ledger","demand","yenPerUnit"):
            assert changed["input"][field]==pinned["input"][field]
        assert api(project+"/cloud/quotes/"+pinned["id"])==pinned
        cheaper=timed(selection=region)
        assert cheaper["selected"]==newer and timed()["selected"]==newer
        assert {r["id"]:r["totalYen"] for r in cheaper["rows"] if not r.get("excluded")}=={region:1000,newer:900}
        assert cheaper["publicBasis"]["meters"][newer]["hourly"]==1
        assert timed(selection="azure")["selected"].startswith("azure-")
        del area["rates"]["m7i.large"]
        aws.write_text(json.dumps(catalog))
        fallback=timed(selection=region)
        assert fallback["selected"]==region
        assert next(r for r in fallback["rows"] if r["id"]==newer)["excluded"]=="price"
        del area["rates"]["m6i.large"]
        aws.write_text(json.dumps(catalog))
        assert not timed(selection=region).get("selected")
        unavailable=refresh(changed)
        assert not unavailable.get("selected") and unavailable["input"]["previous"]==changed["id"]
        assert unavailable["input"]["demand"]==pinned["input"]["demand"]
        assert api(project+"/cloud/quotes/"+changed["id"])==changed
        print("PASS public refresh re-prices, preserves scope, FX age, ledger, history and permissions",flush=True)
        aws.write_bytes(baseline)
        assert api(project+"/cloud/quotes/"+cheaper["id"])==cheaper
        print("PASS AWS regional SKU tie, reversal, missing price, region lock and saved evidence",flush=True)
        short=dict(azure=dict(minutes=15,upperMinutes=20))
        scenario=dict(timing=short,azureTransfer=.7,other=0,usedYen=0)
        assert timed(**scenario)["selected"].startswith("aws-")
        exact=timed(**scenario,deadlineMinutes=40)
        assert exact["selected"].startswith("azure-")
        elapsed=refresh(exact)
        assert not elapsed.get("selected")
        assert elapsed["input"]["demand"]==exact["input"]["demand"]
        assert all(r["excluded"]=="deadline" for r in elapsed["rows"])
        assert all(row.get("excluded")=="deadline" for row in exact["rows"] if row["id"].startswith("aws-"))
        assert datetime.fromisoformat(exact["input"]["demand"]["deadline"])-datetime.fromisoformat(exact["at"])==timedelta(minutes=40)
        assert not timed(**scenario,deadlineMinutes=39).get("selected")
        assert not timed(**scenario,deadlineMinutes=40,selection="aws").get("selected")
        assert timed(**scenario,deadlineMinutes=300)["selected"].startswith("aws-")
        for bad in [0,301,1.5]:
            api(estimates,"POST",dict(fixed,deadlineMinutes=bad),expect=400)
        assert api(project+"/cloud/quotes/"+exact["id"])==exact
        print("PASS total deadline: upper times, exact fit, cheaper excluded, no fallback, limits and history",flush=True)
        ranked=timed(priority=["azure-japanwest","aws"])
        assert ranked["selected"]=="azure-japanwest"
        fast=dict(azure=dict(minutes=15,upperMinutes=30))
        feasible=timed(timing=fast,priority=["aws","azure-eastus"])
        assert feasible["selected"]=="azure-eastus"
        row=next(r for r in feasible["rows"] if r["id"]=="azure-eastus")
        assert row["totalYen"]==900 and row["upperYen"]==1000
        tied=timed(timing={"azure":dict(minutes=15,upperMinutes=15)},azureTransfer=.5,
                   priority=["aws","azure-japanwest"])
        assert tied["selected"]=="azure-japanwest" and all(r["totalYen"]==1000 for r in tied["rows"])
        for params,reason in [({"usedYen":2000.01},"monthlyCap"),({"other":4},"trialCap")]:
            cap=timed(timing=fast,**params)
            assert not cap.get("selected")
            assert all(r["excluded"]==reason and r["trialYen"]<500
                       for r in cap["rows"] if r["id"].startswith("azure-"))
        for bad in [dict(priority=["aws","aws"]),dict(priority=["aws-foo"]),dict(priority=[None]),
                    dict(priority=["aws","azure","gcp","aws-us-east-1"]),
                    dict(timing={"aws":None}),dict(timing={"other":dict(minutes=10)}),
                    dict(timing={"azure":dict(minutes=10,upperMinutes=9)}),
                    dict(timing={"aws":dict(minutes=0)}),dict(timing={"gcp":dict(upperMinutes=31)})]:
            api(estimates,"POST",dict(fixed,**bad),expect=400)
        assert api(project+"/cloud/quotes/"+feasible["id"])==feasible
        print("PASS timing ranges, upper trial and monthly caps, time before priority, saved rank and invalid inputs",flush=True)
        from gcp_rates_test import exercise_google
        exercise_google(folder,api,project,sample,url,owner)
        from billing_test import exercise_billing
        catalog=json.loads(baseline)
        for area in catalog["areas"]:
            area["rates"]["m6i.large"]["usd"]="2.1"
        aws.write_text(json.dumps(catalog))
        invoice_quote=timed(priority=["aws"])
        assert invoice_quote["selected"].endswith("-m7i-large")
        aws.write_bytes(baseline)
        exercise_billing(compose,api,project,url,owner,reader,invoice_quote,expired)
        import gcp_rates as g
        from gcp_rates_test import shared_sample
        (folder/"gcp.json").write_text(json.dumps(g.collect(*shared_sample())))
        assert states()["gcp"]=="available"
        check_rate_times(folder/"gcp.json","cpu")
        approval=g.web_ids(g.approved_uses(shared_sample()[1]))
        mixed=g.collect(*shared_sample())
        approval["asia-northeast1/cpu"]="8952-5D4F-2594"
        mixed["areas"][0]["rates"]["cpu"]["meterId"]=approval["asia-northeast1/cpu"]
        (folder/"gcp.json").write_text(json.dumps(mixed))
        compose("up","-d","--no-deps","--wait","web",reviewed=json.dumps(approval))
        assert states()["gcp"]=="invalid" and states()["azure"]!="invalid"
        assert not timed(selection="gcp",gcpTransfer=0).get("selected")
        print("PASS Spot CPU refused even when both regional approval and regular Google rate name its ID",flush=True)
        (folder/"gcp.json").write_text(json.dumps(g.collect(*shared_sample())))
        compose("up","-d","--no-deps","--wait","web",reviewed="")
        assert states()["gcp"]=="invalid" and states()["aws"]!="invalid"
        assert not timed(selection="gcp",gcpTransfer=0).get("selected")
        print("PASS missing independent Google approval blocks only Google",flush=True)
    finally:
        web.close()


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    source=Path(os.environ["DG_PUBLIC_RATES_DIR"]).resolve(strict=True)
    name="dgprices"+uuid4().hex
    with TemporaryDirectory() as temp:
        base=Path(temp)
        (base/"public").mkdir()
        import gcp_rates as g
        from gcp_rates_test import shared_sample
        ids=g.web_ids(g.approved_uses(shared_sample()[1]))
        def compose(*args,reviewed=None):
            return subprocess.check_output(["docker","compose","-p",name,"-f","compose.yaml",
                "-f","compose.public-rates.yaml",*override,*args],cwd=Path(__file__).resolve().parents[1],
                env=dict(os.environ,DEMIGLACE_PORT="0",DG_PUBLIC_RATES_DIR=str(base/"public"),
                         DG_GCP_REVIEWED_IDS=json.dumps(ids) if reviewed is None else reviewed),
                encoding="utf8").strip()
        with price_clock(base,datetime.now(timezone.utc)) as (override,clock):
            try:
                compose("up","--build","--wait","--wait-timeout","90")
                exercise(compose,base,source,clock)
            finally:
                compose("down","-v","--rmi","local")
