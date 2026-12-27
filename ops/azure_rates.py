"""Read Azure public meters only. No subscription, identity or resource operations."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import json
from pathlib import Path
from uuid import UUID

import requests

REGIONS = ("japaneast","japanwest","eastus","westus2")
BASE = "https://prices.azure.com/api/retail/prices"
METERS = {
    "Standard_B2s": ("Virtual Machines","Virtual Machines BS Series Windows","B2s","B2s","1 Hour"),
    "Standard_D2s_v5": ("Virtual Machines","Virtual Machines Dsv5 Series Windows","Standard_D2s_v5","D2s v5","1 Hour"),
    "E10": ("Storage","Standard SSD Managed Disks","E10 LRS","E10 LRS Disk","1/Month"),
    "IPv4": ("Virtual Network","IP Addresses","Standard","Standard IPv4 Static Public IP","1 Hour")
}
FILTERS = (
    "serviceName eq 'Virtual Machines' and (armSkuName eq 'Standard_D2s_v5' or armSkuName eq 'Standard_B2s')",
    "serviceName eq 'Storage' and meterName eq 'E10 LRS Disk'",
    "serviceName eq 'Virtual Network' and meterName eq 'Standard IPv4 Static Public IP'"
)


def instant(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("Missing timezone")
    return t


def select(page,region,now):
    if (page.get("BillingCurrency")!="USD" or page.get("NextPageLink") or
            not isinstance(page.get("Items"),list) or page.get("Count")!=len(page["Items"])):
        raise ValueError("Incomplete Azure meter page")
    rates = {}
    for row in page["Items"]:
        actual = tuple(row.get(k) for k in ("serviceName","productName","skuName","meterName","unitOfMeasure"))
        for name,expected in METERS.items():
            if actual!=expected:
                continue
            vm = name.startswith("Standard_")
            if (row.get("armRegionName")!=region or row.get("currencyCode")!="USD" or
                    row.get("type")!="Consumption" or row.get("tierMinimumUnits")!=0 or
                    row.get("armSkuName")!=(name if vm else "") or
                    vm and row.get("isPrimaryMeterRegion") is not True):
                continue
            start = instant(row["effectiveStartDate"])
            end = instant(row["effectiveEndDate"]) if row.get("effectiveEndDate") else None
            if start>now or end and end<=now:
                continue
            price = Decimal(str(row["retailPrice"]))
            if (name in rates or not price.is_finite() or price<=0 or
                    price!=Decimal(str(row["unitPrice"]))):
                raise ValueError(f"Ambiguous or invalid Azure meter {region}/{name}")
            rates[name] = dict(usd=str(price),unit=expected[-1],meterId=str(UUID(row["meterId"])),
                               skuId=row["skuId"],effective=start.isoformat(),
                               end=end.isoformat() if end else None)
    return rates


def fetch(region,now):
    if region not in REGIONS:
        raise ValueError("Unknown region")
    rates, urls = {}, []
    with requests.Session() as client:
        client.trust_env = False
        for condition in FILTERS:
            query = f"armRegionName eq '{region}' and priceType eq 'Consumption' and "+condition
            with client.get(BASE,params={"$filter":query},timeout=(5,20),allow_redirects=False) as response:
                if response.status_code!=200:
                    raise ValueError(f"Azure HTTP {response.status_code}")
                found = select(response.json(parse_float=Decimal),region,now)
                if rates.keys() & found.keys():
                    raise ValueError("Duplicate meter across filters")
                rates.update(found)
                urls.append(response.url)
    return dict(region=region,urls=urls,rates=rates,missing=sorted(METERS.keys()-rates.keys()))


def download():
    now = datetime.now(timezone.utc)
    with ThreadPoolExecutor(max_workers=2) as pool:
        areas = list(pool.map(lambda region:fetch(region,now),REGIONS))
    return dict(retrieved=now.isoformat(),expires=(now+timedelta(minutes=15)).isoformat(),areas=areas)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--download",type=Path,required=True)
    args = parser.parse_args()
    catalog = download()
    with args.download.open("x",encoding="utf8") as out:
        json.dump(catalog,out,indent=2)
        out.write("\n")
    for area in catalog["areas"]:
        print(area["region"],{k:v["usd"] for k,v in area["rates"].items()},"missing",area["missing"])
