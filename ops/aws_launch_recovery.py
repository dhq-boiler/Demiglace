"""Resolve a monitored RunInstances intent. This module has no creation or deletion operation."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
import re
from tempfile import NamedTemporaryFile
from time import monotonic
from uuid import UUID

from aws_inventory import (REGIONS, inventory, pages, recovery_client, require, resource, rows,
                           valid_id, verify_recovery_identity, writer)
from aws_reclaim import reserve
from aws_reclaim_witness import head
from handoff_transport import MAX, contents, unique


def read_intent(path, attempt, digest):
    raw = contents(path, MAX)
    require(sha256(raw).hexdigest().upper() == digest)
    return decode_intent(raw, attempt)


def decode_intent(raw, attempt):
    record = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    plan = record["plan"]
    key = plan["key"]
    scope = key["scope"]
    require(all(isinstance(key[k], str) for k in ("project", "run", "id")))
    submitted = datetime.fromisoformat(record["submitted"])
    deadline = datetime.fromisoformat(plan["deadline"])
    require(record["clientToken"] == UUID(key["id"]).hex == attempt.hex and
            all(UUID(key[k]).int for k in ("project", "run", "id")) and
            scope["provider"] == "Aws" and scope["accountRef"] == "demiglace-trial" and
            scope["region"] in REGIONS and re.fullmatch(re.escape(scope["region"])+"[a-z]", scope["zone"]) and
            re.fullmatch("[0-9]{12}", record["account"]) and plan["purchase"] == "OnDemand" and
            valid_id(record["subnet"], "subnet") and valid_id(record["securityGroup"], "sg") and
            valid_id(plan["imageId"], "ami") and submitted <= datetime.now(timezone.utc) and
            submitted < datetime.fromisoformat(plan["quoteExpires"]) and
            timedelta(minutes=5) < deadline-submitted <= timedelta(minutes=30))
    return record


def validate_tags(record, kind, item, field, prefix):
    plan = record["plan"]
    key = plan["key"]
    expected = dict(Project=UUID(key["project"]).hex, Run=UUID(key["run"]).hex,
                    Attempt=record["clientToken"], Expires=str(int(datetime.fromisoformat(plan["deadline"]).timestamp())))
    row = resource(item, kind, field, prefix)
    require(len(row["tags"]) == len(expected) and {t["key"]: t["value"] for t in row["tags"]} == expected)


def network(record, nic):
    group, = rows(nic, "Groups")
    address, = rows(nic, "PrivateIpAddresses")
    link = nic["Attachment"]
    require(group["GroupId"] == record["securityGroup"] and nic["SubnetId"] == record["subnet"] and
            nic["OwnerId"] == record["account"] and valid_id(nic["VpcId"], "vpc") and
            link["Status"] == "attached" and link["DeviceIndex"] == 0 and link["DeleteOnTermination"] is True and
            not nic.get("Association") and not nic.get("Ipv6Addresses") and
            address["Primary"] is True and not address.get("Association"))


def identify(record, vm):
    plan = record["plan"]
    validate_tags(record, "Vm", vm, "InstanceId", "i")
    root, = rows(vm, "BlockDeviceMappings")
    nic, = rows(vm, "NetworkInterfaces")
    ebs = root["Ebs"]
    network(record, nic)
    require(vm["ClientToken"] == record["clientToken"] and vm["ImageId"] == plan["imageId"] and
            vm["InstanceType"] == plan["sku"] and vm["Placement"]["AvailabilityZone"] == plan["key"]["scope"]["zone"] and
            vm["Placement"]["Tenancy"] == "default" and not vm.get("InstanceLifecycle") and
            vm["State"]["Name"] in ("running", "stopped", "stopping") and
            vm["Platform"] == "windows" and vm["UsageOperation"] == "RunInstances:0002" and
            vm["VpcId"] == nic["VpcId"] and vm["SubnetId"] == record["subnet"] and not vm.get("PublicIpAddress") and
            vm["RootDeviceType"] == "ebs" and vm["RootDeviceName"] == root["DeviceName"] == "/dev/sda1" and
            ebs["Status"] == "attached" and ebs["DeleteOnTermination"] is True and
            valid_id(ebs["VolumeId"], "vol") and valid_id(nic["NetworkInterfaceId"], "eni"))
    return dict(plan=plan, account=record["account"], submitted=record["submitted"], instanceId=vm["InstanceId"],
                rootDiskId=ebs["VolumeId"], primaryNicId=nic["NetworkInterfaceId"])


def locate(record, credentials, until):
    region = record["plan"]["key"]["scope"]["region"]
    verify_recovery_identity(record["account"], region, credentials)
    with closing(recovery_client("ec2", region, credentials)) as ec2:
        args = dict(Filters=[dict(Name="client-token", Values=[record["clientToken"]])])
        vm, = pages(ec2.describe_instances, args, "Reservations", until, owner=record["account"])
    lease = identify(record, vm)
    expected = {
        "Vm": {"instance-id", "tag:Attempt", "client-token"},
        "Disk": {"volume-id", "tag:Attempt", "attachment.instance-id"},
        "NetworkInterface": {"network-interface-id", "tag:Attempt", "attachment.instance-id"},
    }

    def verify(kind, source, item):
        # A union of search results can conceal a missing reverse association or a stale index.
        require(kind in expected and source in expected[kind])
        expected[kind].remove(source)
        if kind == "Vm":
            require(identify(record, item) == lease and item["VpcId"] == vm["VpcId"])
        elif kind == "Disk":
            validate_tags(record, kind, item, "VolumeId", "vol")
            link, = rows(item, "Attachments")
            require(item["VolumeId"] == lease["rootDiskId"] and item["State"] == "in-use" and
                    item["AvailabilityZone"] == vm["Placement"]["AvailabilityZone"] and item["Encrypted"] is True and
                    item["VolumeType"] == "gp3" and item["Size"] == 50 and link["Device"] == vm["RootDeviceName"] and
                    link["DeleteOnTermination"] is True)
        else:
            validate_tags(record, kind, item, "NetworkInterfaceId", "eni")
            network(record, item)
            require(item["NetworkInterfaceId"] == lease["primaryNicId"] and item["VpcId"] == vm["VpcId"])

    gone, resources = inventory(lease, credentials, until, verify_bindings=True, verify_source=verify)
    require(not gone and not any(expected.values()) and len(resources) == 3)
    return lease


def publish_bytes_once(path, packet):
    # A partially written file must never become the source for a later recovery.
    temp = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(packet)
            temp.flush()
            os.fsync(temp.fileno())
        os.link(temp.name, path)
        if os.name != "nt":
            parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
    finally:
        os.unlink(temp.name)


def publish_once(path, value):
    publish_bytes_once(path, json.dumps(value, allow_nan=False).encode("utf-8"))


def _bind(monitor, folder, attempt, digest, refresh):
    receipt = monitor / (attempt.hex+".monitor")
    bound = monitor / (attempt.hex+".bound")
    target = folder / "lease.json"
    with writer(monitor, attempt.hex+".lock"), writer(folder):
        record = read_intent(receipt, attempt, digest)
        if bound.exists():
            evidence = json.loads(bound.read_bytes())
            require(evidence["digest"] == digest)
            lease = evidence["lease"]
            require(evidence["bound"] == head(lease, "bound").decode("ascii") and
                    lease["plan"] == record["plan"] and lease["account"] == record["account"] and
                    lease["submitted"] == record["submitted"] and valid_id(lease["instanceId"], "i") and
                    valid_id(lease["rootDiskId"], "vol") and valid_id(lease["primaryNicId"], "eni"))
        else:
            require(not target.exists())
            until = monotonic()+30
            credentials = tuple(refresh())
            require(monotonic() < until)
            lease = locate(record, credentials, until)
            require(read_intent(receipt, attempt, digest) == record and monotonic() < until)
            publish_once(bound, dict(digest=digest, lease=lease, bound=head(lease, "bound").decode("ascii")))
        if not target.exists():
            publish_once(target, lease)
        require(json.loads(target.read_bytes()) == lease)
        return lease


class UnresolvedLaunch(Exception):
    pass


def bind_launch(monitor, folder, attempt, digest, refresh):
    """The independent monitor supplies the original attempt UUID, digest and private receipt directory."""
    require(isinstance(attempt, UUID) and monitor.resolve() != folder.resolve())
    try:
        return _bind(monitor, folder, attempt, digest, refresh)
    except Exception:
        # An empty or partial lookup is not evidence of rejection. Preserve the reservation on every failure.
        try:
            reserve(monitor / (attempt.hex+".unresolved"), dict(attempt=attempt.hex, reason="creation-unknown"))
        except FileExistsError:
            pass
    raise UnresolvedLaunch("creation-unknown")
