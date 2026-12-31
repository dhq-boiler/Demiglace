"""Synthetic Azure Retail Prices responses. No network calls."""
from datetime import datetime, timezone
from decimal import Decimal
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit
from uuid import UUID

import requests

import azure_rates as azure
from azure_rates import select

NOW = datetime(2026,12,27,tzinfo=timezone.utc)
VM = dict(armRegionName="japaneast",armSkuName="Standard_D2s_v5",serviceName="Virtual Machines",
          productName="Virtual Machines Dsv5 Series Windows",skuName="Standard_D2s_v5",meterName="D2s v5",
          type="Consumption",currencyCode="USD",unitOfMeasure="1 Hour",tierMinimumUnits=0,
          retailPrice=".216",unitPrice=".216",effectiveStartDate="2026-01-01T00:00:00Z",
          isPrimaryMeterRegion=True,meterId="907523f4-9023-54c0-a3e7-9fc0cb3d01c6",skuId="DZH318Z08M9T/00NK")


def page(*rows):
    return dict(Items=list(rows),Count=len(rows),BillingCurrency="USD",NextPageLink=None)


SPOT = dict(VM,skuName="Standard_D2s_v5 Spot",meterName="D2s v5 Spot",skuId="DZH318Z08M9T/ZZ01",
            meterId="10000000-0000-0000-0000-000000000001",retailPrice=".07",unitPrice=".07")


def synthetic_prices(*, compare_spot, transform=None):
    # No request reaches a network adapter, including requests for other hosts.
    seen = []
    def send(session,request,**kwargs):
        assert session.trust_env is False and request.method=="GET" and kwargs["allow_redirects"] is False
        assert request.url.split("?")[0]==azure.BASE and not request.headers.get("Authorization")
        query,=parse_qs(urlsplit(request.url).query)["$filter"]
        region=query.split("'")[1]
        index=azure.REGIONS.index(region)+1
        seen.append(request.url)
        ids=azure.REFERENCE["regions"][region]
        def row(name,price,**fields):
            return dict(VM,**ids[name],armRegionName=region,retailPrice=price,unitPrice=price,**fields)
        if "serviceName eq 'Virtual Machines'" in query:
            rows=[row("Standard_D2s_v5","2"),
                  row("Standard_B2s","1",armSkuName="Standard_B2s",skuName="B2s",meterName="B2s",
                      productName="Virtual Machines BS Series Windows"),
                  dict(SPOT,armRegionName=region,skuId=f"DZH318Z08M9T/ZZ0{index}",
                       meterId=str(UUID(int=index)))]
        elif "serviceName eq 'Storage'" in query:
            rows=[row("E10","6.72",armSkuName="",serviceName="Storage",productName="Standard SSD Managed Disks",
                      skuName="E10 LRS",meterName="E10 LRS Disk",unitOfMeasure="1/Month")]
        else:
            rows=[row("IPv4",".01",armSkuName="",serviceName="Virtual Network",productName="IP Addresses",
                      skuName="Standard",meterName="Standard IPv4 Static Public IP")]
        response=requests.Response()
        response.url=request.url
        response.status_code=200
        response._content=json.dumps(page(*rows)).encode()
        response._content_consumed=True
        if transform:
            transform(response,rows)
        return response

    with patch.object(requests.Session,"send",send):
        result=azure.download(compare_spot=compare_spot)
    assert len(seen)==len(set(seen))==12
    return result


