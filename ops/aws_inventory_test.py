"""Synthetic SDK responses only. No ambient profiles, network or paid resources."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest
from threading import Event
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

import boto3
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from aws_inventory import write_scan, run_inventory


class InventoryFixture(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        region = "ap-northeast-1"
        scope = dict(provider="Aws", accountRef="demiglace-trial", region=region, zone="mock")
        key = dict(project=str(uuid4()), run=str(uuid4()), id=str(uuid4()), scope=scope)
        self.attempt = key["id"].replace("-", "")
        start = datetime.now(timezone.utc) - timedelta(minutes=3)
        deadline = start + timedelta(minutes=30)
        plan = dict(key=key, sku="t3.medium", purchase="OnDemand", imageId="ami-test", recipeDigest="recipe",
                    artifactDigest="app", symbolDigest="symbols", policyDigest="policy", quoteId="quote",
                    quoteExpires=(start+timedelta(minutes=10)).isoformat(), deadline=deadline.isoformat())
        self.vm, self.disk, self.nic = "i-01234567", "vol-12345678", "eni-23456789"
        self.lease = dict(plan=plan, account="123456789012", submitted=start.isoformat(),
                          instanceId=self.vm, rootDiskId=self.disk, primaryNicId=self.nic)
        self.save("lease", self.lease)
        self.tags = [dict(Key=k, Value=v.replace("-", "")) for k,v in
                     [("Project", key["project"]), ("Run", key["run"]), ("Attempt", key["id"]),
                      ("Expires", str(int(deadline.timestamp()))), ("Private", "not-for-export")]]
        self.save("routes", {name:dict(url="https://127.0.0.1:1/"+name, token=name*8, certificateSha256="1"*64)
                             for name in ("admin", "webhook")})
        session = boto3.Session(aws_access_key_id="fake", aws_secret_access_key="fake",
                                aws_session_token="fake", region_name=region)
        clients = {s:session.client(s) for s in ("sts", "ec2")}
        self.sts, self.ec2 = (Stubber(c) for c in clients.values())
        for stub in (self.sts, self.ec2):
            stub.activate()
            self.addCleanup(stub.deactivate)
        factory = patch("aws_inventory.boto3.Session")
        factory.start().return_value.client.side_effect = lambda service, **kw: clients[service]
        self.addCleanup(factory.stop)

    def save(self, name, data):
        (self.folder / (name+".json")).write_text(json.dumps(data), encoding="utf-8")

    def watch(self, *, stop=False, pending_notice=False):
        self.save("control", dict(attempt=self.lease["plan"]["key"]["id"],
                                  heartbeat=datetime.now(timezone.utc).isoformat(), stop=stop, cleanupFailed=False))
        dll = Path(__file__).resolve().parents[1]/"experiments/aws-poc/bin/Release/net10.0/AwsPoc.dll"
        result = subprocess.run(["dotnet", dll, "watch-once", self.folder], timeout=15)
        action = json.loads((self.folder/"journal.json").read_text())["decision"]["action"]
        self.assertEqual(result.returncode, 3 if pending_notice else 0, action)
        return action

    def identity(self, role="DemiglaceTrialRecovery"):
        self.sts.add_response("get_caller_identity", dict(Account="123456789012",
                              Arn=f"arn:aws:sts::123456789012:assumed-role/{role}/test"))

    def scan(self, settled=True):
        result = write_scan(self.folder, ("fake",)*3, creation_settled=settled)
        self.ec2.assert_no_pending_responses()
        return result

    def queue(self, state="running", extras=None, vm_fields=None, *, second_vm=None):
        self.identity()
        tag = ("tag:Attempt", self.attempt)
        for api, field, filters in [
            ("instances", "Reservations", [tag, ("client-token", self.attempt), ("instance-id", self.vm)]),
            ("volumes", "Volumes", [tag, ("volume-id", self.disk), ("attachment.instance-id", self.vm)]),
            ("network_interfaces", "NetworkInterfaces", [tag, ("network-interface-id", self.nic), ("attachment.instance-id", self.vm)]),
            ("addresses", "Addresses", [tag, ("network-interface-id", self.nic)]),
            ("snapshots", "Snapshots", [tag, ("volume-id", self.disk)])]:
            for name, value in filters:
                if self.lease.get("rejected") and name not in ("tag:Attempt", "client-token"):
                    continue
                args = dict(Filters=[dict(Name=name, Values=[value])])
                if api == "snapshots":
                    args["OwnerIds"] = ["self"]
                data = (extras or {}).get((api, name), [])
                if api == "instances" and state:
                    data = [dict(Instances=[dict(InstanceId=self.vm, State=dict(Name=state), Tags=self.tags, **(vm_fields or {}))])]
                if api == "instances" and name == "client-token" and second_vm is not None:
                    self.ec2.add_response("describe_instances", dict(Reservations=data, NextToken="second"), args.copy())
                    args["NextToken"] = "second"
                    data = [dict(Instances=[second_vm])]
                if name == "volume-id" and api == "volumes":
                    self.ec2.add_response("describe_volumes", dict(Volumes=[], NextToken="second"), args.copy())
                    args["NextToken"] = "second"
                self.ec2.add_response("describe_"+api, {field:data}, args)


class InventoryTest(InventoryFixture):
    def test_second_page_keeps_the_original_vm(self):
        same = dict(InstanceId=self.vm, State=dict(Name="running"), Tags=self.tags)
        self.queue(second_vm=same)
        scan = self.scan()
        self.assertTrue(scan["complete"])
        self.assertFalse(scan["instanceGone"])
        self.assertEqual([r["id"] for r in scan["resources"]], [self.vm])
        self.assertFalse((self.folder/"inventory-conflict.json").exists())

    def test_later_query_failure_does_not_hide_an_unexpected_vm(self):
        self.identity()
        by_tag = dict(Filters=[dict(Name="tag:Attempt", Values=[self.attempt])])
        by_token = dict(Filters=[dict(Name="client-token", Values=[self.attempt])])
        by_id = dict(Filters=[dict(Name="instance-id", Values=[self.vm])])
        extra = dict(InstanceId="i-abcdef01", State=dict(Name="running"), Tags=self.tags)
        self.ec2.add_response("describe_instances", dict(Reservations=[]), by_tag)
        self.ec2.add_response("describe_instances", dict(Reservations=[], NextToken="second"), by_token)
        self.ec2.add_response("describe_instances", dict(Reservations=[dict(Instances=[extra])]),
                              dict(by_token, NextToken="second"))
        self.ec2.add_response("describe_instances", dict(Reservations=[]), by_id)
        self.ec2.add_client_error("describe_volumes", "RequestLimitExceeded", expected_params=by_tag)
        with self.assertRaisesRegex(ValueError, "unexpected instance"):
            self.scan()
        self.ec2.assert_no_pending_responses()
        self.assertTrue((self.folder/"inventory-conflict.json").is_file())

    def test_live_vm_on_second_page_invalidates_empty_sequence_after_restart(self):
        self.queue("terminated")
        self.scan()
        self.assertEqual(self.watch(), "Inspect")
        journal = self.folder/"journal.json"
        prior = json.loads(journal.read_bytes())
        prior["decision"]["state"]["firstEmpty"] = (datetime.now(timezone.utc)-timedelta(seconds=40)).isoformat()
        key = self.lease["plan"]["key"]
        # Simulate both destinations already acknowledging these deliveries, without contacting them.
        prior["deliveries"] = [dict(admin=True, webhook=True, body=dict(attempt=key["id"], run=key["run"],
            region=key["scope"]["region"], reason=reason, at=prior["at"], elapsedSeconds=180,
            remaining=["Unknown"], observed=None)) for reason in ("contradictory-inventory", "closed")]
        self.save("journal", prior)

        for state in ("pending", "running"):
            with self.subTest(state=state):
                extra = dict(InstanceId="i-abcdef01", State=dict(Name=state), Tags=self.tags)
                self.queue("terminated", second_vm=extra)
                with self.assertRaisesRegex(ValueError, "unexpected instance"):
                    self.scan()
                self.ec2.assert_no_pending_responses()
                conflict_path = self.folder/"inventory-conflict.json"
                conflict = conflict_path.read_bytes()
                self.queue("terminated")
                fresh = self.scan()
                self.assertTrue(fresh["instanceGone"])
                self.assertEqual(fresh["resources"], [])
                self.assertEqual(conflict_path.read_bytes(), conflict)
                self.assertEqual(self.watch(), "Inspect")
                current = json.loads(journal.read_bytes())
                self.assertEqual(datetime.fromisoformat(current["decision"]["state"]["firstEmpty"]),
                                 datetime.fromisoformat(fresh["at"]))
                self.assertEqual(current["deliveries"], prior["deliveries"])
                self.save("journal", prior)

    def test_conflict_between_polls_survives_new_scan_and_watcher_restart(self):
        self.queue("terminated")
        self.scan()
        self.assertEqual(self.watch(), "Inspect")
        journal = self.folder/"journal.json"
        prior = json.loads(journal.read_text())
        prior["decision"]["state"]["firstEmpty"] = (datetime.now(timezone.utc)-timedelta(seconds=40)).isoformat()
        self.save("journal", prior)
        extra = dict(InstanceId="i-abcdef01", State=dict(Name="terminated"), Tags=self.tags)
        self.queue(None, {("instances","client-token"):[dict(Instances=[extra])]})
        with self.assertRaises(ValueError):
            self.scan()
        self.queue("terminated")
        conflict = json.loads((self.folder/"inventory-conflict.json").read_text())
        fresh = self.scan()
        for _ in range(2):
            self.assertEqual(self.watch(pending_notice=True), "Inspect")
            current = json.loads(journal.read_text())
            self.assertEqual(datetime.fromisoformat(current["decision"]["state"]["firstEmpty"]),
                             datetime.fromisoformat(fresh["at"]))
            self.assertEqual([d["body"]["reason"] for d in current["deliveries"]], ["contradictory-inventory"])
            notice = current["deliveries"][0]["body"]
            self.assertEqual(datetime.fromisoformat(notice["observed"]), datetime.fromisoformat(conflict["at"]))
            self.assertEqual(notice["remaining"], ["Unknown"])
        time.sleep(31)
        self.queue("terminated")
        self.scan()
        self.assertEqual(self.watch(pending_notice=True), "Closed")
        notices = json.loads(journal.read_text())["deliveries"]
        self.assertEqual([n["body"]["reason"] for n in notices], ["contradictory-inventory", "closed"])

    def test_later_vm_observation_takes_precedence_over_older_conflict(self):
        self.queue()
        scan = self.scan()
        prior = datetime.fromisoformat(scan["at"]) - timedelta(seconds=1)
        self.save("inventory-conflict", dict(key=scan["key"], account=scan["account"], at=prior.isoformat()))
        self.assertEqual(self.watch(pending_notice=True), "Monitor")
        journal = json.loads((self.folder/"journal.json").read_text())
        delivery, = journal["deliveries"]
        notice = delivery["body"]
        self.assertEqual(notice["reason"], "contradictory-inventory")
        self.assertEqual(notice["remaining"], ["Vm"])
        self.assertEqual(datetime.fromisoformat(notice["observed"]), datetime.fromisoformat(scan["at"]))
        self.assertIsNone(journal["decision"]["state"].get("firstEmpty"))

    def test_invalid_conflict_record_cannot_release_a_lease(self):
        self.queue("terminated")
        fresh = self.scan()
        conflict = {k:fresh[k] for k in ("at","key","account")}
        for change in (dict(account="000000000000"), dict(key=dict(fresh["key"], id=str(uuid4()))),
                       dict(at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat())):
            self.save("inventory-conflict", dict(conflict, **change))
            self.assertEqual(self.watch(pending_notice=True), "Escalate")
        self.save("inventory-conflict", {})
        self.assertEqual(self.watch(pending_notice=True), "Escalate")

    def test_scan_older_than_conflict_is_not_a_new_confirmation(self):
        self.queue("terminated")
        fresh = self.scan()
        self.save("inventory-conflict", {k:fresh[k] for k in ("at","key","account")})
        self.assertEqual(self.watch(pending_notice=True), "Inspect")
        journal = json.loads((self.folder/"journal.json").read_text())
        self.assertIsNone(journal["decision"]["state"].get("firstEmpty"))

    def test_rejection_cannot_hide_terminated_instance(self):
        self.lease.update(rejected=True, instanceId=None, rootDiskId=None, primaryNicId=None)
        self.save("lease", self.lease)
        self.queue(None)
        self.assertTrue(self.scan()["complete"])
        self.assertEqual(self.watch(), "Inspect")
        self.queue("terminated")
        self.assert_incomplete_after_conflict()

    def test_second_terminated_instance_breaks_empty_sequence(self):
        self.queue("terminated")
        self.scan()
        self.assertEqual(self.watch(), "Inspect")
        extra = dict(InstanceId="i-abcdef01", State=dict(Name="terminated"), Tags=self.tags)
        self.queue(None, {("instances","instance-id"):[dict(Instances=[
            dict(InstanceId=self.vm,State=dict(Name="terminated"),Tags=self.tags)])],
            ("instances","client-token"):[dict(Instances=[extra])]})
        self.assert_incomplete_after_conflict()

    def assert_incomplete_after_conflict(self):
        with self.assertRaises(ValueError):
            self.scan()
        snap = json.loads((self.folder/"scan.json").read_text())
        self.assertFalse(snap["complete"] or snap["creationSettled"] or snap["instanceGone"])
        self.assertEqual(self.watch(pending_notice=True), "Inspect")
        journal = json.loads((self.folder/"journal.json").read_text())
        self.assertIsNone(journal["decision"]["state"].get("firstEmpty"))

    def test_monitor_and_unsettled(self):
        self.queue()
        scan = self.scan()
        self.assertEqual(len(scan["resources"]), 1)
        self.assertNotIn("not-for-export", json.dumps(scan))
        self.assertEqual(self.watch(), "Monitor")
        self.queue()
        self.scan(False)
        self.assertEqual(self.watch(), "Inspect")

    def test_empty_without_termination(self):
        self.queue(None)
        self.assertFalse(self.scan()["instanceGone"])
        self.assertEqual(self.watch(), "Inspect")

    def test_two_confirmations(self):
        self.queue("terminated")
        self.assertTrue(self.scan()["instanceGone"])
        self.assertEqual(self.watch(), "Inspect")
        time.sleep(31)
        self.queue("terminated")
        self.scan()
        self.assertEqual(self.watch(), "Closed")

    def test_linked_resources_without_tags(self):
        self.queue("terminated", {("volumes", "volume-id"):[dict(VolumeId=self.disk, State="available", Attachments=[])],
                                  ("addresses", "network-interface-id"):[dict(AllocationId="eipalloc-12345678")]})
        self.assertEqual([r["kind"] for r in self.scan()["resources"]], ["Disk", "Address"])

    def test_tagless_nic_and_snapshot(self):
        self.queue(None, {("network_interfaces", "network-interface-id"): [dict(NetworkInterfaceId=self.nic)],
                          ("snapshots", "volume-id"): [dict(SnapshotId="snap-12345678")]})
        self.assertEqual([r["kind"] for r in self.scan()["resources"]], ["NetworkInterface", "Snapshot"])

    def test_unbound_lease_cannot_indicate_absence(self):
        self.lease["instanceId"] = None
        self.save("lease", self.lease)
        with self.assertRaises(ValueError):
            self.scan()
        self.assertEqual(self.watch(), "Inspect")

    def test_refresh_failure_and_restart(self):
        from unittest.mock import Mock
        stop = Event()
        refresh = Mock(side_effect=RuntimeError("private-token"))
        def fail():
            stop.set()
            return refresh()
        self.queue()
        self.scan()
        with patch("builtins.print") as log:
            run_inventory(self.folder, self.lease, fail, stop, creation_settled=True)
            log.assert_called_once_with("inventory unavailable", flush=True)
        self.assertEqual(self.watch(), "Inspect")
        stop.clear()
        def renewed():
            stop.set()
            return ("renewed",)*3
        self.queue()
        run_inventory(self.folder, self.lease, renewed, stop, creation_settled=True)
        self.assertEqual(self.watch(), "Monitor")

    def test_expired_session_replaced_next_cycle(self):
        from unittest.mock import Mock
        stop = Mock()
        stop.is_set.return_value = False
        states = []
        def after_poll(delay):
            self.assertGreater(delay, 0)
            states.append(self.watch())
            return len(states) == 2
        stop.wait.side_effect = after_poll
        self.sts.add_client_error("get_caller_identity", "ExpiredToken")
        self.queue()
        refresh = Mock(side_effect=[("expired",)*3, ("new",)*3])
        run_inventory(self.folder, self.lease, refresh, stop, creation_settled=True)
        self.sts.assert_no_pending_responses()
        self.assertEqual(states, ["Inspect", "Monitor"])
        self.assertEqual(refresh.call_count, 2)

    def test_lease_changed_during_read(self):
        def replace():
            self.save("lease", dict(self.lease, account="111111111111"))
            return ("fake",)*3
        self.queue()
        with self.assertRaises(ValueError):
            run_inventory(self.folder, self.lease, replace, Event(), creation_settled=True)
        self.assertFalse(json.loads((self.folder/"scan.json").read_text())["complete"])

    def test_live_supervisor(self):
        stop = Event()
        first = Event()
        calls = []
        def refresh():
            calls.append(time.monotonic())
            self.queue("terminated")
            return ("refresh"+str(len(calls)),)*3
        def wait(delay):
            first.set()
            return Event.wait(stop, delay)
        stop.wait = wait
        self.save("control", dict(attempt=self.lease["plan"]["key"]["id"],
                                  heartbeat=datetime.now(timezone.utc).isoformat(), stop=False, cleanupFailed=False))
        dll = Path(__file__).resolve().parents[1]/"experiments/aws-poc/bin/Release/net10.0/AwsPoc.dll"
        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(run_inventory, self.folder, self.lease, refresh, stop, creation_settled=True)
            try:
                self.assertTrue(first.wait(5))
                with self.assertRaises(OSError):
                    self.scan()
                with subprocess.Popen(["dotnet", dll, "supervise", self.folder], stdout=subprocess.PIPE,
                                      text=True) as worker:
                    try:
                        for _ in range(16):
                            try:
                                out, _ = worker.communicate(timeout=5)
                                break
                            except subprocess.TimeoutExpired:
                                self.save("control", dict(attempt=self.lease["plan"]["key"]["id"],
                                          heartbeat=datetime.now(timezone.utc).isoformat(), stop=False, cleanupFailed=False))
                        self.assertEqual(worker.poll(), 0)
                        self.assertGreaterEqual(out.count("tick"), 2)
                    finally:
                        if worker.poll() is None:
                            worker.kill()
            finally:
                stop.set()
                task.result(timeout=10)
        self.assertGreaterEqual(len(calls), 3)
        self.assertTrue(json.loads((self.folder/"pulse.json").read_text())["closed"])
        self.assertEqual(self.watch(), "Closed")

    def test_wrong_role(self):
        self.identity("DemiglaceTrialLaunch")
        with self.assertRaises(ValueError):
            self.scan()
        self.assertEqual(self.watch(), "Inspect")

    def test_access_denied_replaces_previous(self):
        self.queue()
        self.scan()
        self.identity()
        self.ec2.add_client_error("describe_instances", "AccessDenied")
        with self.assertRaises(ClientError):
            self.scan()
        self.assertFalse(json.loads((self.folder/"scan.json").read_text())["complete"])
        self.assertEqual(self.watch(), "Inspect")

    def test_missing_collection_or_token_loop(self):
        for pages in [[{}], [dict(Reservations=[], NextToken="repeat")]*2]:
            self.identity()
            for page in pages:
                self.ec2.add_response("describe_instances", page)
            with self.assertRaises((KeyError, ValueError)):
                self.scan()
            self.assertEqual(self.watch(), "Inspect")


if __name__ == "__main__":
    unittest.main()
