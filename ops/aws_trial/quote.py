"""Single-region, on-demand upper planning estimate from public data only."""
from datetime import datetime, timezone, timedelta
from decimal import Decimal as D, ROUND_CEILING
from pathlib import Path
from xml.etree import ElementTree
import csv
import ipaddress
import json
import re
import sys
import requests

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import aws_rates
import aws_total

REGION = "ap-northeast-1"
METERS = {
    "AmazonStates":{"StateTransition":("StateTransitions",1000)},
    "AWSLambda":{"Request":("Request",200),"Lambda-GB-Second":("Lambda-GB-Second",1750)},
    "AmazonDynamoDB":{"WriteRequestUnits":("WriteRequestUnits",500),"ReadRequestUnits":("ReadRequestUnits",2000)}
}
JST = timezone(timedelta(hours=9))


def require(test):
    if not test:
        raise ValueError("Unexpected, stale or incomplete public price data")


def products(lines, service):
    reader = csv.reader(lines)
    meta = dict(next(reader) for _ in range(5))
    require(meta["OfferCode"] == service and re.fullmatch("[0-9]{14}",meta["Version"]))
    expected = METERS[service]
    result = {}
    for row in csv.DictReader(lines):
        key = row["usageType"].removeprefix("APN1-")
        if key not in expected or row["usageType"] != "APN1-"+key or row["TermType"] != "OnDemand" or row["StartingRange"] != "0":
            continue
        require(row["Currency"] == "USD" and row["Unit"] == expected[key][0] and key not in result and
                row["Region Code"] == REGION and D(row["PricePerUnit"]) > 0)
        result[key] = dict(code=row["RateCode"],usd=row["PricePerUnit"],units=expected[key][1])
    require(result.keys() == expected.keys())
    return meta["Version"], result


def s3_ranges(session):
    resp = session.get("https://ip-ranges.amazonaws.com/ip-ranges.json",timeout=15)
    resp.raise_for_status()
    rows = [ipaddress.IPv4Network(p["ip_prefix"]) for p in resp.json()["prefixes"]
            if p["service"]=="S3" and p["region"]==REGION]
    require(bool(rows))
    return list(map(str,ipaddress.collapse_addresses(rows)))


def estimate(prices):
    rates = prices["ec2"]["rates"]
    aws_rates.check_shape("t3.medium",rates["t3.medium"])
    need = prices["services"]
    fx = D(prices["JPY"])/D(prices["USD"])
    require(D(50)<fx<D(500))
    compute = D(rates["t3.medium"]["usd"])/2
    disk = D(rates["gp3"]["usd"])*50/28/24/2
    monitor = sum(D(entry["usd"])*entry["units"] for name in METERS for entry in need[name]["rates"].values())
    # 1 GB each way, one day stored, 100 writes, 1,000 reads and a separate small contingency.
    dollars, reserve = aws_total.total(compute+disk,need,D(1),max(fx,D(200)),D(".10"),D(".10"),monitor+D(".10"))
    require(0 < reserve <= 500)
    return dict(totalUSD=str(dollars), compute=str(compute), disk=str(disk), monitoring=str(monitor),
                fx=str(fx), fxFloor="200", margin="0.10", taxAllowance="0.10", reserved=int(reserve))


def collect():
    prices = dict(issued=int(datetime.now(timezone.utc).timestamp()),services={})
    with requests.Session() as s:
        s.trust_env=False
        prices["s3"] = s3_ranges(s)
        resp = s.get("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml",timeout=15)
        resp.raise_for_status()
        xml = ElementTree.fromstring(resp.content)
        date, = [node.get("time") for node in xml.iter() if node.get("time")]
        prices["fxDate"] = date
        require(0 <= (datetime.now(timezone.utc).date()-datetime.fromisoformat(date).date()).days <= 5)
        for name in ("USD","JPY"):
            rate, = [node.get("rate") for node in xml.iter() if node.get("currency")==name]
            prices[name] = rate
        for name in (*aws_total.SERVICES,*METERS):
            url = f"https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{name}/current/{REGION}/index.csv"
            resp = s.get(url,timeout=20)
            resp.raise_for_status()
            lines = iter(resp.content.decode("utf-8-sig").splitlines())
            version, rates = (products(lines,name) if name in METERS else aws_total.select(lines,name,REGION))
            prices["services"][name] = dict(version=version,rates=rates,url=url)
        resp = s.get(aws_rates.BASE+"current/region_index.json",timeout=20)
        resp.raise_for_status()
        url = resp.json()["regions"][REGION]["currentVersionUrl"]
        version = re.fullmatch(r"/offers/v1\.0/aws/AmazonEC2/([0-9]{14})/"+REGION+r"/index\.json",url)
        require(version)
        prices["version"] = version[1]
        prices["ec2"] = aws_rates.fetch(REGION,prices["version"])
    prices["estimate"] = estimate(prices)
    return prices


if __name__ == "__main__":
    prices = collect()
    folder = Path(sys.argv[1])
    with (folder/("quote-"+str(prices["issued"])+".json")).open("x",encoding="utf8") as file:
        json.dump(prices,file,indent=2)
    print(prices["issued"], prices["fxDate"], prices["estimate"])
