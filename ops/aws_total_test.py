import json
import unittest
from decimal import Decimal as D

from aws_iam_reference import check
from aws_total import ROOT, total, select, compare


class Scenario(unittest.TestCase):
    def setUp(self):
        self.area = json.loads((ROOT/"aws-network.json").read_text(encoding="utf8"))["regions"]["ap-northeast-1"]
        rows = compare(json.loads((ROOT/"aws-rates.json").read_text(encoding="utf8")))
        self.vm, = [cost for cost, region, size, _ in rows if region=="ap-northeast-1" and size=="t3.medium"]

    def estimate(self, outbound="1", extra="0"):
        return total(self.vm, self.area, D(outbound), D("160"), D(".1"), D(".1"), D(extra))

    def test_transfer_and_requests_are_not_free(self):
        usd, yen = self.estimate()
        self.assertEqual(usd.quantize(D(".000001")), D(".156359"))
        self.assertEqual(yen, 31)
        self.assertEqual(self.estimate("25")[1], 565)
        self.assertEqual(self.estimate(extra="3")[1], 612)

    def test_missing_invalid_or_wrong_unit_is_not_zero(self):
        rate = self.area["AWSDataTransfer"]["rates"]["DataTransfer-Out-Bytes"]
        for value in ("0","NaN","-1","Infinity"):
            rate["usd"] = value
            with self.assertRaises(ValueError):
                self.estimate()
        rate.update(usd="1", unit="Hrs")
        with self.assertRaises(ValueError):
            self.estimate()
        rate.clear()
        with self.assertRaises(KeyError):
            self.estimate()

    def test_invalid_volume(self):
        for value in ("NaN", "-1", "Infinity"):
            with self.assertRaises(ValueError):
                self.estimate(value)

    def test_outbound_first_tier_only(self):
        header = ["Version,20261216201215"]+["other,x"]*4+[
            "usageType,StartingRange,TermType,Unit,Currency,From Region Code,Transfer Type,To Location,PricePerUnit,RateCode"]
        row = "APN1-DataTransfer-Out-Bytes,0,OnDemand,GB,USD,ap-northeast-1,AWS Outbound,External,0.114,test"
        def parse(rows):
            return select(iter(header+rows),"AWSDataTransfer","ap-northeast-1")
        self.assertEqual(parse([row,row.replace(",0,",",10240,")])[1]["DataTransfer-Out-Bytes"]["usd"],"0.114")
        for rows in ([row,row], [row.replace("External","Other")], [row.replace("east-1","east-3")], []):
            with self.assertRaises(ValueError):
                parse(rows)

    def test_condition_cannot_be_borrowed_from_another_resource(self):
        ref = {"Actions":[{"Name":"RunInstances","Resources":[
            {"Name":"volume","ConditionKeys":["ec2:Encrypted"]},{"Name":"instance"}]}]}
        statement = dict(Action="ec2:RunInstances",Resource="arn:aws:ec2:REGION:ACCOUNT_ID:volume/*",
                         Condition={"Bool":{"ec2:Encrypted":"true"}})
        self.assertEqual(check(ref, {"test":statement}), 1)
        statement["Resource"] = statement["Resource"].replace("volume","instance")
        with self.assertRaises(ValueError):
            check(ref, {"test":statement})


if __name__ == "__main__":
    unittest.main()
