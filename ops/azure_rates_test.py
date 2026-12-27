"""Synthetic Azure Retail Prices responses. No network calls."""
from datetime import datetime, timezone
import unittest
from azure_rates import select

NOW = datetime(2026,12,27,tzinfo=timezone.utc)
VM = dict(armRegionName="japaneast",armSkuName="Standard_D2s_v5",serviceName="Virtual Machines",
          productName="Virtual Machines Dsv5 Series Windows",skuName="Standard_D2s_v5",meterName="D2s v5",
          type="Consumption",currencyCode="USD",unitOfMeasure="1 Hour",tierMinimumUnits=0,
          retailPrice=".216",unitPrice=".216",effectiveStartDate="2026-01-01T00:00:00Z",
          isPrimaryMeterRegion=True,meterId="12345678-1234-5678-9012-123456789012",skuId="test")


def page(*rows):
    return dict(Items=list(rows),Count=len(rows),BillingCurrency="USD",NextPageLink=None)


class AzureRates(unittest.TestCase):
    def test_only_windows_regular(self):
        rates = select(page(VM,dict(VM,meterName="D2s v5 Spot"),
                           dict(VM,productName="Virtual Machines Dsv5 Series"),
                           dict(VM,skuName="Standard_D2s_v5 Low Priority")),"japaneast",NOW)
        self.assertEqual(rates["Standard_D2s_v5"]["usd"],"0.216")

    def test_ineligible_is_missing(self):
        for field,value in (("type","Reservation"),("armRegionName","eastus"),("tierMinimumUnits",1),
                            ("unitOfMeasure","1 Month"),("isPrimaryMeterRegion",False),
                            ("currencyCode","JPY"),("armSkuName","Standard_D2_v5"),
                            ("effectiveEndDate","2026-12-27T00:00:00Z"),
                            ("effectiveStartDate","2027-01-01T00:00:00Z")):
            with self.subTest(field=field):
                self.assertEqual(select(page(dict(VM,**{field:value})),"japaneast",NOW),{})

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
                  skuName="Standard",meterName="Standard IPv4 Static Public IP",isPrimaryMeterRegion=False)
        disk = dict(VM,armSkuName="",serviceName="Storage",productName="Standard SSD Managed Disks",
                    skuName="E10 LRS",meterName="E10 LRS Disk",unitOfMeasure="1/Month")
        rates = select(page(ip,disk),"japaneast",NOW)
        self.assertEqual({k:v["unit"] for k,v in rates.items()},{"IPv4":"1 Hour","E10":"1/Month"})


if __name__=="__main__":
    unittest.main()
