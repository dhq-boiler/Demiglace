"""Read public EC2 bulk files without an AWS account. Output is not a launch quote."""
import argparse
import csv
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import requests

BASE = "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/"
REGIONS = ("ap-northeast-1", "ap-northeast-3", "us-east-1", "us-west-2")
TYPES = ("t3.medium", "t3a.medium", "t3.large", "t3a.large", "m6i.large", "m7i.large")
TOKENS = tuple(f'"{name}"'.encode() for name in TYPES)


def check_shape(name, meter):
    memory = "4 GiB" if name in ("t3.medium", "t3a.medium") else "8 GiB"
    if (name not in TYPES or type(meter.get("vcpu")) is not int or
            meter["vcpu"] != 2 or meter.get("memory") != memory):
        raise ValueError(f"Unexpected EC2 specification: {name}")


def select(lines, region, version):
    reader = csv.reader(lines)
    metadata = dict(next(reader) for _ in range(5))
    if metadata["OfferCode"] != "AmazonEC2" or metadata["Version"] != version:
        raise ValueError("Unexpected service or version")
    fields = next(reader)
    rates = {}
    for values in reader:
        r = dict(zip(fields, values, strict=True))
        if not (r["Region Code"] == region and r["Location Type"] == "AWS Region" and
                r["TermType"] == "OnDemand" and r["OfferTermCode"] == "JRTCKXETXF" and
                r["Currency"] == "USD" and r["StartingRange"] == "0" and r["EndingRange"] == "Inf"):
            continue
        name = r["Instance Type"]
        if (r["Product Family"] == "Storage" and r["Volume API Name"] == "gp3" and
                r["Unit"] == "GB-Mo" and r["usageType"].endswith("EBS:VolumeUsage.gp3")):
            name = "gp3"
        elif not (name in TYPES and r["Product Family"] == "Compute Instance" and
                  r["Operating System"] == "Windows" and r["MarketOption"] == "OnDemand" and
                  r["Pre Installed S/W"] == "NA" and r["Tenancy"] == "Shared" and
                  r["CapacityStatus"] == "Used" and r["operation"] == "RunInstances:0002" and
                  r["License Model"] == "No License required" and r["Unit"] == "Hrs" and
                  r["Processor Architecture"] == "64-bit" and r["usageType"].endswith("BoxUsage:"+name)):
            continue
        price = Decimal(r["PricePerUnit"])
        if name in rates or not price.is_finite() or price <= 0:
            raise ValueError(f"Ambiguous or invalid rate: {region}/{name}")
        rates[name] = dict(usd=str(price.normalize()), unit=r["Unit"], rateCode=r["RateCode"],
                           effective=r["EffectiveDate"])
        if name != "gp3":
            rates[name].update(vcpu=int(r["vCPU"]), memory=r["Memory"])
            check_shape(name, rates[name])
    return rates


def fetch(region, version):
    url = f"{BASE}{version}/{region}/index.csv"
    with requests.Session() as session:
        session.trust_env = False
        with session.get(url, stream=True, timeout=60) as response:
            response.raise_for_status()
            def relevant():
                for i, line in enumerate(response.iter_lines(256*1024)):
                    if (i < 6 or b'"OnDemand"' in line and
                        (b'VolumeUsage.gp3"' in line or b'"Windows"' in line and
                         any(token in line for token in TOKENS))):
                        yield line.decode("utf-8-sig")
            return dict(region=region, url=url, rates=select(relevant(),region,version))


def parse_snapshot(raw):
    def unique(fields):
        result = dict(fields)
        if len(result) != len(fields):
            raise ValueError("Ambiguous AWS price file")
        return result

    return json.loads(raw, object_pairs_hook=unique)


def require_on_demand(record, allowed):
    # Archived bulk files predate the purchase marker. Keep their closed schema for replay.
    if (not isinstance(record, dict) or record.keys() - allowed - {"purchase"} or
            record.get("purchase", "OnDemand") != "OnDemand"):
        raise ValueError("Expected an OnDemand bulk price")


def compare(catalog, seconds=1800, gib=50):
    require_on_demand(catalog, {"version", "retrieved", "expires", "areas"})
    if not 1 <= seconds <= 1800 or gib <= 0:
        raise ValueError("Trial duration or disk size out of range")
    billed = max(seconds,60)
    rows = []
    for area in catalog["areas"]:
        require_on_demand(area, {"region", "url", "rates"})
        rates = area["rates"]
        if rates.keys() - set(TYPES) - {"gp3"}:
            raise ValueError("Unexpected AWS price series")
        for rate in rates.values():
            require_on_demand(rate, {"usd", "unit", "rateCode", "effective", "end", "vcpu", "memory"})
        for sku in TYPES:
            if sku in rates:
                check_shape(sku, rates[sku])
            missing = [key for key in (sku,"gp3") if key not in rates]
            amount = None
            if not missing:
                compute = Decimal(rates[sku]["usd"]) * billed / 3600
                disk = Decimal(rates["gp3"]["usd"]) * gib * billed / (86400*30)
                amount = compute + disk
            rows.append((amount, area["region"], sku, missing))
    return sorted(rows,key=lambda r:(r[0] is None,r[0],r[1],r[2]))


def download():
    with requests.Session() as session:
        session.trust_env = False
        response = session.get(BASE+"current/region_index.json",timeout=20)
        response.raise_for_status()
        index = response.json()
    versions = set()
    for region in REGIONS:
        url = index["regions"][region]["currentVersionUrl"]
        match = re.fullmatch(r"/offers/v1\.0/aws/AmazonEC2/([0-9]{14})/"+region+r"/index\.json",url)
        if not match:
            raise ValueError("Unexpected AWS price index")
        versions.add(match[1])
    version, = versions
    with ThreadPoolExecutor(max_workers=2) as pool:
        areas = list(pool.map(lambda region:fetch(region,version),REGIONS))
    return dict(version=version, purchase="OnDemand", retrieved=datetime.now(timezone.utc).isoformat(),areas=areas)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--download",type=Path,help="Save a fresh public catalog to a new JSON file")
    parser.add_argument("--snapshot",type=Path,default=Path(__file__).resolve().parents[1]/"docs/design/aws-rates.json")
    parser.add_argument("--seconds",type=int,default=1800)
    parser.add_argument("--gib",type=int,default=50)
    args = parser.parse_args()
    if args.download:
        catalog = download()
        with args.download.open("x",encoding="utf8") as file:
            json.dump(catalog,file,indent=2)
            file.write("\n")
    else:
        catalog = parse_snapshot(args.snapshot.read_bytes())
    print("AWS",catalog["version"],"USD subtotal only, launch blocked")
    for price,region,sku,missing in compare(catalog,args.seconds,args.gib):
        print(region,sku,f"{price:.6f}" if price is not None else "missing "+",".join(missing))
