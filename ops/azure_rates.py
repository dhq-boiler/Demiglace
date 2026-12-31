"""Read public Windows meters without a subscription. Keep Spot out of the Web catalog."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation, ROUND_CEILING
import json
from pathlib import Path
import re
from uuid import UUID

import requests


def unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Repeated Azure JSON field")
    return data


REFERENCE = json.loads((Path(__file__).resolve().parents[1]/"src/AzureMeters.json").read_text(encoding="utf-8"),
                       object_pairs_hook=unique_fields)
REGIONS = tuple(REFERENCE["regions"])
BASE = "https://prices.azure.com/api/retail/prices"
VM = "Standard_D2s_v5"
METERS = {
    "Standard_B2s": ("Virtual Machines","Virtual Machines BS Series Windows","B2s","B2s","1 Hour"),
    VM: ("Virtual Machines","Virtual Machines Dsv5 Series Windows",VM,"D2s v5","1 Hour"),
    "E10": ("Storage","Standard SSD Managed Disks","E10 LRS","E10 LRS Disk","1/Month"),
    "IPv4": ("Virtual Network","IP Addresses","Standard","Standard IPv4 Static Public IP","1 Hour")
}
STANDARD = {signature:name for name,signature in METERS.items()}
SPOT = {
    ("Virtual Machines","Virtual Machines Dsv5 Series Windows",sku,"D2s v5 Spot","1 Hour"):VM
    for sku in (VM+" Spot","D2s v5 Spot")
}
FILTERS = tuple(REFERENCE["filters"])
GROUPS = ({"Standard_B2s",VM},{"E10"},{"IPv4"})


def instant(value):
    if not isinstance(value,str):
        raise ValueError("Invalid Azure timestamp")
    t = datetime.fromisoformat(value)
    if t.utcoffset() is None:
        raise ValueError("Missing timezone")
    return t


def validate_identity(row, region, name, spot):
    identity = REFERENCE["regions"][region][name]
    sku = row.get("skuId")
    meter = row.get("meterId")
    product = identity["skuId"].split("/")[0]
    if (not isinstance(sku,str) or not re.fullmatch(product+r"/[A-Z0-9]{4}",sku)
            or row.get("productId",product)!=product or not isinstance(meter,str)
            or not UUID(meter).int or str(UUID(meter))!=meter):
        raise ValueError("Invalid Azure product or meter")
    if spot:
        # The regular meter list cannot attest a new Spot identity.
        if any(sku==pin["skuId"] or meter==pin["meterId"]
               for area in REFERENCE["regions"].values() for pin in area.values()):
            raise ValueError("Spot identity overlaps a reviewed regular meter")
    elif sku!=identity["skuId"] or meter!=identity["meterId"]:
        raise ValueError(f"Unreviewed Azure identity {region}/{name}")


def select(page,region,now,*,spot=False):
    if region not in REGIONS or now.utcoffset() is None:
        raise ValueError("Invalid Azure region or retrieval time")
    if (not isinstance(page,dict) or page.get("BillingCurrency")!="USD"
            or page.get("NextPageLink") not in (None,"") or type(page.get("Count")) is not int
            or not isinstance(page.get("Items"),list) or page["Count"]!=len(page["Items"])):
        raise ValueError("Incomplete Azure meter page")
    rates = {}
    tiered = set()
    signatures = SPOT if spot else STANDARD
    purchase, priority = ("Spot","Spot") if spot else ("OnDemand","Regular")
    for row in page["Items"]:
        if not isinstance(row,dict):
            raise ValueError("Invalid Azure meter row")
        actual = tuple(row.get(k) for k in ("serviceName","productName","skuName","meterName","unitOfMeasure"))
        if not all(isinstance(value,str) for value in actual) or actual not in signatures:
            continue
        name = signatures[actual]
        vm = name.startswith("Standard_")
        if (row.get("armRegionName")!=region or row.get("currencyCode")!="USD" or
                row.get("type")!="Consumption" or
                row.get("armSkuName")!=(name if vm else "") or
                vm and row.get("isPrimaryMeterRegion") is not True):
            continue
        start = instant(row.get("effectiveStartDate"))
        end = instant(row["effectiveEndDate"]) if row.get("effectiveEndDate") is not None else None
        if start>now or end and end<=now:
            continue
        if (row.get("purchase",purchase)!=purchase or row.get("priority",priority)!=priority or
                row.get("reservationTerm") or row.get("priceType","Consumption")!="Consumption"):
            raise ValueError("Inconsistent Azure purchase type")
        validate_identity(row,region,name,spot)
        tier = row.get("tierMinimumUnits")
        if (type(tier) not in (int,Decimal) or isinstance(tier,Decimal) and not tier.is_finite() or tier<0):
            raise ValueError("Invalid Azure tier minimum")
        if tier>0:
            # A flat estimate cannot use the entry tier when later usage could cost more.
            tiered.add(name)
            continue
        try:
            price = Decimal(str(row.get("retailPrice")))
            unit_price = Decimal(str(row.get("unitPrice")))
        except InvalidOperation as error:
            raise ValueError("Invalid Azure price") from error
        if (name in rates or not price.is_finite() or not unit_price.is_finite() or
                not 0<price<=1000000 or price!=unit_price or price.as_tuple().exponent < -28):
            raise ValueError(f"Ambiguous or invalid Azure meter {region}/{name}")
        rates[name] = dict(usd=format(price,"f"),unit=actual[-1],meterId=row["meterId"],
                           skuId=row["skuId"],effective=start.isoformat(),
                           end=end.isoformat() if end else None,purchase=purchase)
    return {name:rate for name,rate in rates.items() if name not in tiered}


def fetch(region,now,*,compare_spot=False):
    if region not in REGIONS:
        raise ValueError("Unknown region")
    rates, urls = {}, []
    spot = None
    with requests.Session() as client:
        client.trust_env = False
        for condition, allowed in zip(FILTERS,GROUPS,strict=True):
            query = f"armRegionName eq '{region}' and priceType eq 'Consumption' and "+condition
            with client.get(BASE,params={"$filter":query},timeout=(5,20),allow_redirects=False) as response:
                if response.status_code!=200:
                    raise ValueError(f"Azure HTTP {response.status_code}")
                page = response.json(parse_float=Decimal,object_pairs_hook=unique_fields)
                found = select(page,region,now)
                if rates.keys() & found.keys() or not found.keys()<=allowed:
                    raise ValueError("Unexpected Azure meter for filter")
                if compare_spot and VM in allowed:
                    spot = select(page,region,now,spot=True).get(VM)
                rates.update(found)
                urls.append(response.url)
    if compare_spot:
        return comparison(region,urls,rates,spot)
    return dict(region=region,urls=urls,rates=rates,missing=sorted(METERS.keys()-rates.keys()))


def comparison(region,urls,rates,spot):
    components = {"onDemand":rates.get(VM),"spot":spot,"disk":rates.get("E10"),"ip":rates.get("IPv4")}
    missing = [key for key,meter in components.items() if not meter]
    result = dict(region=region,urls=urls,components=components,missing=missing)
    if not missing:
        disk = (Decimal(components["disk"]["usd"])/672).quantize(Decimal(".00000001"),rounding=ROUND_CEILING)
        shared = disk+Decimal(components["ip"]["usd"])
        result["oneHourUsd"] = {k:format(Decimal(components[k]["usd"])+shared,"f") for k in ("onDemand","spot")}
    return result


def download(*,compare_spot=False):
    now = datetime.now(timezone.utc)
    with ThreadPoolExecutor(max_workers=2) as pool:
        areas = list(pool.map(lambda region:fetch(region,now,compare_spot=compare_spot),REGIONS))
    if compare_spot:
        observed = [area["components"]["spot"] for area in areas if area["components"]["spot"]]
        if any(len({meter[key] for meter in observed})!=len(observed) for key in ("skuId","meterId")):
            raise ValueError("Repeated Azure Spot identity across regions")
        return dict(retrieved=now.isoformat(),referenceOnly=True,purchase="Spot",sku=VM,
                    reviewedSpotIds=False,diskMonthHours=672,comparisons=areas)
    return dict(retrieved=now.isoformat(),expires=(now+timedelta(minutes=15)).isoformat(),
                purchase="OnDemand",areas=areas)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--download",type=Path,help="Write a regular Windows catalog for reference quotes")
    mode.add_argument("--spot-report",type=Path,help="Write a separate comparison outside the Web catalog")
    args = parser.parse_args()
    target = args.download or args.spot_report
    if args.spot_report and target.name.lower() in ("azure.json","aws.json","gcp.json"):
        parser.error("Use a separate Spot report name outside the catalog")
    catalog = download(compare_spot=bool(args.spot_report))
    with target.open("x",encoding="utf8") as out:
        json.dump(catalog,out,indent=2)
        out.write("\n")
    for area in catalog.get("areas",[]):
        print(area["region"],{k:v["usd"] for k,v in area["rates"].items()},"missing",area["missing"])
    for area in catalog.get("comparisons",[]):
        print("Reference only",area["region"],area.get("oneHourUsd"),"missing",area["missing"])
