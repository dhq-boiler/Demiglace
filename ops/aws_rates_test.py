import csv
import io
import json
from decimal import Decimal
from pathlib import Path
import unittest

from aws_rates import compare, select


def sample(*changes):
    stream = io.StringIO()
    header = {"OfferCode":"AmazonEC2","Version":"1","FormatVersion":"v1","Disclaimer":"","Publication Date":""}
    csv.writer(stream).writerows(header.items())
    fields = {"Region Code":"test","Location Type":"AWS Region","TermType":"OnDemand",
              "OfferTermCode":"JRTCKXETXF","Currency":"USD","StartingRange":"0","EndingRange":"Inf",
              "Instance Type":"t3.medium","Product Family":"Compute Instance","Operating System":"Windows",
              "MarketOption":"OnDemand","Pre Installed S/W":"NA","Tenancy":"Shared","CapacityStatus":"Used",
              "operation":"RunInstances:0002","License Model":"No License required","Unit":"Hrs",
              "Processor Architecture":"64-bit","usageType":"BoxUsage:t3.medium","PricePerUnit":"0.06",
              "RateCode":"test","EffectiveDate":"2026-01-01","vCPU":"2","Memory":"4 GiB"}
    writer = csv.DictWriter(stream,fieldnames=fields)
    writer.writeheader()
    for override in changes:
        writer.writerow(fields|override)
    return select(stream.getvalue().splitlines(),"test","1")


class Rates(unittest.TestCase):
    def test_only_standard_windows(self):
        for key,value in [("TermType","Reserved"),("Tenancy","Dedicated"),("Operating System","Linux"),
                          ("operation","RunInstances:0800"),("operation","RunInstances:0002:box"),
                          ("Pre Installed S/W","SQL Ent"),("CapacityStatus","UnusedCapacityReservation"),
                          ("Region Code","other"),("Location Type","AWS Local Zone"),("Currency","JPY")]:
            with self.subTest(key=key,value=value):
                self.assertEqual(sample({key:value}),{})
        self.assertEqual(sample({})["t3.medium"]["usd"],"0.06")

    def test_reject_duplicates_and_bad_prices(self):
        with self.assertRaises(ValueError):
            sample({},{})
        for price in ("0","-1","NaN","Infinity"):
            with self.assertRaises(ValueError):
                sample({"PricePerUnit":price})

    def test_shape_must_match_at_collection_and_replay(self):
        for change in ({"vCPU":"1"}, {"Memory":"8 GiB"}, {"Memory":"4 GB"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                sample(change)
        for field,value in (("vcpu",2.0),("vcpu",None),("memory","8 GiB"),("memory",None)):
            rates=sample({})
            rates["t3.medium"][field]=value
            with self.subTest(field=field,value=value), self.assertRaises(ValueError):
                compare({"areas":[{"region":"test","rates":rates}]})

    def test_minimum_and_storage(self):
        rates = sample({})
        catalog = {"areas":[{"region":"test","rates":rates}]}
        self.assertTrue(all(row[0] is None for row in compare(catalog)))
        rates["gp3"] = {"usd":"0.08","unit":"GB-Mo"}
        self.assertEqual(compare(catalog,1),compare(catalog,60))
        self.assertEqual(compare(catalog,1800)[0][0],Decimal("0.03")+Decimal(2)/720)
        for seconds in (0,1801):
            with self.assertRaises(ValueError):
                compare(catalog,seconds)

    def test_archived_rates(self):
        data = json.loads((Path(__file__).resolve().parents[1]/"docs/design/aws-rates.json").read_text())
        rows = compare(data)
        self.assertEqual(len(rows),24)
        self.assertEqual({r[1:3] for r in rows if r[0]==rows[0][0]},
                         {("us-east-1","t3a.medium"),("us-west-2","t3a.medium")})
        self.assertEqual(sum(r[0] is None for r in rows),2)


if __name__=="__main__":
    unittest.main()
