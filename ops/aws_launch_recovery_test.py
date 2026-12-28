"""A mock EC2 sender exits before a fresh monitor discovers the instance and its attachments."""
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
import os
import subprocess
import time
from unittest.mock import Mock, patch
import unittest
from uuid import UUID

from aws_inventory_test import InventoryFixture
from aws_launch_recovery import bind_launch, UnresolvedLaunch
from aws_reclaim import DLL, Ec2Recovery, dispatch_once
from aws_reclaim_witness import ReclaimWitness, WitnessPair, provision, head
from dispatch_witness_test import serve
from handoff_transport_test import certificate


class LaunchFixture(InventoryFixture):
    def setUp(self):
        super().setUp()
        home = self.folder
        self.folder = home/"watch"
        self.monitor = home/"monitor"
        self.folder.mkdir()
        self.monitor.mkdir()
        (self.folder/"routes.json").write_bytes((home/"routes.json").read_bytes())
        self.id = UUID(self.attempt)
        self.receipt = self.monitor/(self.attempt+".monitor")

    def configure_inventory(self, original):
        intent = json.loads(original)
        self.lease = dict(plan=intent["plan"], account=intent["account"], submitted=intent["submitted"],
                          instanceId=self.vm, rootDiskId=self.disk, primaryNicId=self.nic)
        self.refresh = Mock(return_value=("synthetic",)*3)
        self.key = intent["plan"]["key"]
        self.zone = self.key["scope"]["zone"]
        self.account = intent["account"]
        expires = str(int(datetime.fromisoformat(intent["plan"]["deadline"]).timestamp()))
        self.tags = [dict(Key=k, Value=v) for k,v in [
            ("Project", UUID(self.key["project"]).hex), ("Run", UUID(self.key["run"]).hex),
            ("Attempt", self.attempt), ("Expires", expires), ("Extra", "not-for-export")]]
        attachment = dict(DeviceIndex=0, Status="attached", DeleteOnTermination=True)
        nic = dict(NetworkInterfaceId=self.nic, SubnetId=intent["subnet"], OwnerId=self.account,
                   Groups=[dict(GroupId=intent["securityGroup"])], PrivateIpAddresses=[dict(Primary=True)],
                   VpcId="vpc-00000004", Attachment=attachment)
        self.machine = dict(InstanceId=self.vm, ClientToken=self.attempt, State=dict(Name="running"),
                            ImageId=intent["plan"]["imageId"], InstanceType="t3.medium", Tags=self.tags,
                            Platform="windows", UsageOperation="RunInstances:0002", RootDeviceType="ebs",
                            RootDeviceName="/dev/sda1", SubnetId=intent["subnet"], VpcId=nic["VpcId"],
                            Placement=dict(AvailabilityZone=self.zone, Tenancy="default"),
                            BlockDeviceMappings=[dict(DeviceName="/dev/sda1",
                                Ebs=dict(VolumeId=self.disk, DeleteOnTermination=True, Status="attached"))],
                            NetworkInterfaces=[nic])
        self.volume = dict(VolumeId=self.disk, State="in-use", Size=50, Encrypted=True, VolumeType="gp3",
                           AvailabilityZone=self.zone, Tags=self.tags,
                           Attachments=[dict(Device="/dev/sda1", InstanceId=self.vm,
                                             State="attached", DeleteOnTermination=True)])
        self.interface = dict(nic, TagSet=self.tags, Attachment=dict(attachment, InstanceId=self.vm))

    def identity(self, role="DemiglaceTrialRecovery"):
        self.sts.add_response("get_caller_identity", dict(Account=self.account,
            Arn=f"arn:aws:sts::{self.account}:assumed-role/{role}/fixture"))

    def discovery(self, machines=None, owner=None, *, more=False):
        self.identity()
        args = dict(Filters=[dict(Name="client-token", Values=[self.attempt])])
        group = dict(OwnerId=owner or self.account, Instances=[self.machine] if machines is None else machines)
        if more:
            self.ec2.add_response("describe_instances", dict(Reservations=[], NextToken="next"), args.copy())
            args["NextToken"] = "next"
        self.ec2.add_response("describe_instances", dict(Reservations=[group] if group["Instances"] else []), args)

    def sources(self, change=None):
        vm = [dict(OwnerId=self.account, Instances=[self.machine])]
        extras = {}
        for name,value,field in (("instances",vm,"instance-id"), ("volumes",[self.volume],"volume-id"),
                                 ("network_interfaces",[self.interface],"network-interface-id")):
            for source in ("tag:Attempt",field,"client-token" if name=="instances" else "attachment.instance-id"):
                extras[name,source] = deepcopy(value)
        if change:
            change(extras)
        self.queue(None,extras)

