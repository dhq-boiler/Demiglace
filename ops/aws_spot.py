"""Read one historical Windows Spot series. Never create a launch quote or a VM."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, localcontext
import re
from time import monotonic

import boto3
from botocore.config import Config

from aws_rates import REGIONS, TYPES


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def utc(value):
    require(isinstance(value, datetime) and value.utcoffset() is not None, "missing time zone")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class Window:
    region: str
    zone: str
    sku: str
    product: str
    start: datetime
    end: datetime

    def parameters(self, now):
        require(self.region in REGIONS and self.sku in TYPES, "unsupported region or type")
        require(isinstance(self.zone, str) and re.fullmatch(self.region + "[a-z]", self.zone),
                "availability zone outside region")
        require(self.product in ("Windows", "Windows (Amazon VPC)"), "unsupported Windows product")
        start, end, at = utc(self.start), utc(self.end), utc(now)
        require(at - timedelta(days=90) <= start < end <= at, "outside history window")
        return dict(AvailabilityZone=self.zone, InstanceTypes=[self.sku],
                    ProductDescriptions=[self.product], StartTime=start, EndTime=end, MaxResults=1000)


def history(ec2, window, parameters, until):
    changes = {}
    zone_id = None
    tokens = set()
    for _ in range(100):
        require(monotonic() < until, "history deadline")
        page = ec2.describe_spot_price_history(**parameters)
        require(monotonic() < until, "history deadline")
        require(page.get("ResponseMetadata", {}).get("HTTPStatusCode") == 200 and
                isinstance(page.get("SpotPriceHistory"), list) and len(page["SpotPriceHistory"]) <= 1000,
                "incomplete Spot page")
        for row in page["SpotPriceHistory"]:
            require(row.get("AvailabilityZone") == window.zone and row.get("InstanceType") == window.sku
                    and row.get("ProductDescription") == window.product, "mixed Spot series")
            if "AvailabilityZoneId" in row:
                value = row["AvailabilityZoneId"]
                require(isinstance(value, str) and re.fullmatch(r"[a-z0-9]+-az[0-9]+", value)
                        and (zone_id is None or zone_id == value), "inconsistent zone ID")
                zone_id = value
            stamp = utc(row.get("Timestamp"))
            require(stamp <= parameters["EndTime"], "change after end")
            price = row.get("SpotPrice")
            require(isinstance(price, str) and re.fullmatch(r"[0-9]{1,7}(\.[0-9]{1,12})?", price),
                    "invalid hourly price")
            amount = Decimal(price)
            require(amount > 0 and changes.setdefault(stamp, amount) == amount,
                    "zero or conflicting hourly price")
        if "NextToken" not in page:
            return changes, zone_id
        token = page["NextToken"]
        require(isinstance(token, str) and token.strip() and token not in tokens, "invalid pagination")
        tokens.add(token)
        parameters = dict(parameters, NextToken=token)
    raise ValueError("history page limit")


def summarize(window, changes, zone_id, retrieved):
    start, end = utc(window.start), utc(window.end)
    # EC2 may return the preceding change. It is the opening rate, not another billed interval.
    prior = [stamp for stamp in changes if stamp < start]
    require(len(prior) <= 1 and (prior or start in changes), "ambiguous or missing opening price")
    first = start if start in changes else prior[0]
    points = [first, *sorted(stamp for stamp in changes if start < stamp < end)]
    intervals = []
    with localcontext() as ctx:
        ctx.prec = 40
        total = Decimal(0)
        for stamp, stop in zip(points, points[1:] + [end], strict=True):
            begin = max(start, stamp)
            hourly = changes[stamp].normalize()
            total += hourly * ((stop - begin) // timedelta(microseconds=1))
            intervals.append(dict(changed=stamp.isoformat(), start=begin.isoformat(), end=stop.isoformat(),
                                  usdPerHour=format(hourly, "f")))
        mean = total / ((end - start) // timedelta(microseconds=1))
        prices = [changes[stamp].normalize() for stamp in points]
        return dict(source="ec2:DescribeSpotPriceHistory", purchase="Spot", historicalOnly=True,
                    eligibleForLaunch=False, quoteExpires=None, retrieved=utc(retrieved).isoformat(),
                    currency="USD", unit="Hrs", os="Windows", product=window.product,
                    region=window.region, zone=window.zone, zoneId=zone_id, sku=window.sku,
                    start=start.isoformat(), end=end.isoformat(), intervals=intervals,
                    minimumUsdPerHour=format(min(prices), "f"), maximumUsdPerHour=format(max(prices), "f"),
                    timeWeightedUsdPerHour=format(mean, ".12f"))


def collect(window, account, credentials):
    """Caller supplies the approved account and temporary credentials; no profile or default chain."""
    started = datetime.now(timezone.utc)
    parameters = window.parameters(started)
    require(isinstance(account, str) and re.fullmatch("[0-9]{12}", account), "invalid account")
    require(isinstance(credentials, (tuple, list)) and len(credentials) == 3 and
            all(isinstance(s, str) and s.strip() for s in credentials), "temporary credentials required")
    access, secret, token = credentials
    until = monotonic() + 30
    session = boto3.Session(aws_access_key_id=access, aws_secret_access_key=secret,
                            aws_session_token=token, region_name=window.region)
    config = Config(retries={"total_max_attempts": 1}, connect_timeout=2, read_timeout=3, proxies={})

    def client(service):
        return session.client(service, region_name=window.region, config=config,
                              endpoint_url=f"https://{service}.{window.region}.amazonaws.com")

    with closing(client("sts")) as sts:
        identity = sts.get_caller_identity()
        role = f"arn:aws:sts::{account}:assumed-role/DemiglaceTrialPreflight/demiglace-trial-check"
        require(identity.get("Account") == account and identity.get("Arn") == role, "unexpected trial identity")
    with closing(client("ec2")) as ec2:
        changes, zone_id = history(ec2, window, parameters, until)
    return summarize(window, changes, zone_id, datetime.now(timezone.utc))
