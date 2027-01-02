"""DG52 G1–G5. All examples and role assignments are fictional."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Lock
import unittest
from unittest.mock import patch
from uuid import uuid4

import azure_isolation as audit
from azure_isolation_policy import Hold, paths, timestamp
import azure_isolation_sample as prior
from azure_ledger import Ledger, Trial, LEASE_MS
from azure_ledger_drill import Fleet
import dg52_ledger_access as check
from dg52_ledger_access_sample import sample, write
import dg52_ledger_policy as gate


def readback_shape():
    # No credentials or captured identifiers are used, even for the readback branch.
    raw = json.dumps(sample()).replace('"synthetic"', '"readback"').replace("192.0.2.52", "1.1.1.1")
    for placeholder in ("exampledg52only", "exampledg52ledger", "example-dg52-ledger"):
        raw = raw.replace(placeholder, "dg52" + uuid4().hex[:15])
    for c in "abcd":
        raw = raw.replace(c * 64, sha256(("fictional" + c).encode()).hexdigest())
    for i in (*range(1, 20), 65, *range(70, 73), *range(100, 120), *range(400, 420), *range(501, 532)):
        fake, new = prior.fixture_id(i), str(uuid4())
        raw = raw.replace(fake, new).replace(fake.replace("-", ""), new.replace("-", ""))
    plan, snap = json.loads(raw)
    snap["ledger"]["table"]["entities"][0]["state"]["kitDigest"] = check.digest(plan["isolation"]["kit"])
    snap["ledger"]["planDigest"] = snap["isolation"]["planDigest"] = check.digest(plan)
    return plan, snap


class AccessTest(unittest.TestCase):
    def setUp(self):
        self.plan, self.snap = sample()
        self.now = timestamp(self.snap["isolation"]["finishedAt"])
        self.cfg = self.plan["ledger"]
        self.base = self.plan["isolation"]
        self.sections = self.snap["isolation"]["sections"]
        self.ledger = self.snap["ledger"]
        self.site = self.ledger["gateway"]
        self.auth = self.sections["authorization"]["value"]
        self.assignment = self.auth["roleAssignments"]["value"][-1]
        self.definition = self.auth["roleDefinitions"]["value"][-1]["properties"]
        self.entity = self.ledger["table"]["entities"][0]

    def inspect(self, seconds=0):
        check.inspect(self.plan, self.snap, "synthetic", self.now + timedelta(seconds=seconds))

    def rejects(self, target, **changes):
        for name, value in changes.items():
            with self.subTest(field=name, value=repr(value)[:50]):
                old = target[name]
                try:
                    target[name] = value
                    with self.assertRaises(Hold):
                        self.inspect()
                finally:
                    target[name] = old

    def test_g1_all_resources_protected_and_original_input_unchanged(self):
        before = check.digest(self.snap)
        self.inspect()
        self.assertEqual(check.digest(self.snap), before)
        inventory = self.sections["inventory"]["value"]
        inventory["protected"].reverse()
        self.inspect()
        for rid in list(inventory["protected"]):
            self.rejects(inventory, protected=[v for v in inventory["protected"] if v != rid])
        self.rejects(inventory, unexpected=["extra"], protected=inventory["protected"] * 2)
        providers = self.sections["subscription"]["value"]
        self.rejects(providers, registered=providers["registered"][:-1])

    def test_g1_wrong_trial_kit_or_region_stops(self):
        self.rejects(self.ledger, tenant=prior.fixture_id(701), subscription=prior.fixture_id(702),
                     attempt=prior.fixture_id(703), planDigest="0"*64, source="readback")
        self.rejects(self.site, location="japanwest", attempt=prior.fixture_id(704),
                     deploymentDigest="c"*64, id=paths(self.base)["work"])
        self.rejects(self.entity["state"], kitDigest="e"*64, window=self.base["window"])
        self.rejects(self.sections["compute"]["value"]["machine"], name="Standard_D2s_v5")

    def test_g1_pinned_plan_cannot_merge_identities_or_use_the_archive(self):
        for name, value in (("account", self.base["storageAccount"]), ("identity", self.base["principals"]["reaper"]),
                            ("enterprise", self.cfg["audience"]), ("host", self.cfg["host"] + ".invalid")):
            with self.subTest(name=name), self.assertRaises(Hold):
                check.config_check(self.base, dict(self.cfg, **{name: value}), "synthetic")
        self.cfg["clients"]["primary"] = self.cfg["clients"]["standby"]
        with self.assertRaisesRegex(Hold, "identity-overlap"):
            check.config_check(self.base, self.cfg, "synthetic")

    def test_g1_one_seeded_entity_only_and_no_continuation(self):
        table = self.ledger["table"]
        self.rejects(table, id=paths(self.base)["store"], nextRowKey="more", nextPartitionKey="more")
        for rows in ([], [self.entity, self.entity]):
            self.rejects(table, entities=rows)
        self.rejects(self.entity, PartitionKey=uuid4().hex, RowKey="second")
        self.rejects(self.entity["state"], epoch=True, serial=False, submitted=True, pending="queued",
                     observations=[1], history=[1], closed=True, receipt="a"*64, owner=self.base["principals"]["standby"])

    def test_g2_read_and_update_only_without_management_or_exclusions(self):
        block = self.definition["permissions"][0]
        block["dataActions"].reverse()
        self.inspect()
        for ops in ([], gate.DATA[:1], gate.DATA[1:], 2*gate.DATA, *[gate.DATA + [gate.ENTITY + action]
                    for action in ("*", "delete", "write", "add/action")]):
            self.rejects(block, dataActions=ops)
        self.rejects(block, actions=["*/read"], notActions=["*/delete"], notDataActions=["*/write"])
        self.rejects(self.definition, assignableScopes=[paths(self.base)["subscription"]], type="BuiltInRole")

    def test_g2_consistent_but_wider_scope_is_not_a_table_grant(self):
        target = self.assignment["properties"]
        rid = self.assignment["id"]
        original = target["scope"]
        for scope in (original.split("/tableServices/")[0], original + "2", paths(self.base)["control"],
                      paths(self.base)["subscription"]):
            with self.subTest(scope=scope), self.assertRaises(Hold):
                target["scope"] = scope
                self.assignment["id"] = rid.replace(original, scope)
                self.inspect()

    def test_g2_binding_to_an_existing_actor_and_indirect_routes_are_rejected(self):
        target = self.assignment["properties"]
        for actor in self.base["principals"].values():
            self.rejects(target, principalId=actor)
        self.rejects(target, principalType="Group", condition="conditional", roleDefinitionId="foreign")
        target["delegatedManagedIdentityResourceId"] = paths(self.base)["guest"]
        with self.assertRaises(Hold):
            self.inspect()

    def test_g2_omitted_role_condition_is_not_reviewed_null(self):
        self.inspect()
        del self.assignment["properties"]["condition"]
        with self.assertRaisesRegex(Hold, "condition-unchecked"):
            self.inspect()

    def test_g2_extra_grants_duplicate_ids_and_partial_role_pages_stop(self):
        for name in ("roleDefinitions", "roleAssignments"):
            page = self.auth[name]
            page.setdefault("nextLink", None)
            self.rejects(page, value=page["value"] + page["value"][-1:], nextLink="more")
        assignments = self.auth["roleAssignments"]["value"]
        extra = deepcopy(self.assignment)
        extra["name"] = prior.fixture_id(667)
        extra["id"] = extra["id"].rsplit("/", 1)[0] + "/" + extra["name"]
        self.rejects(self.auth["roleAssignments"], value=assignments + [extra])
        self.rejects(self.auth["roleAssignments"], value=assignments[1:])
        self.rejects(self.auth["roleDefinitions"]["value"][0]["properties"]["permissions"][0],
                     actions=["Microsoft.Authorization/roleAssignments/write"])

    def test_g2_app_roles_must_be_complete_direct_and_application_only(self):
        data = self.ledger["directory"]
        self.rejects(data, appRoleAssignmentRequired=False, signInAudience="AzureADMultipleOrgs", id=self.cfg["audience"])
        for key in ("clients", "appRoles", "appRoleAssignedTo"):
            page = data[key]
            page["value"].reverse()
            self.inspect()
            self.rejects(page, nextLink="more", value=page["value"][:-1])
            self.rejects(page, value=page["value"] + page["value"][:1])
        self.rejects(data["appRoles"]["value"][0], allowedMemberTypes=["User"], isEnabled=False)
        self.rejects(data["clients"]["value"][0], accountEnabled=False, appId=self.cfg["clients"]["primary"])
        edges = data["appRoleAssignedTo"]["value"]
        self.rejects(edges[0], principalType="Group", principalId=self.base["principals"]["guest"])
        edges[0]["appRoleId"], edges[1]["appRoleId"] = edges[1]["appRoleId"], edges[0]["appRoleId"]
        with self.assertRaisesRegex(Hold, "app-assignment"):
            self.inspect()

    def test_g2_no_user_or_credential_fallback_and_no_recombined_caller(self):
        self.rejects(self.site["tokenChecks"], appOnly=False, signature=False, lifetime=False,
                     delegated=True, requirePrincipalClientRoleTuple=False, clientSecrets=True)
        callers = self.site["callers"]
        self.rejects(callers["primary"], client=callers["standby"]["client"], job=callers["standby"]["job"],
                     principal=callers["launcher"]["principal"], role=callers["reaper"]["role"])
        self.rejects(self.site["identity"], type="UserAssigned", principalId=self.base["principals"]["guest"])
        self.rejects(self.site["storage"], fallback=True, credential="key")

    def test_g2_allowlist_order_is_irrelevant_but_duplicates_and_swaps_are_rejected(self):
        auth = self.site["auth"]["identityProviders"]["azureActiveDirectory"]["validation"]["defaultAuthorizationPolicy"]
        for page, key in ((auth, "allowedApplications"), (auth["allowedPrincipals"], "identities")):
            values = page[key]
            values.reverse()
            self.inspect()
            self.rejects(page, **{key: values + values[:1]})
            self.rejects(page, **{key: [values[1], *values[1:]]})

    def test_g3_only_authenticated_https_and_no_scm_bypass(self):
        self.rejects(self.site, httpsOnly=False, minTlsVersion="1.0", redirects=["http"], slots=["test"],
                     ftp="Enabled", alternateIngress=["alternate"])
        self.rejects(self.site["scm"], defaultAction="Allow", basicAuth=True, useMain=True, rules=[{}])
        auth = self.site["auth"]
        self.rejects(auth["globalValidation"], requireAuthentication=False, excludedPaths=["/"],
                     unauthenticatedClientAction="AllowAnonymous")
        aad = auth["identityProviders"]["azureActiveDirectory"]
        self.rejects(aad["registration"], openIdIssuer="common", clientId=self.cfg["enterprise"])
        self.rejects(aad["validation"], allowedAudiences=["other"])
        self.rejects(aad["validation"]["defaultAuthorizationPolicy"]["allowedPrincipals"], groups=["test"])

    def test_g3_table_is_private_approved_and_not_the_recording_store(self):
        store = self.ledger["storage"]
        self.rejects(store, id=paths(self.base)["store"], localUsers=[1], otherAccessPaths=["other"])
        props = store["properties"]
        self.rejects(props, allowSharedKeyAccess=True, allowBlobPublicAccess=True, publicNetworkAccess="Enabled",
                     supportsHttpsTrafficOnly=False, privateEndpointConnections=[])
        self.rejects(props["networkAcls"], bypass="AzureServices", defaultAction="Allow", ipRules=["0.0.0.0/0"])
        network = self.ledger["network"]
        self.rejects(network["endpoint"], groupIds=["blob"], privateLinkServiceId=paths(self.base)["store"],
                     status="Pending", state="Failed", networkInterfaces=[])
        self.rejects(network["interface"], publicIPAddress="public", subnet=paths(self.base)["subnet"])
        self.rejects(network["integration"], delegation=None, routeTable="override", apps=[])
        self.rejects(network, peerings=["guest"], customDns=["other"])

    def test_g3_dns_resolution_must_match_the_interface_from_the_gateway(self):
        dns = self.ledger["network"]["dns"]
        self.rejects(dns, queryFrom="pc", a=[], resolved=[gate.PRIVATE_IP, "192.0.2.2"],
                     port=80, protocol="http", tlsValidated=False, otherLinks=["guest"])
        self.rejects(self.ledger["network"]["interface"], privateIPAddress="10.52.0.69")
        self.rejects(self.site["storage"], uri="https://other.table.core.windows.net")

    def test_g3_job_identity_and_route_must_match_the_active_job(self):
        for key, actor in self.ledger["jobs"].items():
            with self.subTest(actor=key):
                self.rejects(actor, jobId=prior.fixture_id(989), endpoint="https://other.invalid", webhooks=[1],
                             automationPrivateEndpoints=["private"], alternateJobs=[1], credential="password")
        self.rejects(self.sections["monitors"]["value"]["automation"]["arm"]["primary"], activeJobs=[])

    def test_g3_only_the_api_reads_the_table_and_only_primary_collects_preflight(self):
        self.rejects(self.ledger["table"]["summary"], reader=self.base["principals"]["primary"],
                     audience=self.base["principals"]["collector"], job=self.ledger["jobs"]["reaper"]["jobId"],
                     projection="full", operation="admit")
        self.rejects(self.site["policy"], beforeAdmissionRead="everyone", arbitraryQueries=True)

    def test_g4_expired_lease_even_if_the_snapshot_is_younger_than_fifteen_minutes(self):
        self.inspect(59)
        for elapsed in (-1, 60, 61):
            with self.subTest(seconds=elapsed), self.assertRaises(Hold):
                self.inspect(elapsed)

    def test_g4_etag_and_transition_policy_are_not_optional(self):
        for etag in ('W/"datetime\'2027-01-02T00%3A00%3A00Z\'"', '"1"'):
            self.entity["etag"] = etag
            self.inspect()
        for etag in ("", "*", '"*"', 'W/""', "abc"):
            self.rejects(self.entity, etag=etag)
        policy = self.site["policy"]
        self.rejects(policy, update="wildcard", conflict="retry", unknown="resend", autoRetry=True,
                     upsert=True, leaseSeconds=61, emptyGapSeconds=29, deadlineSeconds=1801)
        self.rejects(policy["operations"]["primary"], propose="active-2")

    def test_g5_coverage_timing_and_explicit_conflicts(self):
        self.rejects(self.ledger, blockers=["setup role retained"], observedAt="2001-01-01T00:00:00Z")
        for name in gate.REVIEW:
            self.rejects(self.ledger["coverage"], **{name: False})
        self.rejects(self.ledger["coverage"], tableContents=1)
        self.rejects(self.entity, observedAt="2001-01-01T00:00:00Z")

    def test_g5_deleting_any_required_ledger_field_stops_the_check(self):
        def omit(container, path):
            if not isinstance(container, (list, dict)):
                return
            keys = list(container) if isinstance(container, dict) else range(len(container))
            for key in keys:
                child = container.pop(key)
                location = f"{path}.{key}"
                try:
                    with self.subTest(missing=location), self.assertRaises(Hold):
                        self.inspect()
                finally:
                    if isinstance(container, dict):
                        container[key] = child
                    else:
                        container.insert(key, child)
                omit(child, location)

        omit(self.ledger, "ledger")
        for collection in ("roleAssignments", "roleDefinitions"):
            omit(self.auth[collection]["value"][-1], collection)
        self.inspect()

    def test_g5_old_evidence_still_passes_its_own_check_only(self):
        base, data = prior.sample(with_arm=True)
        self.assertEqual(68, audit.inspect(base, data, "synthetic", timestamp(data["finishedAt"]), require_arm=True))
        with self.assertRaises(Hold):
            check.inspect(base, data, "synthetic", self.now)
        with self.assertRaises(Hold):
            check.inspect(self.plan, self.snap, "readback", self.now)

    def test_g5_illustrative_readback_with_non_fixture_ids(self):
        plan, snap = readback_shape()
        now = timestamp(snap["isolation"]["finishedAt"])
        check.inspect(plan, snap, "readback", now)
        with self.assertRaises(Hold):
            check.inspect(plan, snap, "synthetic", now)


class DecisionTest(unittest.TestCase):
    def setUp(self):
        base, data = prior.sample(with_arm=True)
        self.now = timestamp(data["finishedAt"])
        self.trial = Trial.from_snapshot(base, data, self.now)
        with patch("dg52_ledger_access_sample.isolation_sample", return_value=deepcopy((base, data))):
            plan, snap = sample()
        check.inspect(plan, snap, "synthetic", self.now)
        self.api = snap["ledger"]["gateway"]
        self.tag = snap["ledger"]["table"]["entities"][0]["etag"]
        self.ledger = Ledger.create(self.enterContext(TemporaryDirectory()), self.trial)
        self.fleet = Fleet(self.ledger)

    def allowed(self, who, action, **changes):
        state = self.ledger.state()
        args = dict(epoch=state.epoch, etag=self.tag, if_match=self.tag,
                    instance=state.reaper.instance, caller=self.api["callers"].get(who))
        args.update(changes)
        return gate.permits(self.api, who, operation=action, trial=self.trial, state=state, **args)

    def test_g4_only_the_launcher_can_admit_and_never_repeat(self):
        for who in (*gate.ROLES, "guest", "collector", "networkSetup", "extension"):
            for operation in ("admit", "heartbeat", "propose", "receipt", "takeover", "reserve", "delete"):
                self.assertEqual(self.allowed(who, operation), (who, operation) == ("launcher", "admit"))
        self.ledger.submit(self.trial.scope)
        self.assertFalse(self.allowed("launcher", "admit"))

    def test_g4_preflight_is_read_only_and_cannot_extend_the_lease(self):
        before = self.ledger.state()
        for actor in (*gate.ROLES, "collector", "guest"):
            self.assertEqual(self.allowed(actor, "state", if_match=None), actor == "primary")
        self.assertEqual(before, self.ledger.state())
        self.ledger.advance(LEASE_MS)
        self.assertFalse(self.allowed("primary", "state"))
        self.assertFalse(self.allowed("launcher", "admit"))
        self.assertFalse(self.allowed("standby", "takeover"))

    def test_g4_exact_version_and_caller_are_required_for_each_write(self):
        self.ledger.submit(self.trial.scope)
        self.assertTrue(self.allowed("primary", "heartbeat"))
        for wrong in ("*", None, "", '"stale"'):
            self.assertFalse(self.allowed("primary", "heartbeat", if_match=wrong))
        for wrong in ("*", None, ""):
            self.assertFalse(self.allowed("primary", "heartbeat", if_match=wrong, etag=wrong))
        self.assertFalse(self.allowed("primary", "heartbeat", epoch=True))
        for field, value in self.api["callers"]["standby"].items():
            wrong = dict(self.api["callers"]["primary"], **{field: value})
            self.assertFalse(self.allowed("primary", "heartbeat", caller=wrong))
        self.api["attempt"] = str(uuid4())
        self.assertFalse(self.allowed("primary", "heartbeat"))

    def test_g4_two_distinct_valid_changes_at_one_entity_version_cannot_both_commit(self):
        self.ledger.submit(self.trial.scope)
        self.ledger.advance(1)
        ready, atomic = Barrier(2), Lock()
        commits = []

        def apply(action):
            read_tag = self.tag
            self.assertTrue(self.allowed("primary", action, if_match=read_tag))
            ready.wait(timeout=5)
            # Both operations remain legal in this epoch. Only the entity version separates them.
            with atomic:
                if not self.allowed("primary", action, if_match=read_tag):
                    return "conflict"
                getattr(self.ledger, action)(self.trial.primary, 1)
                self.tag = '"after-first-write"'
                commits.append(action)
                return "updated"

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(apply, ["heartbeat", "propose"]))
        self.assertCountEqual(results, ["updated", "conflict"])
        self.assertEqual(len(commits), 1)
        self.assertEqual(self.ledger.state().proposal is not None, commits == ["propose"])
        self.assertEqual(self.fleet.calls, [])

    def test_g4_first_generation_access_matrix_and_receipt_write_once(self):
        self.ledger.submit(self.trial.scope)
        expected = dict(launcher=set(), primary={"state", "heartbeat", "propose", "receipt"},
                        standby={"state"}, reaper={"state"})
        for who in (*expected, "guest", "collector", "networkSetup", "extension"):
            for op in ("admit", "state", "heartbeat", "receipt", "propose", "takeover",
                       "reserve", "reconcile", "observe", "delete", "unknown"):
                with self.subTest(who=who, op=op):
                    self.assertEqual(self.allowed(who, op), op in expected.get(who, ()))
        t = self.trial
        self.ledger.record(t.primary, 1, t.attempt, t.kit_digest, "b"*64)
        self.assertFalse(self.allowed("primary", "receipt"))

    def test_g4_handoff_invalidates_the_old_proposal_and_prior_reaper(self):
        t = self.trial
        self.ledger.submit(t.scope)
        old = self.ledger.propose(t.primary, 1)
        self.ledger.advance(LEASE_MS-1)
        self.assertTrue(self.allowed("reaper", "reserve", order=old))
        self.assertFalse(self.allowed("standby", "takeover"))
        for i in (0, 1):
            self.ledger.advance(1)
            self.assertTrue(self.allowed("standby", "takeover"))
            self.assertFalse(self.allowed("primary", "heartbeat"))
            self.assertFalse(self.allowed("reaper", "reserve", order=old))
        self.ledger.takeover(t.standby, 1)
        self.assertTrue(self.allowed("standby", "heartbeat"))
        self.assertFalse(self.allowed("standby", "takeover"))
        self.assertFalse(self.allowed("primary", "propose"))
        self.assertFalse(self.allowed("standby", "propose", epoch=1))
        self.ledger.restart_reaper(t.reaper)
        new = self.ledger.propose(t.standby, 2)
        self.assertFalse(self.allowed("reaper", "reserve", order=old))
        self.assertFalse(self.allowed("reaper", "reserve", order=new, instance=t.reaper.instance))
        self.assertTrue(self.allowed("reaper", "reserve", order=new))

    def test_g4_lost_reply_cannot_create_a_second_send_even_after_handoff(self):
        t = self.trial
        self.ledger.submit(t.scope)
        order = self.ledger.propose(t.primary, 1)
        self.assertTrue(self.allowed("reaper", "reserve", order=order))
        with patch.object(self.fleet, "lookup", side_effect=TimeoutError), self.assertRaises(Hold):
            self.ledger.execute(t.reaper, order, self.fleet)
        self.ledger.advance(LEASE_MS)
        self.ledger.takeover(t.standby, 1)
        self.assertFalse(self.allowed("standby", "propose"))
        self.assertFalse(self.allowed("reaper", "reserve", order=order))
        self.assertFalse(self.allowed("reaper", "reconcile", order=t.order(t.standby, 2, 0, 2)))
        self.assertTrue(self.allowed("reaper", "reconcile", order=order))
        self.ledger.reconcile(t.reaper, self.fleet)
        self.assertEqual([order], self.fleet.calls)
        self.assertFalse(self.allowed("reaper", "reconcile", order=order))
        self.assertFalse(self.allowed("reaper", "observe"))
        self.assertTrue(self.allowed("standby", "propose"))

    def test_g4_close_only_after_two_empty_observations_with_nine_targets(self):
        t = self.trial
        self.ledger.submit(t.scope)
        for target in t.targets:
            self.assertTrue(self.allowed("primary", "propose"))
            order = self.ledger.propose(t.primary, 1)
            self.assertEqual(target, order.target)
            self.assertTrue(self.allowed("reaper", "reserve", order=order))
            self.ledger.execute(t.reaper, order, self.fleet)
        self.assertFalse(self.allowed("primary", "propose"))
        self.assertTrue(self.allowed("reaper", "observe"))
        self.ledger.observe(t.reaper, self.fleet)
        self.ledger.advance(29_999)
        self.ledger.observe(t.reaper, self.fleet)
        self.assertIsNone(self.ledger.state().closed)
        self.ledger.advance(1)
        self.assertEqual("closed", self.ledger.observe(t.reaper, self.fleet))
        self.assertFalse(self.allowed("reaper", "observe"))
        self.assertFalse(self.allowed("primary", "heartbeat"))
        self.assertEqual(tuple(self.fleet.assets), t.retained)


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())) / "private-marker"
        with redirect_stdout(StringIO()):
            write(self.folder)
        self.plan, self.snap = (self.folder / name for name in ("plan.json", "snapshot.json"))

    def invoke(self, *, override=None, mode="--sample", success=False):
        args = [mode, str(self.plan), sha256(self.plan.read_bytes()).hexdigest(),
                str(self.snap), sha256(self.snap.read_bytes()).hexdigest()]
        for i, value in (override or {}).items():
            args[i] = value
        with redirect_stdout(StringIO()) as output:
            result = check.main(args)
        self.assertEqual(0 if success else 2, result, output.getvalue())
        self.assertRegex(output.getvalue(), r"^(?:MATCH DG52 LEDGER (?:SYNTHETIC|READBACK) \| 68 base \+ 2 table operations"
                         r"|HOLD DG52 LEDGER [a-z0-9-]+) \| NO LAUNCH(?: \| LIVE UNVERIFIED)?\n$")
        self.assertNotIn("private-marker", output.getvalue())
        return output.getvalue()

    def test_g5_cli_is_local_only_does_not_change_files_or_accept_changed_hashes(self):
        with patch("socket.socket", side_effect=AssertionError):
            originals = [p.read_bytes() for p in (self.plan, self.snap)]
            self.assertIn("SYNTHETIC", self.invoke(success=True))
            self.invoke(mode="--readback")
            self.invoke(mode="--launch")
            for i in (2, 4):
                self.invoke(override={i: "e"*64})
            self.invoke(override={1: str(self.folder / "missing")})
            self.invoke(override={3: str(self.folder / "missing")})
            self.assertEqual(originals, [p.read_bytes() for p in (self.plan, self.snap)])
            with self.assertRaises(FileExistsError):
                write(self.folder)

    def test_g5_cli_can_read_pinned_non_fixture_shape_but_never_grants_launch(self):
        plan, snap = readback_shape()
        self.plan.write_text(json.dumps(plan), encoding="ascii")
        pin = sha256(self.plan.read_bytes()).hexdigest()
        snap["ledger"]["planDigest"] = snap["isolation"]["planDigest"] = pin
        self.snap.write_text(json.dumps(snap), encoding="ascii")
        self.assertIn("READBACK", self.invoke(mode="--readback", success=True))
        self.plan.write_bytes(self.plan.read_bytes()+b" ")
        self.invoke(mode="--readback")

    def test_g5_malformed_input_and_extra_fields_never_echo_user_values(self):
        snap = self.snap.read_bytes()
        for content in (b"", b"\xff", b'{"private-marker":false,"private-marker":false}', b'{"x":NaN}',
                        b'{"x":9.3}', b"["*1200 + b"]"*1200, b" "*1_048_577):
            self.snap.write_bytes(content)
            self.invoke()
        data = json.loads(snap)
        data["ledger"]["gateway"]["private-marker"] = "private-marker"
        self.snap.write_text(json.dumps(data), encoding="ascii")
        self.invoke()


if __name__ == "__main__":
    unittest.main()
