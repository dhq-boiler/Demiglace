"""Offline contract checks for dedicated DG52 access and network evidence."""
from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import azure_isolation as check
import azure_isolation_policy as policy
from azure_isolation_sample import as_arm, sample, write


def external_shape(*, with_arm=False):
    # Exercise the readback parser with invented values only. Leave the example files synthetic.
    raw = json.dumps(sample(with_arm=with_arm)).replace('"synthetic"', '"readback"').replace("192.0.2.52", "1.1.1.1")
    raw = raw.replace("exampledg52only", "dg52" + uuid4().hex[:12])
    for letter in "abc":
        raw = raw.replace(letter*64, sha256(("unit-test-"+letter).encode()).hexdigest())
    for i in range(1, 450):
        before, after = check.FIXTURE_PREFIX + f"{i:012}", str(uuid4())
        raw = raw.replace(before, after).replace(before.replace("-", ""), after.replace("-", ""))
    plan, data = json.loads(raw)
    data["planDigest"] = sha256(check.canonical(plan)).hexdigest()
    return plan, data


class IsolationTest(unittest.TestCase):
    def setUp(self):
        self.plan, self.data = sample()
        self.now = check.timestamp(self.data["finishedAt"])
        self.parts = self.data["sections"]
        self.auth = self.parts["authorization"]["value"]
        self.actors = self.plan["principals"]

    def run_check(self, **change):
        return check.inspect(**dict(dict(plan=self.plan, snapshot=self.data, mode="synthetic", now=self.now), **change))

    def rejects(self, obj, *changes):
        for key, wrong in changes:
            prior = obj[key]
            try:
                with self.subTest(field=key), self.assertRaises(check.Hold):
                    obj[key] = wrong
                    self.run_check()
            finally:
                obj[key] = prior

    def role(self, actor, scope):
        target = policy.paths(self.plan)[scope]
        row, = [r for r in self.auth["assignments"]
                if r["principalId"] == self.actors[actor] and r["scope"] == target]
        definition, = [r for r in self.auth["definitions"] if r["id"] == row["roleDefinitionId"]]
        return row, definition["permissions"][0]

    def test_g1_no_network_setup_privilege_or_second_deleter(self):
        self.assertEqual(self.run_check(), 68)
        grants = list(policy.grants())
        self.assertEqual(Counter(a for a, *_ in grants),
                         dict(primary=15, standby=15, reaper=24, launcher=11, guest=2, collector=1))
        self.assertEqual({a for a, _, _, op in grants if op.endswith("/delete")}, {"reaper"})
        self.assertEqual({s for _, s, _, op in grants if op.endswith("/delete")}, {"work", "net"})
        for name in ("primary", "standby"):
            self.assertTrue(all(op.endswith("/read") for a, _, _, op in grants if a == name))
        for name in ("primary", "standby", "reaper"):
            row, _ = self.role(name, "work")
            self.rejects(row, ("scope", policy.paths(self.plan)["archive"]),
                         ("scope", policy.paths(self.plan)["subscription"]), ("principalId", self.actors["networkSetup"]))

    def test_g1_simultaneous_ownership_stale_heartbeat_and_pc_dependence_block_setup(self):
        monitors = self.parts["monitors"]["value"]
        self.rejects(monitors, ("epoch", True), ("active", self.actors["standby"]), ("pending", ["pending"]),
                     ("fenced", 1), ("ready", False), ("executor", self.actors["primary"]))
        backup = monitors["observers"]["standby"]
        self.rejects(backup, ("id", self.actors["primary"]), ("state", "active"), ("epoch", 2),
                     ("attempt", str(uuid4())), ("guestDependent", True), ("pcDependent", True))
        for age in (-1, 60, 61):
            backup["heartbeat"] = (self.now-timedelta(seconds=age)).strftime("%Y-%m-%dT%H:%M:%SZ")
            if age == 60:
                self.run_check()
            else:
                with self.assertRaisesRegex(check.Hold, "heartbeat"):
                    self.run_check()

    def test_g2_both_ids_and_the_trial_are_bound_to_every_section(self):
        self.rejects(self.actors, ("guest", self.actors["reaper"]), ("collector", self.plan["tenant"]))
        self.rejects(self.plan, ("storageAccount", "otherstore"), ("family", "standarddsv5family"))
        self.rejects(self.data, ("planDigest", "0"*64), ("source", "readback"))
        for row in self.parts.values():
            self.rejects(row, ("tenant", str(uuid4())), ("subscription", str(uuid4())), ("attempt", str(uuid4())))
        self.rejects(self.parts["subscription"]["value"], ("name", "other"), ("state", "Disabled"),
                     ("region", "japanwest"), ("tag", None), ("registered", []))

    def test_g2_missing_quota_version_architecture_and_nvme(self):
        compute = self.parts["compute"]["value"]
        self.rejects(compute, ("osGiB", 129), ("osGiB", True), ("quota", []))
        for row in compute["quota"]:
            self.rejects(row, ("currentValue", 1), ("limit", True), ("limit", 0), ("limit", 1),
                         ("name", "standarddsv5family"))
        self.rejects(compute["machine"], ("latest", "latest"), ("imageState", "ScheduledForDeprecation"),
                     ("image", "2022-datacenter-g2"), ("restrictions", ["zone"]), ("diskController", "SCSI"),
                     ("imageNVMe", 1), ("imageTrustedLaunch", False), ("imageGeneration", "V1"),
                     ("architecture", "Arm64"), ("memoryGiB", 4), ("vCPUs", 4))

    def test_g3_all_inherited_or_unreviewed_grants_stop_the_check(self):
        for name in policy.REVIEW:
            self.rejects(self.auth["coverage"], (name, False), (name, None))
        self.rejects(self.auth, ("blockers", ["CanNotDelete"]), ("blockers", ["denyAssignment"]),
                     ("definitions", self.auth["definitions"][:-1]), ("assignments", self.auth["assignments"][:-1]),
                     ("assignments", self.auth["assignments"]*2))
        assignment, permissions = self.role("launcher", "work")
        self.rejects(assignment, ("via", "group"), ("via", "inherited"), ("condition", "unknown"),
                     ("principalType", "Group"))
        self.rejects(permissions, ("notActions", ["*/delete"]), ("actions", ["*"]),
                     ("actions", permissions["actions"][:-1]), ("actions", permissions["actions"]*2))

    def test_g3_vm_writer_cannot_select_a_different_identity_or_run_commands(self):
        row, _ = self.role("launcher", "guest")
        self.rejects(row, ("scope", policy.paths(self.plan)["control"]))
        _, permissions = self.role("launcher", "work")
        for op in ("Microsoft.Compute/virtualMachines/runCommand/action", "Microsoft.Compute/disks/beginGetAccess/action",
                   "Microsoft.Compute/virtualMachines/extensions/write", "Microsoft.Authorization/roleAssignments/write",
                   "Microsoft.Storage/storageAccounts/listKeys/action"):
            self.rejects(permissions, ("actions", permissions["actions"] + [op]))

    def test_g3_arm_pages_never_collapse_another_scope_or_ignore_delegation(self):
        arm = as_arm(self.plan, self.auth)
        self.parts["authorization"]["value"] = arm
        self.assertEqual(self.run_check(), 68)
        definitions, assignments = arm["roleDefinitions"], arm["roleAssignments"]
        self.rejects(assignments, ("nextLink", "unread"), ("value", assignments["value"][1:]))
        self.rejects(definitions, ("value", definitions["value"][:-1]))
        row = assignments["value"][0]
        self.rejects(row, ("id", "other"), ("type", "Microsoft.Authorization/roleDefinitions"))
        props = row["properties"]
        self.rejects(props, ("roleDefinitionId", "foreign"), ("scope", "/"), ("condition", "unexpected"))
        for k in ("delegatedManagedIdentityResourceId", "conditionVersion"):
            with self.assertRaises(check.Hold):
                props[k] = "unknown"
                self.run_check()
            del props[k]
        self.rejects(definitions["value"][0]["properties"], ("type", "BuiltInRole"), ("assignableScopes", ["/"]))

    def test_g3_one_assignment_id_cannot_supply_two_principals_or_scopes(self):
        original = self.auth["assignments"][0]
        identifier = original["assignmentId"]
        for same_scope in (True, False):
            row = next(a for a in self.auth["assignments"]
                       if a["principalId"] != original["principalId"] and
                       (a["scope"] == original["scope"]) == same_scope)
            self.rejects(row, ("assignmentId", identifier))
            arm = as_arm(self.plan, self.auth)
            duplicate = next(a for a in arm["roleAssignments"]["value"] if a["name"] == row["assignmentId"])
            duplicate["name"] = identifier
            duplicate["id"] = duplicate["id"].rsplit("/", 1)[0] + "/" + identifier
            self.rejects(self.parts["authorization"], ("value", arm))
        del original["assignmentId"]
        with self.assertRaisesRegex(check.Hold, "assignment"):
            self.run_check()

    def test_g4_only_create_in_one_results_container_and_read_the_package(self):
        guest, grant = self.role("guest", "results")
        blob = "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/"
        self.assertEqual(grant["dataActions"], [blob + "add/action"])
        self.rejects(guest, ("scope", policy.paths(self.plan)["store"]), ("scope", policy.paths(self.plan)["package"]))
        for op in ("write", "read", "delete"):
            self.rejects(grant, ("dataActions", [blob + op]))
        _, reader = self.role("collector", "results")
        self.rejects(reader, ("dataActions", [blob + "write"]))
        _, package = self.role("guest", "package")
        self.rejects(package, ("dataActions", [blob + "write"]))
        store = self.parts["storage"]["value"]
        self.rejects(store, ("publicNetworkAccess", "Disabled"), ("allowSharedKeyAccess", True),
                     ("allowBlobPublicAccess", True), ("allowSharedKeyAccess", None), ("defaultAction", "Allow"),
                     ("bypass", "AzureServices"), ("ipRules", []), ("virtualNetworkRules", []),
                     ("ipRules", [dict(action="Allow", value="0.0.0.0/0")]))
        self.rejects(store["results"], ("blobs", ["already-present"]), ("pendingBlocks", [1]),
                     ("publicAccess", "Blob"))

    def test_g4_private_subnet_and_destination_are_both_required(self):
        network = self.parts["network"]["value"]
        self.rejects(network, ("defaultOutboundAccess", None), ("publicAddresses", ["unexpected"]),
                     ("peerings", ["default"]), ("natGateway", "egress"), ("endpointPolicies", []),
                     ("serviceEndpoints", ["Microsoft.Storage.Global"]), ("routeTable", "other"),
                     ("permittedStorage", network["permittedStorage"] + ["foreign"]), ("rules", network["rules"][1:]))
        self.rejects(network["rules"][1], ("destination", "Storage"), ("priority", 200), ("port", "*"))
        self.rejects(self.parts["inventory"]["value"], ("workload", ["disk"]), ("unexpected", ["foreign"]),
                     ("unreviewedDependencies", ["unknown"]), ("network", []), ("protected", []))

    def test_g5_missing_page_error_or_age_over_fifteen_minutes_is_never_complete(self):
        for row in self.parts.values():
            self.rejects(row, ("complete", 1), ("nextLink", "hidden"), ("errors", [403]),
                         ("pages", 0), ("pages", True))
        self.run_check(now=self.now+timedelta(minutes=15))
        for diff in (-1, 901):
            with self.assertRaisesRegex(check.Hold, "stale"):
                self.run_check(now=self.now+timedelta(seconds=diff))
        for section in policy.SECTIONS:
            other = deepcopy(self.data)
            del other["sections"][section]
            with self.assertRaisesRegex(check.Hold, "incomplete"):
                self.run_check(snapshot=other)


class LocalFilesTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.paths = (self.folder/"plan.json", self.folder/"snapshot.json")

    def files(self, pair):
        args = []
        for path, item in zip(self.paths, pair):
            raw = item if isinstance(item, bytes) else check.canonical(item)
            path.write_bytes(raw)
            args += [str(path), sha256(raw).hexdigest()]
        return args

    def cli(self, args, code=2):
        out = StringIO()
        with (redirect_stdout(out), patch("socket.socket", side_effect=AssertionError("network")),
                patch("subprocess.Popen", side_effect=AssertionError("process"))):
            self.assertEqual(check.main(args), code)
        message = out.getvalue()
        self.assertEqual(len(message.splitlines()), 1)
        self.assertIn("NO LAUNCH", message)
        self.assertNotIn(str(self.folder), message)
        return message

    def test_g5_distinguish_sample_future_readback_and_forged_labels(self):
        plan, snapshot = sample()
        args = self.files((plan, snapshot))
        self.assertIn("SYNTHETIC", self.cli(["--sample", *args], 0))
        self.assertIn("HOLD", self.cli(["--readback", *args]))
        plan["source"] = snapshot["source"] = "readback"
        snapshot["planDigest"] = sha256(check.canonical(plan)).hexdigest()
        self.assertIn("HOLD", self.cli(["--readback", *self.files((plan, snapshot))]))
        args = self.files(external_shape())
        self.assertIn("READBACK", self.cli(["--readback", *args], 0))
        self.assertIn("HOLD", self.cli(["--sample", *args]))
        plan, snapshot = external_shape()
        section = snapshot["sections"]["authorization"]
        section["value"] = as_arm(plan, section["value"])
        self.assertIn("READBACK", self.cli(["--readback", *self.files((plan, snapshot))], 0))

    def test_g5_sample_hash_is_the_original_file_including_whitespace(self):
        folder = self.folder/"sample"
        with redirect_stdout(StringIO()):
            write(folder)
        plan, snapshot = (folder/"plan.json", folder/"snapshot.json")
        original = sha256(plan.read_bytes()).hexdigest()
        pin = sha256(snapshot.read_bytes()).hexdigest()
        self.cli(["--sample", str(plan), original, str(snapshot), pin], 0)
        plan.write_bytes(plan.read_bytes()+b" ")
        new_pin = sha256(plan.read_bytes()).hexdigest()
        self.assertIn("plan-mismatch", self.cli(["--sample", str(plan), new_pin, str(snapshot), pin]))

    def test_g5_example_kit_cannot_be_relabelled_as_an_observation(self):
        plan, snapshot = external_shape()
        plan["kit"] = sample()[0]["kit"]
        snapshot["sections"]["storage"]["value"]["package"]["digests"] = plan["kit"]
        snapshot["planDigest"] = sha256(check.canonical(plan)).hexdigest()
        self.assertIn("example-placeholder", self.cli(["--readback", *self.files((plan, snapshot))]))

    def test_g5_hash_mismatch_overflow_duplicate_keys_and_sensitive_errors(self):
        plan, snapshot = sample()
        args = self.files((plan, snapshot))
        for index in (1, 3):
            altered = args.copy()
            altered[index] = "0"*64
            self.assertIn("digest", self.cli(["--sample", *altered]))
        secret = "must-not-appear"
        for raw in (b"null", b"["*10000, b"{}", b'{"key":1,"key":2}', b'{"x":NaN}', b"x"*1_048_577,
                    b'{"key":1.0}', b"\xef\xbb\xbf\xff", secret.encode()):
            self.assertNotIn(secret, self.cli(["--sample", *self.files((plan, raw))]))
        snapshot["sections"]["authorization"]["errors"] = [secret]
        self.assertNotIn(secret, self.cli(["--sample", *self.files((plan, snapshot))]))
        self.assertNotIn(secret, self.cli(["--unknown", secret]))

    def test_g5_refuse_existing_sample_folder_and_hardlinked_input(self):
        with self.assertRaises(FileExistsError):
            write(self.folder)
        args = self.files(sample())
        os.link(self.paths[0], self.folder/"other")
        self.assertIn("local-file", self.cli(["--sample", *args]))


if __name__ == "__main__":
    unittest.main()
