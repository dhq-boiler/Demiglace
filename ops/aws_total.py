"""Offline planning scenario only. No AWS credentials, resource operations or approvals."""
import argparse
import csv
import json
import re
from datetime import datetime, timezone
from decimal import Decimal as D, ROUND_CEILING
from pathlib import Path

import requests

from aws_rates import REGIONS, compare, parse_snapshot

ROOT = Path(__file__).resolve().parents[1]/"docs/design"
PREFIX = dict(zip(REGIONS, ("APN1-", "APN3-", "", "USW2-"), strict=True))
SERVICES = {
    "AmazonS3": {"TimedStorage-ByteHrs": "GB-Mo", "Requests-Tier1": "Requests", "Requests-Tier2": "Requests"},
    "AWSDataTransfer": {"DataTransfer-Out-Bytes": "GB"},
}


def select(lines, service, region):
    rows = csv.reader(lines)
    metadata = dict(next(rows) for _ in range(5))
    version = metadata["Version"]
    if not re.fullmatch("[0-9]{14}", version):
        raise ValueError("Invalid catalog version")
    rates = {}
    for row in csv.DictReader(lines):
        name = row["usageType"].removeprefix(PREFIX[region])
        if (name not in SERVICES[service] or row["usageType"] != PREFIX[region]+name or
                row["StartingRange"] != "0" or row["TermType"] != "OnDemand"):
            continue
        if (name in rates or row["Unit"] != SERVICES[service][name] or row["Currency"] != "USD" or
                service == "AmazonS3" and row["Region Code"] != region or
                service == "AWSDataTransfer" and (row["Transfer Type"] != "AWS Outbound" or
                    row["From Region Code"] != region or row["To Location"] != "External")):
            raise ValueError((region, name, "ambiguous rate or scope"))
        price = D(row["PricePerUnit"])
        if not price.is_finite() or price <= 0:
            raise ValueError("Invalid price")
        rates[name] = dict(usd=str(price.normalize()), code=row["RateCode"], unit=row["Unit"])
    if rates.keys() != SERVICES[service].keys():
        raise ValueError((region, service, "missing rate"))
    return version, rates


def download():
    result = {"retrieved": datetime.now(timezone.utc).isoformat(), "regions": {r:{} for r in REGIONS}}
    with requests.Session() as session:
        session.trust_env = False
        for service in SERVICES:
            versions = set()
            for region in REGIONS:
                url = f"https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{service}/current/{region}/index.csv"
                response = session.get(url, timeout=20)
                response.raise_for_status()
                version, rates = select(iter(response.content.decode("utf-8-sig").splitlines()), service, region)
                versions.add(version)
                result["regions"][region][service] = dict(url=url.replace("/current/", f"/{version}/"), rates=rates)
            if len(versions) != 1:
                raise ValueError("Mixed versions")
    return result


def total(subtotal, area, outbound, fx, tax, margin, extra, control=D("0")):
    for value in (subtotal, outbound, fx, tax, margin, extra, control):
        if not value.is_finite() or value < 0:
            raise ValueError("Invalid amount")
    if not subtotal or not fx:
        raise ValueError("Missing compute or exchange rate")
    prices = {}
    for service, units in SERVICES.items():
        for name, unit in units.items():
            price = area[service]["rates"][name]
            value = D(price["usd"])
            if price["unit"] != unit or not value.is_finite() or value <= 0:
                raise ValueError(name)
            prices[name] = value
    transfer = (outbound + control) * prices["DataTransfer-Out-Bytes"]
    storage = (1 + outbound) * prices["TimedStorage-ByteHrs"] / 28
    api = 100 * prices["Requests-Tier1"] + 1000 * prices["Requests-Tier2"]
    usd = subtotal + transfer + storage + api + extra
    yen = (usd * fx * (1+margin) * (1+tax)).to_integral_value(rounding=ROUND_CEILING)
    return usd, yen


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--download", type=Path)
    parser.add_argument("--snapshot", type=Path, default=ROOT/"aws-network.json")
    for name, default in dict(outbound="1", fx="160", tax=".1", margin=".1", extra="0", control="0").items():
        parser.add_argument("--"+name, type=D, default=default)
    args = parser.parse_args()
    if args.download:
        catalog = download()
        with args.download.open("x", encoding="utf8") as file:
            json.dump(catalog, file, indent=2)
            file.write("\n")
    else:
        catalog = json.loads(args.snapshot.read_text(encoding="utf8"))
    ec2 = parse_snapshot((ROOT/"aws-rates.json").read_bytes())
    print("SCENARIO ONLY / launch blocked", args)
    estimates = []
    for subtotal, region, sku, missing in compare(ec2):
        if missing:
            print(region, sku, "missing", missing)
            continue
        usd, yen = total(subtotal, catalog["regions"][region], args.outbound, args.fx,
                         args.tax, args.margin, args.extra, args.control)
        estimates.append((usd, region, sku, yen))
    for usd, region, sku, yen in sorted(estimates):
        print(region, sku, f"USD {usd:.6f}", f"JPY {yen}", "over cap" if yen > 500 else "")

