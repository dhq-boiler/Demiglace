import copy
import unittest
from uuid import UUID

from azure_isolation_compute import check, sample
from azure_isolation_policy import Hold, platform


FAMILY = "standarddasv7family"
OTHER_FAMILY = "standarddsv7family"
SUBSCRIPTION = str(UUID(int=52))


def usage(name, limit, used=0):
    return dict(name=dict(value=name, localizedValue="vCPUs"), unit="Count", currentValue=used, limit=limit)


def fixture():
    plan = dict(subscription=SUBSCRIPTION, family=FAMILY)
    compute = dict(machine=platform(plan), osGiB=127, quota=[
        dict(name=name, unit="Count", currentValue=0, limit=2) for name in ("cores", FAMILY)])
    sku = dict(name="Standard_D2as_v7", tier="Standard", resourceType="virtualMachines", family="standardDASv7Family",
               locations=["JapanEast", "japanwest"], locationInfo=[dict(location="japaneast", zones=["1", "2", "3"])],
               restrictions=[], capabilities=[dict(name=key, value=value) for key, value in (
                   ("vCPUs", "2"), ("vCPUsAvailable", "2"), ("MemoryGB", "8.0"), ("CpuArchitectureType", "x64"),
                   ("HyperVGenerations", "V1,V2"), ("DiskControllerTypes", "SCSI, NVMe"), ("TrustedLaunchDisabled", "False"))])
    compute["arm"] = dict(
        skus=dict(subscriptionId=SUBSCRIPTION, region="japaneast", value=[sku]),
        usages=dict(subscriptionId=SUBSCRIPTION, region="japaneast", nextLink=None,
                    value=[usage("cores", 2), usage("StandardDASv7Family", 2), usage(OTHER_FAMILY, 50),
                           usage("lowPriorityCores", 100)]))
    return plan, compute, sku


