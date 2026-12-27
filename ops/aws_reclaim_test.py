"""No AWS access. All requests, including both recovery operations, use SDK Stubber."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from aws_reclaim_witness import ReclaimWitness, WitnessPair, provision
from dispatch_witness_test import serve
from handoff_transport_test import certificate
from threading import Barrier
import unittest
from unittest.mock import Mock, patch

from aws_inventory_test import InventoryFixture
import aws_reclaim


class ReclaimFixture(InventoryFixture):
    def setUp(self):
        super().setUp()
        root = Path(self.enterContext(TemporaryDirectory()))
        self.server, self.agent = root/"server", root/"agent"
        self.mirror = root/"mirror"
        collector = certificate(self.agent, "collector")
        for folder in (self.server, self.mirror):
            public = certificate(folder, "127.0.0.1")
            (folder/"peer.pem").write_bytes(collector)
            (self.agent/(folder.name+".pem")).write_bytes(public)
            provision(folder, self.lease)
        self.witness = self.connect()
        self.client = self.ec2.client
        self.refresh = Mock(return_value=("temporary",)*3)
        def send(credentials, region, method, params):
            self.assertEqual(credentials, self.refresh.return_value)
            self.assertEqual(region, "ap-northeast-1")
            return getattr(self.client, method)(**params)
        self.send = Mock(side_effect=send)

    def connect(self):
        def peer(folder):
            port = self.enterContext(serve(folder))
            return ReclaimWitness("127.0.0.1", port, self.agent/"identity.pem", self.agent/(folder.name+".pem"))
        return WitnessPair(peer(self.server), peer(self.mirror))

    def dispatch(self):
        return aws_reclaim.dispatch_once(self.folder, self.lease, self.refresh, self.send,
                                         witness=self.witness, creation_settled=True)

    def resources(self, *, gone=False, link=None, extra_disk=False, unrelated=False):
        disk = dict(VolumeId=self.disk, Tags=self.tags, State="available", Attachments=[])
        extra = {("volumes","volume-id"): [disk]}
        fields = dict(RootDeviceName="/dev/sda1",
                      BlockDeviceMappings=[dict(DeviceName="/dev/sda1", Ebs=dict(VolumeId=self.disk))],
                      NetworkInterfaces=[dict(NetworkInterfaceId=self.nic)])
        if not gone or link:
            disk.update(State="in-use", Attachments=[dict(InstanceId=link or self.vm, State="attached")])
        if not gone:
            extra[("network_interfaces","network-interface-id")] = [
                dict(NetworkInterfaceId=self.nic, TagSet=self.tags,
                     Attachment=dict(InstanceId=self.vm, DeviceIndex=0, Status="attached"))]
        if extra_disk:
            fields["BlockDeviceMappings"].append(dict(DeviceName="/dev/sdb", Ebs=dict(VolumeId="vol-aaaaaaaa")))
        if unrelated:
            extra[("addresses","network-interface-id")] = [dict(AllocationId="eipalloc-12345678")]
        self.queue("terminated" if gone else "running", extra, fields)

    def decide(self, gone=False):
        self.resources(gone=gone)
        self.scan()
        self.assertEqual(self.watch(stop=True), "DeleteDisk" if gone else "Terminate")


class ReclaimTest(ReclaimFixture):
    def test_extra_terminated_vm_prevents_disk_deletion_at_last_check(self):
        self.decide(gone=True)
        def terminated(identifier):
            return dict(InstanceId=identifier, State=dict(Name="terminated"), Tags=self.tags)
        self.queue(None, {
            ("instances", "client-token"): [dict(Instances=[terminated(self.vm), terminated("i-abcdef01")])],
            ("volumes", "volume-id"): [dict(VolumeId=self.disk, Tags=self.tags, State="available", Attachments=[])],
        })
        with self.assertRaises(ValueError):
            self.dispatch()
        self.ec2.assert_no_pending_responses()
        self.send.assert_not_called()
        self.assertFalse((self.folder/"DeleteDisk.intent").exists())

    def test_two_distinct_requests_no_replay(self):
        self.decide()
        self.resources()
        change = dict(InstanceId=self.vm, CurrentState=dict(Name="shutting-down"))
        self.ec2.add_response("terminate_instances", dict(TerminatingInstances=[change]), {"InstanceIds":[self.vm]})
        self.assertEqual(self.dispatch(), "accepted")
        self.assertEqual(self.dispatch(), "reconcile")
        self.decide(True)
        self.resources(gone=True)
        self.ec2.add_response("delete_volume", dict(ResponseMetadata=dict(HTTPStatusCode=200)), {"VolumeId":self.disk})
        self.assertEqual(self.dispatch(), "accepted")
        self.assertEqual(self.dispatch(), "reconcile")
        self.ec2.assert_no_pending_responses()
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(len(list(self.folder.glob("*.ack"))), 2)
        self.assertNotIn("temporary", (self.folder/"Terminate.intent").read_text())
        self.assertEqual(json.loads((self.folder/"journal.json").read_text())["decision"]["action"], "DeleteDisk")

    def test_reattached_volume(self):
        self.decide(True)
        self.resources(gone=True, link=self.vm)
        self.assertEqual(self.dispatch(), "inspect")
        self.send.assert_not_called()

    def test_ownership_change(self):
        self.decide()
        self.tags[0]["Value"] = "changed"
        self.resources()
        self.assertEqual(self.dispatch(), "inspect")
        self.send.assert_not_called()

    def test_unexpected_ip(self):
        self.decide()
        self.resources(unrelated=True)
        self.assertEqual(self.dispatch(), "inspect")
        self.send.assert_not_called()

    def test_extra_mapping(self):
        self.decide()
        self.resources(extra_disk=True)
        with self.assertRaises(ValueError):
            self.dispatch()
        self.send.assert_not_called()

    def test_stale_decision(self):
        self.decide()
        journal = json.loads((self.folder/"journal.json").read_text())
        journal["at"] = (datetime.now(timezone.utc)-timedelta(seconds=31)).isoformat()
        self.save("journal", journal)
        self.resources()
        self.assertEqual(self.dispatch(), "inspect")
        self.send.assert_not_called()

    def test_response_loss_and_restart(self):
        self.decide()
        self.resources()
        self.send.side_effect = TimeoutError
        self.assertEqual(self.dispatch(), "reconcile")
        self.decide()
        self.assertEqual(self.dispatch(), "reconcile")
        self.send.assert_called_once()
        self.assertFalse((self.folder/"Terminate.ack").exists())

    def test_journal_changed_during_reservation(self):
        self.decide()
        self.resources()
        real = aws_reclaim.reserve
        def changed(path, record):
            real(path, record)
            self.save("journal", {"decision":{"action":"Inspect"}})
        with patch("aws_reclaim.reserve", changed):
            self.assertEqual(self.dispatch(), "reconcile")
        self.send.assert_not_called()

    def test_creation_is_not_confirmed_by_credentials(self):
        self.decide()
        with self.assertRaises(ValueError):
            aws_reclaim.dispatch_once(self.folder, self.lease, self.refresh, self.send, witness=self.witness)
        self.refresh.assert_not_called()
        self.send.assert_not_called()

    def test_wrong_role_after_judgment(self):
        self.decide()
        self.identity("DemiglaceTrialLaunch")
        with self.assertRaises(ValueError):
            self.dispatch()
        self.send.assert_not_called()
        self.assertFalse((self.folder/"Terminate.intent").exists())

    def test_unexpected_response_is_not_confirmation(self):
        self.decide()
        self.resources()
        self.send.side_effect = None
        self.send.return_value = dict(TerminatingInstances=[
            dict(InstanceId="i-abcdef01", CurrentState=dict(Name="terminated"))])
        self.assertEqual(self.dispatch(), "reconcile")
        self.assertEqual(self.dispatch(), "reconcile")
        self.assertFalse((self.folder/"Terminate.ack").exists())
        self.send.assert_called_once()

    def test_no_dispatch_without_persistent_intent(self):
        self.decide()
        self.resources()
        with patch("aws_reclaim.os.fsync", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                self.dispatch()
        self.send.assert_not_called()
        self.assertEqual(self.dispatch(), "reconcile")

    def test_notification_receipt_does_not_cancel_same_decision(self):
        self.decide()
        self.resources()
        real = aws_reclaim.reserve
        def delivered(path, record):
            real(path, record)
            if path.suffix == ".intent":
                state = json.loads((self.folder/"journal.json").read_text())
                state["deliveries"] = [dict(admin=True, webhook=False)]
                self.save("journal", state)
        self.send.side_effect = None
        self.send.return_value = dict(TerminatingInstances=[
            dict(InstanceId=self.vm, CurrentState=dict(Name="shutting-down"))])
        with patch("aws_reclaim.reserve", delivered):
            self.assertEqual(self.dispatch(), "accepted")
        self.send.assert_called_once()

    def test_concurrent_senders(self):
        self.decide()
        self.resources()
        snapshot = aws_reclaim.inventory(self.lease, self.refresh(), float("inf"), verify_bindings=True)
        barrier = Barrier(2)
        def inspect(*args, **kwargs):
            barrier.wait(timeout=5)
            return snapshot
        self.send.side_effect = TimeoutError
        with patch("aws_reclaim.inventory", inspect), ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.dispatch(), range(2)))
        self.assertEqual(results, ["reconcile", "reconcile"])
        self.send.assert_called_once()


if __name__ == "__main__":
    unittest.main()
