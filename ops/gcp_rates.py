"""Collect only reviewed on-demand Compute Engine SKU IDs. No credential discovery."""
import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import requests

SERVICE = "6F81-5844-456A"
URL = f"https://cloudbilling.googleapis.com/v1/services/{SERVICE}/skus"
REGIONS = ("asia-northeast1","asia-northeast2","us-east1","us-west1")
UNITS = {"cpu":"h","ram":"GiBy.h","windows":"h","disk":"GiBy.mo","ip":"h"}


class ReviewError(ValueError):
    """Only fixed labels and validated component names are safe for the CLI."""


def unique_fields(pairs):
    result = dict(pairs)
    if len(result)!=len(pairs):
        raise ReviewError("Duplicate JSON field")
    return result


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=unique_fields)


def pages(session, key):
    token = ""
    seen = set()
    for _ in range(200):
        params = dict(currencyCode="USD",pageSize=5000)
        if token:
            params["pageToken"] = token
        response = session.get(URL,params=params,headers={"X-Goog-Api-Key":key},
                               timeout=(5,45),allow_redirects=False)
        if response.status_code != 200:
            raise ValueError("Catalog request refused")
        page = response.json(object_pairs_hook=unique_fields)
        if not isinstance(page.get("skus"),list) or not page["skus"]:
            raise ValueError("Incomplete page")
        yield from page["skus"]
        token = page.get("nextPageToken","")
        if token=="":
            return
        if not isinstance(token,str) or token in seen:
            raise ValueError("Invalid continuation")
        seen.add(token)
    raise ValueError("Incomplete catalog")


def excluded_purchase(description):
    return bool(re.search(r"\b(spot|preemptible)\b",description,re.IGNORECASE))


def approved_uses(approved):
    if set(approved)!=set(REGIONS):
        raise ReviewError("Expected one approval for each of the four regions")
    wanted = {}
    for region,selection in approved.items():
        if set(selection)!=set(UNITS):
            raise ReviewError(f"Expected cpu, ram, windows, disk and ip for {region}")
        for name,approval in selection.items():
            code = approval["skuId"]
            if (not re.fullmatch(r"[A-Z0-9]{4}(-[A-Z0-9]{4}){2}",code) or
                not isinstance(approval["description"],str) or not approval["description"].strip() or
                excluded_purchase(approval["description"])):
                raise ReviewError(f"Invalid approval: {region}/{name}")
            uses=wanted.setdefault(code,[])
            if uses and uses[0][1]!=name:
                raise ReviewError(f"One SKU assigned to different components: {region}/{name}")
            uses.append((region,name,approval["description"]))
    return wanted


def check_review(choices, wanted):
    if not isinstance(choices,list):
        raise ValueError("Invalid candidate list")
    seen=set()
    for item in choices:
        code=item["skuId"]
        if code not in wanted:
            continue
        if code in seen or item["category"]["usageType"]!="OnDemand":
            raise ReviewError("Duplicate or non-OnDemand candidate")
        seen.add(code)
        regions=item["regions"]
        if not isinstance(regions,list) or len(set(regions))!=len(regions) or not set(regions)<=set(REGIONS):
            raise ReviewError("Invalid candidate regions")
        rule=PAID_TIERS.get(code)
        for region,name,desc in wanted[code]:
            if rule and (rule[0]!=name or item.get("paidFrom")!=rule[3] or desc!=rule[1]):
                raise ReviewError(f"Tier mismatch: {region}/{name}")
            if region not in regions or desc!=item["description"] or item["unit"]!=UNITS[name]:
                raise ReviewError(f"Candidate mismatch: {region}/{name}")
    for code,uses in wanted.items():
        if code not in seen:
            region,name,_=uses[0]
            raise ReviewError(f"Approved SKU absent from review: {region}/{name}")


def web_ids(wanted):
    return {region+"/"+component:code for code,uses in wanted.items() for region,component,_ in uses}


# The account's remaining free allowance is unknown at quote time.
PAID_TIERS={
    "C054-7F72-A02E":("ip","External IP Charge on a Standard VM","IpAddress",744),
    "D973-5D65-BAB2":("disk","Storage PD Capacity","PDStandard",30),
}


def paid_tier(sku,info):
    expr=info["pricingExpression"]
    tiers=expr["tieredRates"]
    rule=PAID_TIERS.get(sku["skuId"])
    if not rule:
        only,=tiers
        return only
    component,description,group,threshold=rule
    free,paid=tiers
    if (sku["description"]!=description or sku["category"].get("resourceGroup")!=group or
        expr["usageUnit"]!=UNITS[component] or
        info.get("aggregationInfo")!=dict(aggregationLevel="ACCOUNT",aggregationInterval="MONTHLY",aggregationCount=1) or
        free.get("startUsageAmount")!=0 or paid.get("startUsageAmount")!=threshold or
        free["unitPrice"]!=dict(currencyCode="USD",units="0",nanos=0)):
        raise ReviewError("Unrecognized free tier")
    return paid