class AzureRates(unittest.TestCase):
    def test_only_windows_regular(self):
        rates = select(page(VM,dict(VM,meterName="D2s v5 Spot"),
                           dict(VM,productName="Virtual Machines Dsv5 Series"),
                           dict(VM,skuName="Standard_D2s_v5 Low Priority")),"japaneast",NOW)
        self.assertEqual(rates["Standard_D2s_v5"]["usd"],"0.216")

    def test_inconsistent_windows_identity_or_purchase_is_rejected(self):
        for change in (dict(skuId="DZH318Z08M9T/0114"),
                       dict(meterId="58113947-9687-5b07-9b30-5c185d14b2fa"),
                       dict(purchase="Spot"),dict(productId="DZH318Z0BQNH"),
                       dict(priority="Spot"),dict(reservationTerm="1 Year"),
                       dict(tierMinimumUnits=False)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                select(page(dict(VM,**change)),"japaneast",NOW)

    def test_ineligible_is_missing(self):
        for field,value in (("type","Reservation"),("armRegionName","eastus"),("tierMinimumUnits",1),
                            ("unitOfMeasure","1 Month"),("isPrimaryMeterRegion",False),
                            ("currencyCode","JPY"),("armSkuName","Standard_D2_v5"),
                            ("effectiveEndDate","2026-12-27T00:00:00Z"),
                            ("effectiveStartDate","2027-01-01T00:00:00Z")):
            with self.subTest(field=field):
                self.assertEqual(select(page(dict(VM,**{field:value})),"japaneast",NOW),{})

    def test_active_additional_tier_disqualifies_flat_price_in_either_order(self):
        entry = dict(VM,tierMinimumUnits=Decimal("0.0"),retailPrice=".01",unitPrice=".01")
        additional = dict(VM,tierMinimumUnits=1,effectiveStartDate=NOW.isoformat())
        self.assertEqual(select(page(entry),"japaneast",NOW)[azure.VM]["usd"],"0.01")
        for rows in ((entry,additional),(additional,entry),(additional,)):
            with self.subTest(rows=rows):
                self.assertEqual(select(page(*rows),"japaneast",NOW),{})

    def test_unrelated_or_inactive_tier_keeps_flat_price(self):
        additional = dict(VM,tierMinimumUnits=1)
        for change in (dict(armRegionName="japanwest"),dict(armSkuName="Standard_D2_v5"),
                       dict(effectiveStartDate="2027-01-01T00:00:00Z"),
                       dict(effectiveEndDate=NOW.isoformat())):
            with self.subTest(change=change):
                rates=select(page(VM,dict(additional,**change)),"japaneast",NOW)
                self.assertEqual(rates[azure.VM]["usd"],"0.216")
        b_series = dict(VM,**azure.REFERENCE["regions"]["japaneast"]["Standard_B2s"],
                        armSkuName="Standard_B2s",productName="Virtual Machines BS Series Windows",
                        skuName="B2s",meterName="B2s")
        rates=select(page(b_series,VM,dict(b_series,tierMinimumUnits=1)),"japaneast",NOW)
        self.assertEqual(set(rates),{azure.VM})

    def test_malformed_tier_minimum_is_not_a_flat_rate(self):
        without_minimum = dict(VM)
        del without_minimum["tierMinimumUnits"]
        malformed = [without_minimum]
        malformed.extend(dict(VM,tierMinimumUnits=value) for value in (
            None,True,False,"0",-1,Decimal("NaN"),Decimal("Infinity"),[]))
        for row in malformed:
            with self.subTest(row=row),self.assertRaises(ValueError):
                select(page(VM,row),"japaneast",NOW)

    def test_spot_requires_matching_windows_names_and_cannot_overlap_regular_ids(self):
        self.assertEqual(select(page(VM,SPOT),"japaneast",NOW,spot=True)[azure.VM]["purchase"],"Spot")
        self.assertEqual(select(page(SPOT),"japaneast",NOW),{})
        for change in (dict(skuName=VM["skuName"]),dict(meterName=VM["meterName"]),
                       dict(productName="Virtual Machines Dsv5 Series"),dict(type="DevTestConsumption"),
                       dict(armSkuName="Standard_B2s"),dict(armRegionName="japanwest"),
                       dict(effectiveEndDate=NOW.isoformat()),dict(isPrimaryMeterRegion=False)):
            with self.subTest(change=change):
                self.assertEqual(select(page(dict(SPOT,**change)),"japaneast",NOW,spot=True),{})
        for change in (dict(skuId=VM["skuId"]),dict(meterId=VM["meterId"]),dict(purchase="OnDemand")):
            with self.subTest(change=change),self.assertRaises(ValueError):
                select(page(dict(SPOT,**change)),"japaneast",NOW,spot=True)
        with self.assertRaises(ValueError):
            select(page(SPOT,SPOT),"japaneast",NOW,spot=True)

    def test_reference_cannot_be_mistaken_for_a_web_catalog(self):
        regular=synthetic_prices(compare_spot=False)
        report=synthetic_prices(compare_spot=True)
        self.assertNotIn("Spot",json.dumps(regular))
        self.assertNotIn("areas",report)
        self.assertNotIn("expires",report)
        self.assertTrue(report["referenceOnly"])
        self.assertFalse(report["reviewedSpotIds"])
        self.assertEqual({a["region"] for a in report["comparisons"]},{"japaneast","japanwest","eastus","westus2"})
        for area in report["comparisons"]:
            self.assertFalse(area["missing"])
            self.assertEqual(Decimal(area["oneHourUsd"]["onDemand"]),Decimal("2.02"))
            self.assertEqual(Decimal(area["oneHourUsd"]["spot"]),Decimal("0.09"))

    def test_incomplete_comparison_never_invents_free_resources(self):
        for removed,name in (("D2s v5 Spot","spot"),("D2s v5","onDemand"),("E10 LRS Disk","disk"),
                             ("Standard IPv4 Static Public IP","ip")):
            def omit(response,rows):
                response._content=json.dumps(page(*(r for r in rows if r["meterName"]!=removed))).encode()
            for area in synthetic_prices(compare_spot=True,transform=omit)["comparisons"]:
                self.assertEqual(area["missing"],[name])
                self.assertNotIn("oneHourUsd",area)

    def test_tiered_spot_and_addons_are_missing_without_reusing_entry_prices(self):
        for meter_name,report_component,catalog_component in (
            ("D2s v5 Spot","spot",None),
            ("E10 LRS Disk","disk","E10"),
            ("Standard IPv4 Static Public IP","ip","IPv4"),
        ):
            def add_tier(response,rows):
                extra=[dict(row,tierMinimumUnits=1,retailPrice="3",unitPrice="3")
                       for row in rows if row["meterName"]==meter_name and row["armRegionName"]=="japaneast"]
                response._content=json.dumps(page(*rows,*extra)).encode()

            with self.subTest(meter=meter_name):
                report=synthetic_prices(compare_spot=True,transform=add_tier)
                east=next(area for area in report["comparisons"] if area["region"]=="japaneast")
                self.assertEqual(east["missing"],[report_component])
                self.assertNotIn("oneHourUsd",east)
                self.assertTrue(all("oneHourUsd" in area for area in report["comparisons"] if area is not east))
                regular=synthetic_prices(compare_spot=False,transform=add_tier)
                east=next(area for area in regular["areas"] if area["region"]=="japaneast")
                self.assertEqual(east["missing"],[catalog_component] if catalog_component else [])
                self.assertIn(azure.VM,east["rates"])
                if catalog_component:
                    self.assertNotIn(catalog_component,east["rates"])

    def test_mixed_endpoints_bad_status_and_duplicate_fields_never_produce_a_catalog(self):
        def inconsistent(response,rows):
            response._content=json.dumps(page(VM)).encode()
        def redirect(response,rows):
            response.status_code=302
        def duplicate(response,rows):
            response._content=b'{"Count":0,'+response._content[1:]
        def repeat(response,rows):
            if len(rows)>1:
                response._content=json.dumps(page(*rows[:-1],dict(rows[-1],meterId=SPOT["meterId"]))).encode()
        for transform in (inconsistent,redirect,duplicate,repeat):
            with self.subTest(case=transform.__name__),self.assertRaises(ValueError):
                synthetic_prices(compare_spot=True,transform=transform)

    def test_ambiguous_or_incomplete(self):
        for data in (page(VM,VM),dict(page(VM),Count=2),dict(page(VM),NextPageLink="https://example.invalid"),
                     dict(page(VM),BillingCurrency="EUR"),page(dict(VM,unitPrice=".4")),
                     page(dict(VM,effectiveStartDate="2026-01-01"))):
            with self.assertRaises(ValueError):
                select(data,"japaneast",NOW)

    def test_invalid_prices(self):
        for price in ("NaN","Infinity","0","-1"):
            with self.assertRaises(ValueError):
                select(page(dict(VM,unitPrice=price,retailPrice=price)),"japaneast",NOW)

    def test_static_ip_and_monthly_disk_are_separate(self):
        ip = dict(VM,armSkuName="",serviceName="Virtual Network",productName="IP Addresses",
                  skuName="Standard",meterName="Standard IPv4 Static Public IP",isPrimaryMeterRegion=False,
                skuId="DZH318Z0BNXN/0016",meterId="9c150bf9-2bad-430e-a53c-c213804f49ef")
        disk = dict(VM,armSkuName="",serviceName="Storage",productName="Standard SSD Managed Disks",
                    skuName="E10 LRS",meterName="E10 LRS Disk",unitOfMeasure="1/Month",
                  skuId="DZH318Z0BP88/002W",meterId="0a008d1f-1193-4120-92b4-9d1437907f87")
        rates = select(page(ip,disk),"japaneast",NOW)
        self.assertEqual({k:v["unit"] for k,v in rates.items()},{"IPv4":"1 Hour","E10":"1/Month"})


if __name__=="__main__":
    unittest.main()
