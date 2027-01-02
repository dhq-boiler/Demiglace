"""DG52 G4/G5. Check the resources actually read, including contradictory nested data."""
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import azure_isolation as check
from azure_isolation_sample import sample, write
from azure_isolation_test import external_shape


class ArmInputTest(unittest.TestCase):
    def setUp(self):
        self.plan, self.data = sample(with_arm=True)
        self.sections = self.data["sections"]
        self.net = self.sections["network"]["value"]
        self.resources = self.net["arm"]
        self.vnet = self.resources["vnet"]["properties"]
        self.subnet = self.resources["subnet"]
        self.inline = self.vnet["subnets"][0]
        self.nsg = self.resources["nsg"]["properties"]
        self.policy = self.resources["policy"]["properties"]
        self.storage = self.sections["storage"]["value"]
        self.account = self.storage["arm"]["account"]["properties"]
        self.acl = self.account["networkAcls"]
        self.monitor = self.sections["monitors"]["value"]
        self.automation = self.monitor["automation"]
        self.actors = self.automation["arm"]

    def inspect(self, require_arm=True):
        return check.inspect(self.plan, self.data, "synthetic", check.timestamp(self.data["finishedAt"]),
                             require_arm=require_arm)

    def reject(self, obj, changes):
        saved = dict(obj)
        for prop, value in changes.items():
            with self.subTest(prop=prop), self.assertRaises(check.Hold):
                obj[prop] = value
                self.inspect()
            obj.clear()
            obj.update(saved)

    def test_g2_both_observers_and_the_only_deleter_acknowledge_before_provisioning(self):
        fixed = self.plan["window"]
        record = self.sections["monitors"]["value"]["window"]
        self.reject(record, dict(firstTemporaryRequestAt=fixed["start"], acknowledgements={}))
        for name, row in record["acknowledgements"].items():
            with self.subTest(actor=name):
                self.reject(row, dict(principalId=self.plan["principals"]["launcher"], epoch=2,
                                      attempt=self.plan["subscription"], start=record["firstTemporaryRequestAt"],
                                      deadline=self.data["startedAt"], acceptedAt=self.data["startedAt"]))
                row["acceptedAt"] = record["firstTemporaryRequestAt"]
                self.assertEqual(self.inspect(), 68)
        record["firstTemporaryRequestAt"] = self.data["startedAt"]
        record["acknowledgements"]["standby"]["acceptedAt"] = self.data["startedAt"]
        standby = self.sections["monitors"]["value"]["observers"]["standby"]
        standby["heartbeat"] = (check.timestamp(self.data["startedAt"])-timedelta(seconds=1)).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        with self.assertRaisesRegex(check.Hold, "heartbeat-before-ready"):
            self.inspect()

    def test_g2_even_a_unanimous_deadline_cannot_cover_more_than_the_original_thirty_minutes(self):
        stamp = "%Y-%m-%dT%H:%M:%SZ"
        captured = check.timestamp(self.data["startedAt"])
        window = self.sections["monitors"]["value"]["window"]
        for seconds_remaining, extra in ((31, 0), (30, 0), (29, 0), (1, 0), (0, 0), (-1, 0), (120, 1)):
            with self.subTest(remaining=seconds_remaining, extended=extra):
                deadline = captured + timedelta(seconds=seconds_remaining)
                start = deadline - timedelta(seconds=1800+extra)
                fixed = dict(start=start.strftime(stamp), deadline=deadline.strftime(stamp))
                self.plan["window"] = fixed
                self.data["planDigest"] = sha256(check.canonical(self.plan)).hexdigest()
                window["firstTemporaryRequestAt"] = (start+timedelta(seconds=2)).strftime(stamp)
                for ack in window["acknowledgements"].values():
                    ack.update(fixed, acceptedAt=(start+timedelta(seconds=1)).strftime(stamp))
                for actor in self.actors.values():
                    actor["activeJobs"][0]["properties"]["startTime"] = fixed["start"]
                if seconds_remaining == 31:
                    self.assertEqual(self.inspect(), 68)
                elif 0 < seconds_remaining <= 30:
                    with self.assertRaisesRegex(check.Hold, "window-no-room"):
                        self.inspect()
                else:
                    with self.assertRaisesRegex(check.Hold, "^window$"):
                        self.inspect()

    def test_g1_account_limit_is_regional_and_includes_the_three_already_created_accounts(self):
        self.automation["activeAccountIds"].reverse()
        for value in (3, 10):
            self.automation["accountLimit"] = value
            self.assertEqual(self.inspect(), 68)
        for value in (None, True, 0, 1, 2, "3", 3.0):
            self.reject(self.automation, {"accountLimit": value})
        self.reject(self.automation, dict(region="japanwest", subscriptionId=self.plan["tenant"]))
        ids = self.automation["activeAccountIds"]
        for other in ([], ids[1:], [*ids, ids[0]], [ids[1], *ids[1:]], ids[:-1] + [ids[0]+"/other"]):
            self.reject(self.automation, {"activeAccountIds": other})

    def test_g1_live_jobs_are_bound_to_the_original_acknowledgements(self):
        acks = self.monitor["window"]["acknowledgements"]
        for actor, row in self.actors.items():
            job, = row["activeJobs"]
            self.reject(row, dict(activeJobs=[]))
            self.reject(row, dict(activeJobs=[job, job]))
            self.reject(job, dict(name="another", id=job["id"]+"-copy", type="other"))
            props = job["properties"]
            self.reject(props, dict(jobId=self.plan["attempt"], endTime=self.data["startedAt"], status="Suspended",
                                    provisioningState="Failed",
                                    startTime=self.data["finishedAt"], runbook={"name": "other"}, runOn="hybrid",
                                    parameters={"attempt": self.plan["subscription"]}))
            props["startTime"] = acks[actor]["acceptedAt"]
            self.assertEqual(self.inspect(), 68)
            self.reject(props, dict(startTime="2027-01-02T00:00:99Z"))
        acks["standby"]["jobId"] = acks["primary"]["jobId"]
        self.actors["standby"]["activeJobs"][0]["properties"]["jobId"] = acks["primary"]["jobId"]
        with self.assertRaisesRegex(check.Hold, "duplicate-job"):
            self.inspect()

    def test_g4_automation_identities_must_be_dedicated_to_the_planned_actors(self):
        for name, row in self.actors.items():
            account = row["account"]
            account["location"] = "japaneast"
            self.assertEqual(self.inspect(), 68)
            self.reject(account, dict(location="japanwest", type="other", name="unknown", id=account["id"]+"2"))
            self.reject(account["properties"], dict(state="Suspended", disableLocalAuth=False, publicNetworkAccess=True))
            another = "primary" if name != "primary" else "standby"
            self.reject(account["identity"], dict(tenantId=self.plan["subscription"],
                                                  principalId=self.plan["principals"][another],
                                                  type="SystemAssigned, UserAssigned",
                                                  userAssignedIdentities={"other": {}}))
        planned = self.plan["automationAccounts"]
        planned["standby"] = planned["primary"]
        self.data["planDigest"] = sha256(check.canonical(self.plan)).hexdigest()
        with self.assertRaisesRegex(check.Hold, "automation-plan"):
            self.inspect()

    def test_g4_guest_application_and_container_principal_are_the_same_managed_identity(self):
        arm = self.sections["inventory"]["value"]["arm"]
        guest = arm["guestIdentity"]
        self.reject(guest, dict(location="japanwest", name="other", id=guest["id"]+"2", type="other"))
        self.reject(guest["properties"], dict(tenantId=self.plan["subscription"],
                                             principalId=self.plan["principals"]["reaper"],
                                             clientId=self.plan["principals"]["guest"], isolationScope="unknown"))
        self.plan["guestClientId"] = self.plan["principals"]["guest"]
        guest["properties"]["clientId"] = self.plan["guestClientId"]
        self.data["planDigest"] = sha256(check.canonical(self.plan)).hexdigest()
        with self.assertRaisesRegex(check.Hold, "principal-overlap"):
            self.inspect()

    def test_g4_guest_has_no_other_attached_resource_or_federated_credential_before_submission(self):
        arm = self.sections["inventory"]["value"]["arm"]
        for key in ("federation", "associations"):
            self.reject(arm[key], dict(identityId=arm[key]["identityId"] + "2", value=[{}], nextLink="unread"))
            saved = arm.pop(key)
            with self.assertRaises(check.Hold):
                self.inspect()
            arm[key] = saved
        for invalid in (None, False, 1):
            self.reject(arm["associations"], dict(resourceInventoryChecked=invalid))
        arm["associations"].pop("resourceInventoryChecked")
        with self.assertRaises(check.Hold):
            self.inspect()

    def test_g5_missing_automation_data_never_falls_back_to_monitor_names(self):
        for obj, key in ((self.automation, "accountLimit"), (self.actors, "primary"),
                         (self.actors["reaper"]["account"], "identity"), (self.monitor, "automation")):
            saved = obj.pop(key)
            for strict in (True, False):
                with self.subTest(missing=key, strict=strict), self.assertRaises(check.Hold):
                    self.inspect(strict)
            obj[key] = saved

    def test_g4_nested_identifiers_and_rule_priorities_are_independent_of_order_or_optional_type(self):
        self.assertEqual(self.inspect(), 68)
        self.nsg["securityRules"].reverse()
        self.resources["nsg"]["id"] = self.resources["nsg"]["id"].upper()
        for entry in [self.inline, *self.nsg["securityRules"], *self.policy["serviceEndpointPolicyDefinitions"]]:
            del entry["type"]
        self.assertEqual(self.inspect(), 68)
        self.reject(self.inline, dict(type="Microsoft.Network/virtualNetworks/other"))

    def test_g4_each_resource_requires_the_exact_trial_location_and_complete_state(self):
        for row in [*self.resources.values(), *self.storage["arm"].values()]:
            with self.subTest(kind=row["type"]):
                self.reject(row, dict(id=row["id"] + "-other", type="wrong", name="wrong"))
                if "location" in row:
                    self.reject(row, dict(location="japanwest"))
                if "provisioningState" in row["properties"]:
                    self.reject(row["properties"], dict(provisioningState="Updating"))

    def test_g4_subnet_must_still_match_even_with_the_same_version(self):
        self.reject(self.inline, dict(etag="previous"))
        self.reject(self.subnet["properties"], dict(defaultOutboundAccess=0, addressPrefix="10.95.0.0/26"))
        self.reject(self.vnet, dict(defaultPublicNatGateway={"id": "other"}, virtualNetworkPeerings=[{}],
                                    subnets=[self.inline]*2, dhcpOptions=dict(dnsServers=["192.0.2.90"])))
        self.reject(self.net, dict(publicAddresses=[{}], loadBalancers=[{}]))
        self.inline["properties"] = current = self.subnet["properties"]
        self.reject(current, dict(defaultOutboundAccess=True, serviceEndpoints=[], serviceEndpointPolicies=[],
                                  networkSecurityGroup=dict(id="other"), natGateway=dict(id="gateway"),
                                  sharingScope="Tenant", serviceGateway={}, ipConfigurations=[{}],
                                  delegations=[{}], routeTable={}, privateEndpoints=[{}],
                                  serviceAssociationLinks=[{}], applicationGatewayIPConfigurations=[{}]))
        self.reject(current["serviceEndpoints"][0], dict(service="Microsoft.Sql", locations=["eastus"],
                                                          provisioningState="Failed", networkIdentifier={}))

    def test_g4_extra_egress_and_plural_selectors_stop_verification(self):
        rules = self.nsg["securityRules"]
        self.reject(self.nsg, dict(subnets=[], networkInterfaces=[{}], securityRules=rules+rules[:1],
                                  defaultSecurityRules=[dict(properties=dict(priority=105))]))
        allow = next(r for r in rules if r["properties"]["access"] == "Allow")
        self.reject(allow, dict(id=rules[0]["id"]))
        self.reject(allow["properties"], dict(destinationAddressPrefix="Storage", destinationPortRange="*",
                    direction="Inbound", priority=111, sourceAddressPrefixes=["*"], destinationPortRanges=["80"],
                    destinationAddressPrefixes=["Internet"], destinationApplicationSecurityGroups=[dict(id="x")]))
        self.reject(rules[0]["properties"], dict(access="Allow", priority=99))

    def test_g4_endpoint_policy_must_select_one_storage_account_and_one_subnet(self):
        defs = self.policy["serviceEndpointPolicyDefinitions"]
        self.reject(self.policy, dict(serviceAlias="alias", contextualServiceEndpointPolicies=["more"],
                                     subnets=[dict(id="other")], serviceEndpointPolicyDefinitions=defs*2))
        props = defs[0]["properties"]
        target = props["serviceResources"][0]
        self.reject(props, dict(service="Microsoft.Sql", serviceResources=[target, target+"2"]))
        self.reject(props, dict(serviceResources=[target.split("/providers/")[0]]))

    def test_g4_ipv6_additional_addresses_or_trusted_bypass_cannot_hide_behind_the_ipv4_rule(self):
        self.reject(self.acl, dict(ipv6Rules=[dict(value="2001:db8::1", action="Allow")],
                                   ipRules=self.acl["ipRules"]*2, resourceAccessRules=[{}],
                                   virtualNetworkRules=self.acl["virtualNetworkRules"]*2, bypass="AzureServices",
                                   defaultAction="Allow", unrecognizedRules=[]))
        self.reject(self.acl["virtualNetworkRules"][0], dict(id="other", state="Provisioning", action="Deny"))
        self.reject(self.acl["ipRules"][0], dict(value="192.0.2.0/24"))
        del self.acl["ipv6Rules"]
        with self.assertRaises(check.Hold):
            self.inspect()

    def test_g4_alternate_access_and_cross_trial_containers(self):
        self.reject(self.account, dict(allowSharedKeyAccess=True, supportsHttpsTrafficOnly=False, isNfsV3Enabled=True,
                                      isSftpEnabled=True, allowCrossTenantReplication=True, isLocalUserEnabled=True,
                                      allowBlobPublicAccess=True, privateEndpointConnections=[{}],
                                      publicNetworkAccess="Disabled", minimumTlsVersion="TLS1_0"))
        for name in ("package", "results"):
            self.reject(self.storage["arm"][name]["properties"],
                        dict(publicAccess="Blob", deleted=True, leaseStatus="Locked", leaseState="Leased"))
        self.reject(self.storage["arm"], dict(results=self.storage["arm"]["package"]))
        self.reject(self.storage, dict(localUsers=[{}], unreviewedAccess=["unknown"], digests={}, blobs=[{}],
                                       pendingBlocks=[{}]))

    def test_g5_arm_cannot_downgrade_to_a_partial_or_normalized_capture(self):
        old_plan, old = sample()
        for k in ("compute", "inventory", "network", "storage", "authorization"):
            with self.subTest(k=k):
                original = self.sections[k]["value"]
                self.sections[k]["value"] = old["sections"][k]["value"]
                for strict in (True, False):
                    with self.assertRaisesRegex(check.Hold, "arm-incomplete"):
                        self.inspect(strict)
                self.sections[k]["value"] = original
        for resources in (self.resources, self.storage["arm"]):
            for k in list(resources):
                with self.subTest(k=k), self.assertRaises(check.Hold):
                    row = resources.pop(k)
                    self.inspect()
                resources[k] = row
        self.plan, self.data = old_plan, old
        self.assertEqual(self.inspect(False), 68)
        with self.assertRaisesRegex(check.Hold, "arm-incomplete"):
            self.inspect()

    def test_g5_missing_or_unreadable_properties_report_only_the_source(self):
        labels = dict(vnet="vnet", subnet="subnet", nsg="nsg", policy="endpoint-policy",
                      account="storage-account", package="container", results="container")
        for source in ("network", "storage"):
            for key, resource in self.sections[source]["value"]["arm"].items():
                saved = resource.pop("properties")
                for missing in (True, False):
                    if not missing:
                        resource["properties"] = "redacted-fixture"
                    with self.assertRaisesRegex(check.Hold, "^" + labels[key] + "$"):
                        self.inspect()
                resource["properties"] = saved
        for obj, key, stage in ((self.subnet, "etag", "network"), (self.account, "networkAcls", "storage")):
            saved = obj.pop(key)
            with self.assertRaisesRegex(check.Hold, "^" + stage + "-response$"):
                self.inspect()
            obj[key] = saved

    def test_g5_reference_to_automation_requires_evidence_of_the_provider(self):
        providers = self.sections["subscription"]["value"]["registered"]
        providers.remove("Microsoft.Automation")
        with self.assertRaisesRegex(check.Hold, "subscription"):
            self.inspect()

    def test_g1_consistent_summaries_cannot_replace_the_quota_family_of_the_actual_size(self):
        compute = self.sections["compute"]["value"]
        self.plan["family"] = compute["machine"]["family"] = compute["quota"][1]["name"] = "standarddsv7family"
        self.data["planDigest"] = sha256(check.canonical(self.plan)).hexdigest()
        with self.assertRaisesRegex(check.Hold, "^compute-arm-family$"):
            self.inspect()

    def test_g5_the_cli_compares_real_shape_without_credentials_or_leaking_input_on_error(self):
        with TemporaryDirectory() as temp, patch("socket.socket", side_effect=AssertionError("network")), \
                patch("subprocess.Popen", side_effect=AssertionError("process")):
            folder = Path(temp) / "draft"
            with redirect_stdout(StringIO()):
                write(folder, with_arm=True)

            def run(mode, code):
                args = ["--require-arm", mode]
                for name in ("plan", "snapshot"):
                    f = folder / (name + ".json")
                    args.extend([str(f), sha256(f.read_bytes()).hexdigest()])
                with redirect_stdout(StringIO()) as message:
                    self.assertEqual(check.main(args), code)
                text = message.getvalue()
                self.assertEqual(len(text.splitlines()), 1)
                self.assertIn("NO LAUNCH", text)
                self.assertNotIn(str(folder), text)
                return text

            self.assertIn("SYNTHETIC | ARM", run("--sample", 0))
            self.assertIn("HOLD", run("--readback", 2))
            plan, snapshot = external_shape(with_arm=True)
            (folder / "plan.json").write_bytes(check.canonical(plan))
            (folder / "snapshot.json").write_bytes(check.canonical(snapshot))
            self.assertIn("READBACK | ARM", run("--readback", 0))
            jobs = snapshot["sections"]["monitors"]["value"]["automation"]["arm"]
            for row in jobs.values():
                job = row["activeJobs"][0]
                job["properties"]["status"] = "redacted-fixture"
                (folder / "snapshot.json").write_bytes(check.canonical(snapshot))
                msg = run("--readback", 2)
                self.assertIn("automation-job", msg)
                self.assertNotIn("redacted-fixture", msg)
                self.assertNotIn(job["id"], msg)
                job["properties"]["status"] = "Running"
            for section in ("inventory", "network", "storage"):
                for k in snapshot["sections"][section]["value"]["arm"]:
                    other = deepcopy(snapshot)
                    resource = other["sections"][section]["value"]["arm"][k]
                    resource["id"] = "redacted-fixture"
                    (folder / "snapshot.json").write_bytes(check.canonical(other))
                    msg = run("--readback", 2)
                    self.assertNotIn("redacted-fixture", msg)
                    self.assertNotIn(plan["subscription"], msg)


if __name__ == "__main__":
    unittest.main()
