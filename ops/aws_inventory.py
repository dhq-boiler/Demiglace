"""C06 read-only EC2 inventory for a single trusted lease and single writer."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
import re
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from uuid import UUID

import boto3
from botocore.config import Config

REGIONS = {"ap-northeast-1", "ap-northeast-3", "us-east-1", "us-west-2"}
SOURCES = (
    ("instances", "Reservations", "Vm", "InstanceId", "i"),
    ("volumes", "Volumes", "Disk", "VolumeId", "vol"),
    ("network_interfaces", "NetworkInterfaces", "NetworkInterface", "NetworkInterfaceId", "eni"),
    ("addresses", "Addresses", "Address", "AllocationId", "eipalloc"),
    ("snapshots", "Snapshots", "Snapshot", "SnapshotId", "snap"),
)


def require(condition):
    if not condition:
        raise ValueError("incomplete inventory")


def rows(page, name):
    values = page[name]
    require(isinstance(values, list))
    return values


def pages(method, args, field, until, *, owner=None):
    seen = set()
    for _ in range(100):
        require(monotonic() < until)
        page = method(**args)
        for item in rows(page, field):
            if field == "Reservations":
                if owner is not None:
                    require(item.get("OwnerId") == owner)
                instances = rows(item, "Instances")
                require(instances)
                yield from instances
            else:
                yield item
        if "NextToken" not in page:
            return
        token = page["NextToken"]
        require(isinstance(token, str) and token.strip() and token not in seen)
        seen.add(token)
        args["NextToken"] = token
    raise ValueError("page limit")


def valid_id(value, prefix):
    return isinstance(value, str) and re.fullmatch(prefix + "-[0-9a-f]{8}(?:[0-9a-f]{9})?", value)


def resource(item, kind, field, prefix):
    require(valid_id(item[field], prefix))
    tags = []
    source = item.get("TagSet" if kind == "NetworkInterface" else "Tags", [])
    require(isinstance(source, list))
    for tag in source:
        if tag["Key"] in ("Project", "Run", "Attempt", "Expires"):
            require(isinstance(tag["Value"], str))
            tags.append(dict(key=tag["Key"], value=tag["Value"]))
    state, attached = "observed", False
    if kind == "Vm":
        state = item["State"]["Name"]
        require(state in ("pending", "running", "stopping", "stopped", "shutting-down", "terminated"))
    if kind == "Disk":
        state = item["State"]
        require(state in ("creating", "available", "in-use", "deleting", "deleted", "error"))
        attached = bool(rows(item, "Attachments"))
    return dict(kind=kind, id=item[field], state=state, attached=attached,
                tags=sorted(tags, key=lambda x: x["key"]))


def require_bindings(lease, kind, item):
    vm, disk, nic = (lease[k] for k in ("instanceId", "rootDiskId", "primaryNicId"))
    if kind == "Vm" and item["State"]["Name"] != "terminated":
        root, = rows(item, "BlockDeviceMappings")
        network, = rows(item, "NetworkInterfaces")
        require(item["InstanceId"] == vm and root["DeviceName"] == item["RootDeviceName"]
                and root["Ebs"]["VolumeId"] == disk and network["NetworkInterfaceId"] == nic)
    if kind == "Disk" and item["State"] == "in-use":
        link, = rows(item, "Attachments")
        require(link["InstanceId"] == vm and link["State"] == "attached")
    if kind == "NetworkInterface":
        link = item["Attachment"]
        require(link["InstanceId"] == vm and link["DeviceIndex"] == 0 and link["Status"] == "attached")


class InventoryConflict(ValueError):
    pass


def recovery_client(service, region, credentials):
    require(service in ("ec2","sts") and region in REGIONS)
    access, secret, token = credentials
    require(all(isinstance(x, str) and x.strip() for x in (access, secret, token)))
    session = boto3.Session(aws_access_key_id=access, aws_secret_access_key=secret,
                            aws_session_token=token, region_name=region)
    config = Config(retries={"total_max_attempts": 1, "mode": "standard"},
                    connect_timeout=2, read_timeout=3, proxies={}, ignore_configured_endpoint_urls=True)
    return session.client(service, region_name=region, config=config, verify=True,
                          endpoint_url=f"https://{service}.{region}.amazonaws.com")


def verify_recovery_identity(account, region, credentials):
    with closing(recovery_client("sts",region,credentials)) as sts:
        identity = sts.get_caller_identity()
        role = f"arn:aws:sts::{account}:assumed-role/DemiglaceTrialRecovery/"
        require(identity["Account"] == account and identity["Arn"].startswith(role)
                and re.fullmatch(r"[\w+=,.@-]{2,64}", identity["Arn"][len(role):], re.ASCII))


def inventory(lease, credentials, until, *, verify_bindings=False, verify_source=None):
    key, account = lease["plan"]["key"], lease["account"]
    scope = key["scope"]
    region = scope["region"]
    require(scope["provider"] == "Aws" and scope["accountRef"] == "demiglace-trial"
            and region in REGIONS and re.fullmatch("[0-9]{12}", account))
    attempt = UUID(key["id"]).hex
    vm, disk, nic = (lease.get(k) for k in ("instanceId", "rootDiskId", "primaryNicId"))
    if lease.get("rejected") is True:
        require(vm is disk is nic is None)
    else:
        require(lease.get("rejected", False) is False and valid_id(vm, "i")
                and valid_id(disk, "vol") and valid_id(nic, "eni"))
    credentials = tuple(credentials)
    verify_recovery_identity(account,region,credentials)
    filters = {
        "Vm": [("client-token", attempt), ("instance-id", vm)],
        "Disk": [("volume-id", disk), ("attachment.instance-id", vm)],
        "NetworkInterface": [("network-interface-id", nic), ("attachment.instance-id", vm)],
        "Address": [("network-interface-id", nic)],
        "Snapshot": [("volume-id", disk)],
    }
    found = {}
    unexpected_vm = False
    try:
        with closing(recovery_client("ec2",region,credentials)) as ec2:
            for api, field, kind, name, prefix in SOURCES:
                method = getattr(ec2, "describe_" + api)
                for attr, value in [("tag:Attempt", attempt), *filters[kind]]:
                    if value is None:
                        continue
                    args = dict(Filters=[dict(Name=attr, Values=[value])])
                    if kind == "Snapshot":
                        args["OwnerIds"] = ["self"]
                    owner = account if verify_source is not None else None
                    for item in pages(method, args, field, until, owner=owner):
                        if kind == "Vm" and valid_id(item.get(name), prefix) and item[name] != vm:
                            unexpected_vm = True
                        if verify_bindings:
                            require_bindings(lease, kind, item)
                        if verify_source is not None:
                            verify_source(kind, attr, item)
                        row = resource(item, kind, name, prefix)
                        require(found.setdefault(row["id"], row) == row)
    except Exception as error:
        # A later query failure must not erase an already observed identity conflict.
        if unexpected_vm:
            raise InventoryConflict("unexpected instance") from error
        raise
    if unexpected_vm:
        raise InventoryConflict("unexpected instance")
    require(monotonic() < until)
    # 空の照会結果だけでは作成直後の反映遅延と終了を区別できない。
    terminated = {r["id"] for r in found.values() if r["state"] == "terminated"}
    return bool(terminated), [r for r in found.values() if r["id"] not in terminated]


class PublishError(RuntimeError):
    pass


def publish(folder, scan, filename="scan.json"):
    with NamedTemporaryFile(dir=folder, mode="w", encoding="utf-8", delete=False) as f:
        try:
            json.dump(scan, f)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            for n in range(6):
                try:
                    os.replace(f.name, folder / filename)
                    break
                except PermissionError as error:
                    if n == 5 or getattr(error, "winerror", None) not in (5, 32):
                        raise
                    sleep(.02)
        finally:
            f.close()
            if os.path.exists(f.name):
                os.unlink(f.name)


@contextmanager
def writer(folder, name="inventory.lock"):
    with (folder / name).open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def read_lease(folder):
    return json.loads((folder / "lease.json").read_text(encoding="utf-8"))


def incomplete(lease):
    return dict(key=lease["plan"]["key"], account=lease["account"],
                at=datetime.now(timezone.utc).isoformat(), complete=False,
                creationSettled=False, instanceGone=False, resources=[])


def collect(folder, lease, refresh, creation_settled):
    scan = incomplete(lease)
    until = monotonic() + 30
    try:
        require(read_lease(folder) == lease)
        credentials = refresh()
        require(monotonic() < until)
        try:
            gone, resources = inventory(lease, credentials, until)
        except InventoryConflict:
            # A later successful scan can replace scan.json before the next watcher tick.
            try:
                publish(folder, dict(key=scan["key"], account=scan["account"],
                                     at=datetime.now(timezone.utc).isoformat()), "inventory-conflict.json")
            except OSError as error:
                raise PublishError("cannot publish inventory conflict") from error
            raise
        require(read_lease(folder) == lease)
        scan.update(complete=True, creationSettled=creation_settled is True,
                    instanceGone=gone, resources=resources)
    finally:
        try:
            publish(folder, scan)
        except OSError as error:
            raise PublishError("cannot publish inventory") from error
    return scan


def write_scan(folder, credentials, *, creation_settled=False):
    with writer(folder):
        return collect(folder, read_lease(folder), lambda: credentials, creation_settled)


def run_inventory(folder, expected_lease, refresh, stop, *, creation_settled=False):
    """Run alongside supervise. The caller owns the stop event and credential source."""
    lease = json.loads(json.dumps(expected_lease))
    with writer(folder):
        publish(folder, incomplete(lease))
        while not stop.is_set():
            start = monotonic()
            try:
                collect(folder, lease, refresh, creation_settled)
            except PublishError:
                raise
            except Exception:
                # 認証情報や応答本文が例外に含まれるため、監視ログに転記しない。
                require(read_lease(folder) == lease)
                print("inventory unavailable", flush=True)
            if stop.wait(max(1, 15 - (monotonic() - start))):
                break