def collect(rows, approved, now):
    wanted=approved_uses(approved)
    rates = {r:{} for r in REGIONS}
    seen = set()
    for sku in rows:
        code = sku["skuId"]
        if code not in wanted:
            continue
        if code in seen or sku["name"]!=f"services/{SERVICE}/skus/{code}" or sku["category"]["usageType"]!="OnDemand":
            raise ValueError("Ambiguous SKU")
        seen.add(code)
        info, = sku["pricingInfo"]
        start = datetime.fromisoformat(info["effectiveTime"])
        expr = info["pricingExpression"]
        tier = paid_tier(sku,info)
        money = tier["unitPrice"]
        nanos = money.get("nanos",0)
        units = money.get("units","0")
        rule=PAID_TIERS.get(code)
        if (not start.tzinfo or start>now or (not rule and tier.get("startUsageAmount",0)!=0) or
            (rule and any(component!=rule[0] for _,component,_ in wanted[code])) or
            money["currencyCode"]!="USD" or type(nanos)!=int or not 0<=nanos<10**9 or
            not re.fullmatch(r"[0-9]{1,7}",units)):
            raise ValueError("Invalid price")
        amount = Decimal(units)+Decimal(nanos)/10**9
        if not 0<amount<=1000000:
            raise ValueError("Out of range")
        for region,name,desc in wanted[code]:
            if (desc!=sku["description"] or expr["usageUnit"]!=UNITS[name] or
                not isinstance(sku["serviceRegions"],list) or
                not (region in sku["serviceRegions"] or sku["serviceRegions"]==["global"])):
                raise ValueError("SKU does not match review")
            rates[region][name]=dict(meterId=code,unit=UNITS[name],usd=format(amount,"f"),effective=start.isoformat())
    return dict(retrieved=now.isoformat(),expires=(now+timedelta(minutes=15)).isoformat(),
                areas=[dict(region=r,url=URL,rates=rates[r]) for r in REGIONS])


def candidates(rows):
    for sku in rows:
        if sku["category"]["usageType"]!="OnDemand" or excluded_purchase(sku["description"]):
            continue
        scope=sku["serviceRegions"]
        if not isinstance(scope,list):
            raise ReviewError("Invalid service regions in catalog")
        regions=[r for r in REGIONS if r in scope or scope==["global"]]
        if not regions or len(sku["pricingInfo"])!=1:
            continue
        expr=sku["pricingInfo"][0]["pricingExpression"]
        if sku["skuId"] in PAID_TIERS:
            paid_tier(sku,sku["pricingInfo"][0])
        elif expr["usageUnit"] not in UNITS.values() or len(expr["tieredRates"])!=1:
            continue
        candidate=dict(skuId=sku["skuId"],description=sku["description"],regions=regions,
                       unit=expr["usageUnit"],category=sku["category"])
        if sku["skuId"] in PAID_TIERS:
            candidate["paidFrom"]=PAID_TIERS[sku["skuId"]][3]
        yield candidate


def main():
    parser=argparse.ArgumentParser()
    commands=parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("--approval",type=Path)
    commands.add_argument("--review",type=Path)
    parser.add_argument("--check-against",type=Path,metavar="CANDIDATES",
                        help="Check --approval offline without fetching or publishing prices")
    parser.add_argument("--directory",type=Path)
    parser.add_argument("--capture",type=Path,
                        help="Save only matching public SKU rows for a local comparison, without publishing")
    parser.add_argument("--web-ids", action="store_true",
                        help="Output only reviewed region/component SKU IDs after --check-against")
    args=parser.parse_args()
    if args.capture and (not args.approval or args.directory or args.check_against):
        parser.error("--capture requires --approval and excludes --directory and --check-against")
    if args.web_ids and not args.check_against:
        parser.error("--web-ids requires --check-against")
    if args.check_against:
        if not args.approval or args.directory:
            parser.error("--check-against requires --approval and excludes --directory")
        wanted=approved_uses(read_json(args.approval))
        check_review(read_json(args.check_against),wanted)
        if args.web_ids:
            print(json.dumps(web_ids(wanted),sort_keys=True,separators=(",",":")))
            return
        print(f"Matched {len(REGIONS)*len(UNITS)} components across {len(wanted)} SKU IDs (offline only)")
        return
    if args.approval and not args.directory and not args.capture:
        parser.error("--directory required with --approval")
    if args.approval:
        approved=read_json(args.approval)
        approved_uses(approved)
    key=os.environ.get("DG_GCP_CATALOG_KEY","")
    if not key:
        raise SystemExit("DG_GCP_CATALOG_KEY required")
    with requests.Session() as session:
        session.trust_env=False
        if args.review:
            choices=list(candidates(pages(session,key)))
            if not choices:
                raise ValueError("No matching SKU candidates")
            with args.review.open("x",encoding="utf8") as out:
                json.dump(choices,out,indent=2)
            return
        start=datetime.now(timezone.utc)
        # The catalog can take several pages. Use the start of collection for freshness.
        if args.capture:
            wanted=approved_uses(approved)
            fields=("name","skuId","category","serviceRegions","description","pricingInfo")
            rows=[{k:item[k] for k in fields} for item in pages(session,key) if item["skuId"] in wanted]
            check_review(list(candidates(rows)),wanted)
            collect(rows,approved,start)
            if datetime.now(timezone.utc)>=start+timedelta(minutes=15):
                raise ValueError("Expired before capture")
            with args.capture.open("x",encoding="utf8") as out:
                json.dump(dict(start=start.isoformat(),rows=rows),out)
            return
        catalog=collect(pages(session,key),approved,start)
    if datetime.now(timezone.utc)>=start+timedelta(minutes=15):
        raise ValueError("Expired before publication")
    out=NamedTemporaryFile(mode="w",dir=args.directory,encoding="utf8",delete=False)
    staged=Path(out.name)
    try:
        with out:
            json.dump(catalog,out)
        staged.replace(args.directory/"gcp.json")
    finally:
        staged.unlink(missing_ok=True)


if __name__=="__main__":
    try:
        main()
    except ReviewError as error:
        raise SystemExit(str(error)) from None
    except (ValueError,TypeError,KeyError,AttributeError,requests.RequestException,OSError):
        raise SystemExit("Catalog unavailable or approval mismatch") from None

