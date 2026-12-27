"""Compare captured public meters with the local Web API. Never refresh snapshot timestamps."""
import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D, ROUND_CEILING
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

import gcp_rates as g
from aws_transfer_test import setup_project


def expected(catalogs):
    result={}
    for provider,catalog in catalogs.items():
        for area in catalog["areas"]:
            rates={k:D(v["usd"]) for k,v in area["rates"].items()}
            if provider=="gcp":
                hourly={"e2-standard-2":2*rates["cpu"]+8*rates["ram"]+2*rates["windows"]}
                monthly,ip=128*rates["disk"],rates["ip"]
            elif provider=="azure":
                hourly={"Standard_D2s_v5":rates["Standard_D2s_v5"]}
                monthly,ip=rates["E10"],rates["IPv4"]
            else:
                hourly={sku:rates[sku] for sku in ("m6i.large","m7i.large")}
                monthly,ip=128*rates["gp3"],D(".005")
            disk=(monthly/672).quantize(D(".00000001"),rounding=ROUND_CEILING)
            for sku,price in hourly.items():
                key=(provider,area["region"],sku)
                assert key not in result
                result[key]=(price/2+disk+ip+D(".13"))*330
    assert len(result)==16
    return result


def exercise(compose,base,catalogs):
    _,_,web,api,project,_,_=setup_project(compose,base)
    url=project+"/cloud/reference-quotes"
    sample=dict(minutes=30,count=2,yenPerUsd=150,taxPercent=10,awsIp=.005,
                awsTransfer=.1,azureTransfer=.1,gcpTransfer=.1,videoStorage=.01,other=.02,usedYen=0)
    try:
        totals=expected(catalogs)
        original=api(url,"POST",sample)
        assert original["simulationOnly"] and original["incomplete"]
        observed={}
        for offer,row in zip(original["input"]["offers"],original["rows"],strict=True):
            s=offer["scope"]
            key=s["provider"],s["region"],s["sku"]
            assert not row.get("excluded"),(key,row.get("excluded"))
            assert key not in observed and row["id"]==s["id"]
            assert D(str(row["totalYen"]))==totals[key]==D(str(row["upperYen"])),key
            observed[key]=row["id"]
            print(*key,totals[key],flush=True)
        assert observed.keys()==totals.keys()
        def verify(quote,prices):
            best=min(prices,key=lambda k:(prices[k],observed[k]))
            assert quote["selected"]==observed[best]
            print("PASS selected",best,prices[best],flush=True)
            return best[0]
        winner=verify(original,totals)
        changed=api(url,"POST",dict(sample,**{winner+"Transfer":1}))
        assert verify(changed,{k:v+(297 if k[0]==winner else 0) for k,v in totals.items()})!=winner
        for provider in catalogs:
            verify(api(url,"POST",dict(sample,selection=provider)),{k:v for k,v in totals.items() if k[0]==provider})
        print("PASS all 16 public estimates, provider selection and transfer sensitivity",flush=True)
        # Only age disposable copies. The recorded retrieval times must never be advanced.
        for provider,catalog in catalogs.items():
            at=datetime.fromisoformat(catalog["retrieved"])-timedelta(minutes=20)
            stale=dict(catalog,retrieved=at.isoformat(),expires=(at+timedelta(minutes=15)).isoformat())
            (base/"public"/(provider+".json")).write_text(json.dumps(stale))
            refused=api(url,"POST",dict(sample,selection=provider))
            assert not refused.get("selected")
            assert all(r.get("excluded")=="expired" for r in refused["rows"] if r["id"].startswith(provider+"-"))
        assert not api(url,"POST",sample).get("selected")
        assert api(project+"/cloud/quotes/"+original["id"])==original
        print("PASS expired rates excluded, saved quote unchanged",flush=True)
    finally:
        web.close()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("selection",type=Path)
    parser.add_argument("meters",type=Path)
    parser.add_argument("start",nargs="?",type=datetime.fromisoformat,help="Legacy raw list only")
    args=parser.parse_args()
    capture=g.read_json(args.meters)
    if isinstance(capture,dict):
        if args.start is not None:
            parser.error("Cannot override captured retrieval time")
        args.start=datetime.fromisoformat(capture["start"])
        rows=capture["rows"]
    else:
        rows=capture
    if not __debug__ or not args.start or not args.start.tzinfo or args.start.timestamp()>args.meters.stat().st_mtime:
        raise ValueError("Require assertions and a retrieval start no later than capture")
    reviewed=g.read_json(args.selection)
    wanted=g.approved_uses(reviewed)
    g.check_review(list(g.candidates(rows)),wanted)
    catalogs={p:g.read_json(args.source/(p+".json")) for p in ("aws","azure")}
    catalogs["gcp"]=g.collect(rows,reviewed,args.start)
    now=datetime.now(timezone.utc)
    for name,catalog in catalogs.items():
        if not timedelta(0)<=now-datetime.fromisoformat(catalog["retrieved"])<timedelta(minutes=15):
            raise ValueError("Snapshot outside comparison window: "+name)
    project="dgthree"+uuid4().hex
    with TemporaryDirectory() as tmp:
        base=Path(tmp)
        folder=base/"public"
        folder.mkdir()
        for name,catalog in catalogs.items():
            (folder/(name+".json")).write_text(json.dumps(catalog))
        def compose(*args):
            return subprocess.check_output(["docker","compose","-p",project,"-f","compose.yaml",
                "-f","compose.public-rates.yaml",*args],cwd=Path(__file__).resolve().parents[1],
                env=dict(os.environ,DEMIGLACE_PORT="0",DG_PUBLIC_RATES_DIR=str(folder),
                         DG_GCP_REVIEWED_IDS=json.dumps(g.web_ids(wanted))),encoding="utf8").strip()
        try:
            compose("up","--build","--wait","--wait-timeout","90")
            exercise(compose,base,catalogs)
        finally:
            compose("down","-v","--rmi","local")


if __name__=="__main__":
    main()