class LostLaunch(LaunchFixture):
    def setUp(self):
        super().setUp()
        cmd = ["dotnet", DLL, "--lost-launch-fixture", self.monitor, self.attempt]
        self.digest = subprocess.check_output(cmd, timeout=15, text=True).strip()
        original = self.receipt.read_bytes()
        self.assertEqual(sha256(original).hexdigest().upper(), self.digest)
        self.assertNotIn(b"fixture-session", original)
        # The creator and its intent file are gone. Only the independent receipt survives.
        (self.monitor/(self.attempt+".intent")).unlink()
        self.configure_inventory(original)

    def bind(self):
        return bind_launch(self.monitor, self.folder, self.id, self.digest, self.refresh)

    def held(self):
        with self.assertRaisesRegex(UnresolvedLaunch,"^creation-unknown$") as result:
            self.bind()
        self.assertIsNone(result.exception.__context__)
        self.assertFalse((self.folder/"lease.json").exists())
        self.assertFalse((self.monitor/(self.attempt+".bound")).exists())
        self.assertTrue((self.monitor/(self.attempt+".unresolved")).exists())

    def test_lost_reply_to_live_watch_and_stop(self):
        self.discovery(more=True)
        self.sources()
        self.assertEqual(self.lease,self.bind())
        self.ec2.assert_no_pending_responses()
        self.sts.assert_no_pending_responses()
        self.refresh.assert_called_once()
        self.assertNotIn("not-for-export",(self.folder/"lease.json").read_text())
        for stop,expected in ((False,"Monitor"),(True,"Terminate")):
            self.sources()
            self.assertTrue(self.scan()["creationSettled"])
            self.assertEqual(self.watch(stop=stop),expected)
        journal = json.loads((self.folder/"journal.json").read_bytes())
        self.assertEqual(journal["decision"]["target"],self.vm)
        self.assertFalse((self.folder/"Terminate.intent").exists())

    def witnesses(self):
        client = self.monitor/"client"
        collector = certificate(client, "collector")
        def start(name):
            root = self.monitor/name
            peer = certificate(root, "127.0.0.1")
            (root/"peer.pem").write_bytes(collector)
            pinned = client/(name+".pem")
            pinned.write_bytes(peer)
            provision(root, self.lease)
            port = self.enterContext(serve(root))
            return ReclaimWitness("127.0.0.1", port, client/"identity.pem", pinned)
        return WitnessPair(start("primary"), start("secondary"))

    def test_recovered_lease_to_guarded_termination_and_confirmed_closure(self):
        self.discovery()
        self.sources()
        lease = self.bind()
        self.assertEqual(lease,self.lease)
        witness = self.witnesses()
        sender = Ec2Recovery(head(lease,"bound"))
        self.sources()
        self.scan()
        self.assertEqual(self.watch(stop=True), "Terminate")
        self.sources()
        self.ec2.add_client_error("terminate_instances", "DryRunOperation", http_status_code=412,
                                  response_meta={"RetryAttempts":0},
                                  expected_params=dict(InstanceIds=[self.vm], DryRun=True))
        self.sources()
        self.ec2.add_response("terminate_instances",dict(ResponseMetadata=dict(HTTPStatusCode=200,RetryAttempts=0),
            TerminatingInstances=[dict(InstanceId=self.vm, CurrentState=dict(Name="shutting-down"))]),
            dict(InstanceIds=[self.vm]))
        def drain():
            return dispatch_once(self.folder,lease,self.refresh,sender,witness=witness,creation_settled=True)
        self.assertEqual(drain(),"accepted")
        self.assertEqual(drain(),"reconcile")
        self.ec2.assert_no_pending_responses()
        self.queue("terminated")
        self.scan()
        self.assertEqual(self.watch(stop=True),"Inspect")
        time.sleep(30.2)
        self.queue("terminated")
        self.scan()
        self.assertEqual(self.watch(stop=True),"Closed")
        self.sts.assert_no_pending_responses()

    def test_absence_never_releases_the_slot_and_a_later_observation_can_bind(self):
        self.discovery([])
        self.held()
        self.ec2.assert_no_pending_responses()
        self.discovery()
        self.sources()
        self.assertEqual(self.bind(), self.lease)

    def test_multiple_matches_or_ambiguous_attachment_are_not_adopted(self):
        for vm in [dict(self.machine, InstanceId="i-87654321"), self.machine]:
            self.discovery([self.machine,vm])
            self.held()
        for change in [dict(State=dict(Name="terminated")), dict(State=dict(Name="pending")),
                       dict(InstanceLifecycle="spot"),dict(ClientToken="different"),
                       dict(UsageOperation="RunInstances:0102"),dict(ImageId="ami-00001000"),
                       dict(InstanceType="m6i.large"),dict(SubnetId="subnet-00000003"),
                       dict(Placement=dict(Tenancy="default", AvailabilityZone="ap-northeast-1b")),
                       dict(PublicIpAddress="192.0.2.23"), dict(NetworkInterfaces=[]),
                       dict(NetworkInterfaces=[dict(self.machine["NetworkInterfaces"][0], PrivateIpAddresses=[])]),
                       dict(NetworkInterfaces=[dict(self.machine["NetworkInterfaces"][0], PrivateIpAddresses=[dict(Primary=False)])]),
                       dict(BlockDeviceMappings=self.machine["BlockDeviceMappings"]*2),
                       dict(Tags=self.tags[1:]),dict(Tags=self.tags+[self.tags[0]])]:
            with self.subTest(fields=list(change)):
                self.discovery([dict(self.machine, **change)])
                self.held()
                self.ec2.assert_no_pending_responses()
        self.discovery(owner="111111111111")
        self.held()
        self.ec2.assert_no_pending_responses()

    def test_missing_reverse_match_even_when_tag_and_id_agree(self):
        self.discovery()
        self.sources(lambda rows:rows.update({("volumes","attachment.instance-id"):[]}))
        self.held()
        self.ec2.assert_no_pending_responses()

    def test_contaminated_nic(self):
        self.interface["Groups"].append(dict(GroupId="sg-00000008"))
        self.discovery()
        self.sources()
        self.held()

    def test_unrelated_volume(self):
        self.volume["Attachments"][0]["InstanceId"]="i-abcdef01"
        self.discovery()
        self.sources()
        self.held()

    def test_mutated_disk_ownership(self):
        self.volume["Tags"]=self.tags[1:]
        self.discovery()
        self.sources()
        self.held()

    def test_orphan_address(self):
        self.discovery()
        self.sources(lambda rows:rows.update({("addresses","network-interface-id"):[
            dict(AllocationId="eipalloc-00000001")]}))
        self.held()

    def test_no_privileges_on_wrong_role(self):
        self.identity("DemiglaceTrialLaunch")
        self.held()
        self.sts.assert_no_pending_responses()

    def test_receipt_replaced_before_refresh(self):
        self.receipt.write_bytes(self.receipt.read_bytes()+b" ")
        self.held()
        self.refresh.assert_not_called()

    def test_receipt_replaced_during_read(self):
        def refresh():
            self.receipt.write_bytes(self.receipt.read_bytes()+b" ")
            return ("mock",)*3
        self.refresh.side_effect=refresh
        self.discovery()
        self.sources()
        self.held()
        self.ec2.assert_no_pending_responses()

    def test_errors_do_not_persist_private_details(self):
        self.refresh.side_effect=ValueError("sensitive-credential-detail")
        self.held()
        self.assertNotIn(b"sensitive-credential-detail",(self.monitor/(self.attempt+".unresolved")).read_bytes())

    def test_monitor_record_restores_same_binding_without_discovery(self):
        self.discovery()
        self.sources()
        self.assertEqual(self.bind(),self.lease)
        self.folder=self.folder.parent/"restored"
        self.folder.mkdir()
        self.refresh.side_effect=AssertionError("No lookup on restore")
        self.assertEqual(self.bind(),self.lease)
        self.refresh.assert_called_once()
        self.save("lease",dict(self.lease, instanceId="i-12345678"))
        with self.assertRaises(UnresolvedLaunch):
            self.bind()
        self.assertEqual(json.loads((self.folder/"lease.json").read_bytes())["instanceId"],"i-12345678")

    def test_bound_disk_corruption_stops_restore(self):
        self.discovery()
        self.sources()
        self.assertEqual(self.bind(), self.lease)
        self.folder=self.folder.parent/"restored"
        self.folder.mkdir()
        path=self.monitor/(self.attempt+".bound")
        path.write_text(path.read_text().replace(self.disk,"vol-10203040"))
        with self.assertRaises(UnresolvedLaunch):
            self.bind()
        self.assertFalse((self.folder/"lease.json").exists())
        self.refresh.assert_called_once()

    def test_failed_durable_write_does_not_publish_a_binding(self):
        self.discovery()
        self.sources()
        real = os.fsync
        writes = 0
        def fail_first(fd):
            nonlocal writes
            writes += 1
            if writes == 1:
                raise OSError("first sync failed")
            real(fd)
        with patch("os.fsync",side_effect=fail_first):
            self.held()
        self.assertGreaterEqual(writes,2)
        self.discovery()
        self.sources()
        self.assertEqual(self.bind(),self.lease)

    def test_local_publish_failure_restores_from_receipt_without_reinventing_ids(self):
        self.discovery()
        self.sources()
        original = os.fsync
        writes = 0
        def fail_local(fd):
            nonlocal writes
            writes += 1
            if writes == (2 if os.name=="nt" else 3):
                raise OSError("local sync failed")
            original(fd)
        with patch("os.fsync",side_effect=fail_local):
            with self.assertRaises(UnresolvedLaunch):
                self.bind()
        self.assertTrue((self.monitor/(self.attempt+".bound")).exists())
        self.assertFalse((self.folder/"lease.json").exists())
        self.refresh.side_effect=AssertionError("The monitor has already fixed the IDs")
        self.assertEqual(self.bind(),self.lease)
        self.refresh.assert_called_once()


if __name__ == "__main__":
    unittest.main()