class ComputeTest(unittest.TestCase):
    def assert_hold(self, stage, plan, compute):
        with self.assertRaises(Hold) as caught:
            check(plan, compute)
        self.assertEqual(str(caught.exception), stage)

    def test_g1_matching_arm_reads_at_two_free_cores(self):
        plan, compute, _ = fixture()
        before = copy.deepcopy(compute)
        self.assertIsNone(check(plan, compute))
        self.assertEqual(compute, before)

    def test_g1_matching_family_is_read_from_sku(self):
        plan, compute, sku = fixture()
        plan["family"] = compute["machine"]["family"] = compute["quota"][1]["name"] = "standarddas_xv7family"
        sku["family"] = "standardDAS_Xv7Family"
        compute["arm"]["usages"]["value"][1]["name"]["value"] = sku["family"]
        self.assertIsNone(check(plan, compute))

    def test_g1_absent_optional_sku_fields(self):
        plan, compute, sku = fixture()
        del sku["locationInfo"]
        sku["capabilities"] = [row for row in sku["capabilities"] if
                               row["name"] not in ("vCPUsAvailable", "TrustedLaunchDisabled")]
        self.assertIsNone(check(plan, compute))

    def test_g1_rejects_wrong_read_scope(self):
        for key in ("skus", "usages"):
            for field, value in (("subscriptionId", "other"), ("region", "japanwest")):
                with self.subTest(page=key, field=field):
                    plan, compute, _ = fixture()
                    compute["arm"][key][field] = value
                    self.assert_hold("compute-arm-scope", plan, compute)

    def test_g1_rejects_wrong_sku_kind_or_region(self):
        for field, value, stage in (
            ("name", "Standard_D2s_v7", "compute-arm-sku-count"),
            ("resourceType", "disks", "compute-arm-sku"),
            ("tier", "Basic", "compute-arm-sku"),
            ("locations", ["japanwest"], "compute-arm-sku-region"),
            ("locations", ["JapanEast", "japaneast"], "compute-arm-sku-region"),
            ("locationInfo", [dict(location="japanwest")], "compute-arm-sku-region"),
            ("restrictions", [dict(type="Zone")], "compute-arm-restrictions"),
        ):
            with self.subTest(field=field, value=value):
                plan, compute, sku = fixture()
                sku[field] = value
                self.assert_hold(stage, plan, compute)

    def test_g1_rejects_wrong_sku_capabilities(self):
        for name, value, stage in (
            ("vCPUs", "4", "compute-arm-sku-shape"),
            ("vCPUsAvailable", "1", "compute-arm-sku-shape"),
            ("MemoryGB", "7.9", "compute-arm-sku-shape"),
            ("CpuArchitectureType", "Arm64", "compute-arm-sku-shape"),
            ("HyperVGenerations", "V1", "compute-arm-sku-boot"),
            ("DiskControllerTypes", "SCSI", "compute-arm-sku-boot"),
            ("DiskControllerTypes", "NVMe,NVMe", "compute-arm-sku-boot"),
            ("TrustedLaunchDisabled", "True", "compute-arm-trusted-launch"),
            ("TrustedLaunchDisabled", "unknown", "compute-arm-trusted-launch"),
        ):
            with self.subTest(name=name, value=value):
                plan, compute, sku = fixture()
                next(row for row in sku["capabilities"] if row["name"] == name)["value"] = value
                self.assert_hold(stage, plan, compute)

    def test_g1_requires_two_free_cores_in_both_normal_quotas(self):
        for index in (0, 1):
            for limit in (0, 1):
                with self.subTest(row=index, free=limit):
                    plan, compute, _ = fixture()
                    compute["arm"]["usages"]["value"][index]["limit"] = limit
                    compute["quota"][index]["limit"] = limit
                    self.assert_hold("compute-arm-quota-capacity", plan, compute)

    def test_g1_rejects_use_even_with_two_free_cores(self):
        for index in (0, 1):
            with self.subTest(row=index):
                plan, compute, _ = fixture()
                for row in (compute["arm"]["usages"]["value"][index], compute["quota"][index]):
                    row.update(currentValue=1, limit=3)
                self.assert_hold("compute-arm-quota-in-use", plan, compute)

    def test_g4_rejects_consistent_legacy_projection_with_wrong_family(self):
        plan, compute, _ = fixture()
        plan["family"] = compute["machine"]["family"] = compute["quota"][1]["name"] = OTHER_FAMILY
        self.assert_hold("compute-arm-family", plan, compute)

    def test_g4_rejects_quota_from_an_unrelated_family_or_spot(self):
        for index in (0, 1):
            with self.subTest(missing=index):
                plan, compute, _ = fixture()
                del compute["arm"]["usages"]["value"][index]
                self.assert_hold("compute-arm-quota-family", plan, compute)

    def test_g4_rejects_disagreement_with_normalized_machine(self):
        for field, value in (("name", "Standard_D2s_v7"), ("family", OTHER_FAMILY), ("region", "japanwest"),
                             ("vCPUs", "2"), ("memoryGiB", 8.0), ("trustedLaunch", 1), ("restrictions", None)):
            with self.subTest(field=field):
                plan, compute, _ = fixture()
                compute["machine"][field] = value
                self.assert_hold("compute-arm-machine-mismatch", plan, compute)

    def test_g4_rejects_disagreement_with_normalized_quota(self):
        for field, value in (("name", OTHER_FAMILY), ("name", "cores"), ("name", []), ("limit", 3),
                             ("unit", "vCPUs"), ("currentValue", False), ("limit", 2.0)):
            with self.subTest(field=field, value=value):
                plan, compute, _ = fixture()
                compute["quota"][1][field] = value
                self.assert_hold("compute-arm-quota-mismatch", plan, compute)

    def test_g5_legacy_input_requires_arm_evidence_in_this_check(self):
        plan, compute, _ = fixture()
        del compute["arm"]
        self.assert_hold("compute-arm-incomplete", plan, compute)

    def test_g5_rejects_incomplete_pages(self):
        for key in ("skus", "usages"):
            for field, value in (("nextLink", "secret-continuation"), ("value", None), ("errors", ["failure"])):
                with self.subTest(page=key, field=field):
                    plan, compute, _ = fixture()
                    compute["arm"][key][field] = value
                    self.assert_hold("compute-arm-pages", plan, compute)

    def test_g5_rejects_ambiguous_sku_and_usage_rows(self):
        plan, compute, sku = fixture()
        compute["arm"]["skus"]["value"].append(dict(sku, name=sku["name"].lower()))
        self.assert_hold("compute-arm-sku-count", plan, compute)
        for name in ("CORES", FAMILY.upper(), OTHER_FAMILY.upper()):
            with self.subTest(name=name):
                plan, compute, _ = fixture()
                compute["arm"]["usages"]["value"].append(usage(name, 2))
                self.assert_hold("compute-arm-usage", plan, compute)

    def test_g5_rejects_missing_and_duplicate_sku_capabilities(self):
        plan, compute, sku = fixture()
        sku["capabilities"].append(dict(name="memorygb", value="8"))
        self.assert_hold("compute-arm-capabilities", plan, compute)
        plan, compute, sku = fixture()
        del sku["capabilities"][0]
        self.assert_hold("compute-arm-sku-shape", plan, compute)
        plan, compute, sku = fixture()
        del sku["restrictions"]
        self.assert_hold("compute-arm-restrictions", plan, compute)

    def test_g5_rejects_invalid_usage_rows(self):
        for field, value in (("name", "cores"), ("name", dict(localizedValue="cores")), ("unit", "vCPUs"),
                             ("currentValue", -1), ("currentValue", 3), ("currentValue", False),
                             ("limit", 2.0), ("limit", 2_147_483_648)):
            with self.subTest(field=field, value=value):
                plan, compute, _ = fixture()
                compute["arm"]["usages"]["value"][0][field] = value
                self.assert_hold("compute-arm-usage", plan, compute)

    def test_sample_produces_arm_pages(self):
        plan, compute, _ = fixture()
        del compute["arm"]
        compute["arm"] = sample(plan, compute)
        self.assertIsNone(check(plan, compute))


if __name__ == "__main__":
    unittest.main()
