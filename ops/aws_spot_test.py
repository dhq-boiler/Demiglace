"""C03: one Windows Spot history is evidence, never permission to spend."""
import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import boto3
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from aws_rates import compare
from aws_spot import Window, collect, history


ACCOUNT = "000000000000"
ROLE = f"arn:aws:sts::{ACCOUNT}:assumed-role/DemiglaceTrialPreflight/demiglace-trial-check"
CREDENTIALS = ("fake-access", "fake-secret", "fake-session")
NOW = datetime.now(timezone.utc).replace(microsecond=0)
START = NOW - timedelta(hours=1)
WINDOW = Window("ap-northeast-1", "ap-northeast-1a", "t3.medium", "Windows", START, NOW)
PARAMS = dict(AvailabilityZone="ap-northeast-1a", InstanceTypes=["t3.medium"],
              ProductDescriptions=["Windows"], StartTime=START, EndTime=NOW, MaxResults=1000)


def change(seconds=0, price="0.120000", **fields):
    return dict(AvailabilityZone="ap-northeast-1a", AvailabilityZoneId="apne1-az1",
                InstanceType="t3.medium", ProductDescription="Windows", SpotPrice=price,
                Timestamp=START + timedelta(seconds=seconds)) | fields


class SpotHistory(unittest.TestCase):
    def setUp(self):
        session = boto3.Session(aws_access_key_id="stub", aws_secret_access_key="stub",
                                aws_session_token="stub", region_name=WINDOW.region)
        clients = {name:session.client(name) for name in ("sts", "ec2")}
        self.sts, self.ec2 = (Stubber(client) for client in clients.values())
        for stub in (self.sts, self.ec2):
            stub.activate()
            self.addCleanup(stub.deactivate)
            self.addCleanup(stub.assert_no_pending_responses)
        factory = patch("aws_spot.boto3.Session")
        self.session = factory.start()
        self.addCleanup(factory.stop)
        self.session.return_value.client.side_effect = lambda service, **kw: clients[service]

    def identify(self, account=ACCOUNT, arn=ROLE):
        self.sts.add_response("get_caller_identity", dict(Account=account, Arn=arn), {})

    def page(self, rows, token=None, more=None, *, parameters=PARAMS, status=200):
        payload = dict(ResponseMetadata={"HTTPStatusCode":status})
        if rows is not None:
            payload["SpotPriceHistory"] = rows
        if more is not None:
            payload["NextToken"] = more
        self.ec2.add_response("describe_spot_price_history", payload,
                              parameters if token is None else parameters | dict(NextToken=token))

    def read(self, window=WINDOW):
        return collect(window, ACCOUNT, CREDENTIALS)

    def test_eq_single_zone_weighted_rates_are_chronological_not_page_ordered(self):
        self.identify()
        self.page([change(2700,"0.24"), change(3600,"9.99")], more="private-cursor")
        self.page([change(2700,"0.240"), change(-90)], token="private-cursor")
        report = self.read()
        self.assertEqual(report["timeWeightedUsdPerHour"], "0.150000000000")
        self.assertEqual(report["minimumUsdPerHour"], "0.12")
        self.assertEqual(report["maximumUsdPerHour"], "0.24")
        first, last = report["intervals"]
        self.assertEqual(first["changed"], (START-timedelta(seconds=90)).isoformat())
        self.assertEqual(first["start"], START.isoformat())
        self.assertEqual(first["end"], last["start"])
        self.assertEqual(last["end"], NOW.isoformat())
        self.assertEqual((report["sku"],report["zoneId"],report["zone"],report["product"]),
                         ("t3.medium","apne1-az1",WINDOW.zone,"Windows"))
        self.assertEqual((report["purchase"],report["currency"],report["unit"]), ("Spot","USD","Hrs"))
        self.assertIsNone(report["quoteExpires"])
        self.assertTrue(report["historicalOnly"])
        self.assertFalse(report["eligibleForLaunch"])
        for private in (*CREDENTIALS, ROLE, ACCOUNT, "private-cursor"):
            self.assertNotIn(private,json.dumps(report))

    def test_eq_duplicate_amount_precision_and_page_order_do_not_change_intervals(self):
        def get(rows):
            self.identify()
            self.page(rows)
            report = self.read()
            del report["retrieved"]
            return report

        rows = [change(0,"10.0000"),change(0,"10"),change(1800,"0.100"),change(1800,"0.10")]
        self.assertEqual(get(rows),get(rows[::-1]))
        self.assertEqual(get(rows)["timeWeightedUsdPerHour"],"5.050000000000")

    def test_eq_vpc_is_a_separate_product(self):
        self.identify()
        product = "Windows (Amazon VPC)"
        self.page([change(ProductDescription=product)], parameters=PARAMS | dict(ProductDescriptions=[product]))
        self.assertEqual(self.read(replace(WINDOW, product=product))["product"], product)

    def test_eq_reject_every_foreign_row_even_on_later_pages(self):
        for delta in (dict(InstanceType="m6i.large"), dict(ProductDescription="Linux/UNIX"),
                      dict(ProductDescription="Windows (Amazon VPC)"), dict(AvailabilityZone="ap-northeast-1b"),
                      dict(AvailabilityZoneId="apne1-az2")):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                self.identify()
                self.page([change()],more="after-first")
                self.page([change(1,**delta)],token="after-first")
                self.read()

    def test_eq_bad_scope_never_creates_a_session(self):
        for delta in (dict(zone="us-east-1a"),dict(region="us-east-2",zone="us-east-2a"),
                      dict(zone="ap-northeast-1"),dict(sku="unknown"),dict(product="Linux/UNIX")):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                self.read(replace(WINDOW,**delta))
        self.session.assert_not_called()

    def test_bv_change_exactly_at_start_supersedes_the_opening_price(self):
        self.identify()
        self.page([change(-5,"0.90"), change(0,"0.01"), change(3600,"0.50")])
        report = self.read()
        self.assertEqual(len(report["intervals"]),1)
        self.assertEqual(report["timeWeightedUsdPerHour"],"0.010000000000")

    def test_bv_utc_and_90_day_boundary(self):
        oldest = NOW - timedelta(days=90)
        self.assertEqual(replace(WINDOW,start=oldest).parameters(NOW)["StartTime"],oldest)
        local = START.astimezone(timezone(timedelta(hours=9)))
        self.assertEqual(replace(WINDOW,start=local).parameters(NOW)["StartTime"].tzinfo,timezone.utc)
        for delta in (dict(start=oldest-timedelta(microseconds=1)),dict(start=NOW),
                      dict(end=NOW+timedelta(microseconds=1)),dict(start=START.replace(tzinfo=None))):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                replace(WINDOW,**delta).parameters(NOW)

    def test_bv_no_inference_from_later_or_ambiguous_rates(self):
        for rows in ([],[change(1)],[change(1),change(3600)],[change(-1),change(-2)],
                     [change(),change(3601)],[change(),change(0,"0.88")]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.identify()
                self.page(rows)
                self.read()

    def test_er_invalid_price_or_missing_time_stops_entire_report(self):
        invalid = [change(1,price) for price in ("", "0", "-1", "NaN", "Infinity","1e100"," 1","0.0000000000001")]
        missing = change(1)
        del missing["Timestamp"]
        for row in [missing,*invalid]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.identify()
                self.page([change(),row])
                self.read()

    def test_er_incomplete_page_and_repeated_cursor(self):
        for mode in ("empty", "missing", "loop", "status"):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.identify()
                self.page([change()],more="abc")
                self.page(None if mode=="missing" else [],token="abc",
                          more={"empty":"", "loop":"abc"}.get(mode), status=500 if mode=="status" else 200)
                self.read()

    def test_er_sdk_failure_after_first_page_never_returns_partial_history(self):
        self.identify()
        self.page([change()],more="failed")
        self.ec2.add_client_error("describe_spot_price_history","UnauthorizedOperation",
                                  expected_params=PARAMS | dict(NextToken="failed"))
        with self.assertRaises(ClientError):
            self.read()

    def test_er_deadline_and_page_limit(self):
        client = self.session.return_value
        client.describe_spot_price_history.return_value = dict(SpotPriceHistory=[change()],
                                                               ResponseMetadata={"HTTPStatusCode":200})
        with patch("aws_spot.monotonic",side_effect=[1,30]), self.assertRaisesRegex(ValueError,"deadline"):
            history(client,WINDOW,PARAMS,30)
        client.describe_spot_price_history.reset_mock()
        client.describe_spot_price_history.side_effect = [
            dict(SpotPriceHistory=[],NextToken=str(n),ResponseMetadata={"HTTPStatusCode":200}) for n in range(100)]
        with patch("aws_spot.monotonic",return_value=1), self.assertRaisesRegex(ValueError,"page limit"):
            history(client,WINDOW,PARAMS,30)
        self.assertEqual(client.describe_spot_price_history.call_count,100)

    def test_ac_identity_mismatch_never_opens_ec2(self):
        for account, role in (("111111111111",ROLE),(ACCOUNT,ROLE.replace("Preflight","Recovery")),
                              (ACCOUNT,ROLE+"-other")):
            with self.subTest(role=role), self.assertRaisesRegex(ValueError,"identity"):
                self.identify(account,role)
                self.read()
        self.assertEqual([call.args[0] for call in self.session.return_value.client.call_args_list],["sts"]*3)

    def test_ac_no_default_credentials_or_automatic_retry(self):
        for credentials in (None,(),("", "fake", "fake"),("a","b","")):
            with self.subTest(credentials=credentials), self.assertRaises(ValueError):
                collect(WINDOW, ACCOUNT, credentials)
        self.session.assert_not_called()
        self.identify()
        self.page([change()])
        self.read()
        self.session.assert_called_once_with(aws_access_key_id=CREDENTIALS[0],aws_secret_access_key=CREDENTIALS[1],
                                             aws_session_token=CREDENTIALS[2],region_name=WINDOW.region)
        for call in self.session.return_value.client.call_args_list:
            self.assertEqual(call.kwargs["config"].retries,{"total_max_attempts":1})
            self.assertEqual(call.kwargs["endpoint_url"],f"https://{call.args[0]}.{WINDOW.region}.amazonaws.com")

    def test_ac_history_cannot_supply_an_on_demand_price(self):
        self.identify()
        self.page([change()])
        report = self.read()
        with self.assertRaises(ValueError):
            compare(report)


if __name__=="__main__":
    unittest.main()
