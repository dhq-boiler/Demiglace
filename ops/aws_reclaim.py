"""C06 recovery dispatch boundary. No default transport or credential source."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
import json
import os
from pathlib import Path
import subprocess
from uuid import UUID
from time import monotonic

from botocore.exceptions import ClientError

from aws_reclaim_witness import WitnessPair, head
from aws_inventory import incomplete, inventory, read_lease, recovery_client, require, writer

DLL = Path(__file__).resolve().parents[1]/"experiments/aws-poc/bin/Release/net10.0/AwsPoc.dll"


@dataclass(frozen=True)
class Ec2Recovery:
    """Explicit SDK opt-in pinned to the original lease in both witnesses."""
    bound: bytes


@contextmanager
def _prepare(send, credentials, region, action, target):
    vm = action == "Terminate"
    require(vm or action == "DeleteDisk")
    params = {"InstanceIds": [target]} if vm else {"VolumeId": target}
    if not isinstance(send, Ec2Recovery):
        yield partial(send, credentials, region, "terminate_instances" if vm else "delete_volume", params)
        return
    with closing(recovery_client("ec2", region, credentials)) as ec2:
        method = ec2.terminate_instances if vm else ec2.delete_volume
        try:
            method(**params, DryRun=True)
        except ClientError as error:
            meta = error.response.get("ResponseMetadata", {})
            allowed = (error.response.get("Error", {}).get("Code") == "DryRunOperation"
                       and 400 <= meta.get("HTTPStatusCode", 0) < 500 and meta.get("RetryAttempts") == 0)
        else:
            allowed = False
        # A normal response is not a positive DryRun result.
        if not allowed:
            raise ValueError("EC2 recovery permission unconfirmed")
        def submit():
            response = method(**params)
            meta = response["ResponseMetadata"]
            require(meta["HTTPStatusCode"] == 200 and meta["RetryAttempts"] == 0
                    and "Error" not in response and "Errors" not in response)
            return response
        yield submit


def reserve(path, record):
    # A crash before confirmation must also inhibit automatic resubmission.
    with path.open("x", encoding="utf-8") as stream:
        json.dump(record, stream)
        stream.flush()
        os.fsync(stream.fileno())
    if os.name != "nt":
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def dispatch_once(folder, expected_lease, refresh, send, *, witness=None, creation_settled=False,
                  permitted=None, on_send=None):
    """Use an isolated per-attempt directory. Only a confirmed empty scan can close a lease."""
    lease = json.loads(json.dumps(expected_lease))
    require(isinstance(witness, WitnessPair) and creation_settled is True and read_lease(folder) == lease)
    journal = folder / "journal.json"
    prior = json.loads(journal.read_bytes())
    action = prior["decision"]["action"]
    if action not in ("Terminate", "DeleteDisk"):
        return "inspect"
    if permitted and not permitted(prior):
        return "inspect"
    marker = folder / (action + ".intent")
    if marker.exists():
        return "reconcile"
    sdk = isinstance(send, Ec2Recovery)
    if sdk:
        require(send.bound == head(lease, "bound"))
        first, second = witness.inspect(lease)
        allowed = ("bound",) if action == "Terminate" else ("bound", "Terminate")
        if first != second or first not in allowed:
            return "reconcile"
    else:
        require(callable(send))
    expires = monotonic() + 30
    scan = incomplete(lease)
    supplied = refresh()
    require(isinstance(supplied, (tuple, list)))
    credentials = tuple(supplied)
    require(monotonic() < expires)
    gone, resources = inventory(lease, credentials, expires, verify_bindings=True)
    scan.update(complete=True, creationSettled=True, instanceGone=gone, resources=resources)
    result = subprocess.run(["dotnet", DLL, "recheck", folder], input=json.dumps(scan),
                            text=True, capture_output=True, timeout=5)
    if result.returncode == 5:
        return "inspect"
    result.check_returncode()
    decision = json.loads(result.stdout)
    vm = action == "Terminate"
    target = lease["instanceId" if vm else "rootDiskId"]
    require(decision == {"action": action, "target": target})
    record = dict(attempt=lease["plan"]["key"]["id"], account=lease["account"],
                  region=lease["plan"]["key"]["scope"]["region"], target=target,
                  action=action, observed=scan["at"], decided=prior["at"])

    def current():
        return ((permitted is None or permitted(prior)) and same_decision(journal, prior)
                and read_lease(folder) == lease and monotonic() < expires
                and 0 <= (datetime.now(timezone.utc) - datetime.fromisoformat(prior["at"])).total_seconds() < 30)

    if sdk and not current():
        return "inspect"
    with _prepare(send, credentials, record["region"], action, target) as submit:
        if not current():
            return "inspect"
        if sdk:
            # DryRun checks permissions, not whether the disk is still detached or the VM's attachments changed.
            observed = datetime.now(timezone.utc).isoformat()
            absent, items = inventory(lease, credentials, expires, verify_bindings=True)
            if (absent != gone or {r["id"]: r for r in items} != {r["id"]: r for r in resources}
                    or not current()):
                return "inspect"
            record["observed"] = observed
        return _commit_recovery(lease, marker, record, witness, current, submit, on_send)


def _commit_recovery(lease, marker, record, witness, current, submit, on_send):
    action = record["action"]
    # A restored copy may predate every local marker. Only a new external receipt authorizes a send.
    try:
        if witness.claim(lease, action) is not True:
            return "reconcile"
    except Exception:
        return "reconcile"
    try:
        reserve(marker, record)
    except FileExistsError:
        return "reconcile"
    if not current():
        reserve(marker.with_suffix(".unsent"), record)
        return "reconcile"
    try:
        if on_send is not None:
            on_send()
        response = submit()
        if action == "Terminate":
            change, = response["TerminatingInstances"]
            require(change["InstanceId"] == record["target"]
                    and change["CurrentState"]["Name"] in ("shutting-down", "terminated"))
        else:
            require(response["ResponseMetadata"]["HTTPStatusCode"] == 200)
    except Exception:
        return "reconcile"
    reserve(marker.with_suffix(".ack"), record)
    return "accepted"


def same_decision(journal, prior):
    # Delivery receipts change while the same decision is still being processed.
    current = json.loads(journal.read_bytes())
    return all(current.get(k) == prior[k] for k in ("at", "lease", "decision", "inventoryBaseline"))


def normalized_lease(value):
    result = json.loads(json.dumps(value))
    result.setdefault("rejected", False)
    for obj, name in ((result, "submitted"), (result["plan"], "quoteExpires"), (result["plan"], "deadline")):
        stamp = datetime.fromisoformat(obj[name])
        require(stamp.tzinfo is not None)
        obj[name] = stamp
    return result


def signal_path(folder, key, action, outcome):
    kind = {"Terminate":"vm", "DeleteDisk":"disk"}[action]
    return folder / f"reclaim-{UUID(key['id']).hex}-{UUID(key['run']).hex}-{kind}-{outcome}.alert"


def signal(folder, key, action, outcome):
    try:
        reserve(signal_path(folder, key, action, outcome), {})
    except FileExistsError:
        pass


def check_receipt(folder, key, action):
    marker = folder / (action + ".intent")
    if not marker.exists():
        return False
    if not marker.with_suffix(".ack").exists():
        outcome = "held" if marker.with_suffix(".unsent").exists() else "unknown"
        signal(folder, key, action, outcome)
    return True


def monitor_dispatch(folder, lease, prior, refresh, send, witness, permitted):
    action = prior["decision"]["action"]
    if action not in ("Terminate", "DeleteDisk"):
        return
    key = lease["plan"]["key"]
    if check_receipt(folder, key, action):
        return
    entered = False

    def entered_send():
        nonlocal entered
        entered = True

    try:
        outcome = dispatch_once(folder, lease, refresh, send, witness=witness,
                                creation_settled=True, permitted=permitted, on_send=entered_send)
    except Exception:
        # SDK errors may contain private endpoint or credential details.
        outcome = "reconcile"
    if outcome == "accepted":
        return
    if entered:
        signal(folder, key, action, "unknown")
    elif outcome == "reconcile" or permitted(prior):
        signal(folder, key, action, "held")


def run_dispatch(folder, expected_lease, refresh, send, stop, *, witness=None, creation_settled=False):
    """Consume new supervisor pulses alongside run_inventory. Never subscribe to old decisions."""
    lease = json.loads(json.dumps(expected_lease))
    key = lease["plan"]["key"]
    expected = normalized_lease(lease)
    require(isinstance(witness, WitnessPair) and creation_settled is True and read_lease(folder) == lease)
    journal, pulse = folder / "journal.json", folder / "pulse.json"
    with writer(folder, "reclaim.lock"):
        started = datetime.now(timezone.utc)
        previous = None
        for action in ("Terminate", "DeleteDisk"):
            check_receipt(folder, key, action)
        while not stop.is_set():
            require(read_lease(folder) == lease)
            try:
                beat = json.loads(pulse.read_bytes())
                prior = json.loads(journal.read_bytes())
            except FileNotFoundError:
                stop.wait(.5)
                continue
            require(beat["attempt"] == key["id"] and beat["run"] == key["run"]
                    and normalized_lease(prior["lease"]) == expected)
            at = datetime.fromisoformat(prior["at"])
            reported = datetime.fromisoformat(beat["at"])
            now = datetime.now(timezone.utc)
            if beat["closed"] is True:
                require(prior["decision"]["action"] == "Closed" and at <= reported <= now
                        and (now-reported).total_seconds() < 60)
                return "closed"
            require(beat["closed"] is False)
            if (started <= at <= reported <= now and (now-at).total_seconds() < 30
                    and (previous is None or at > previous)):
                previous = at
                def permitted(candidate):
                    return (not stop.is_set() and candidate["at"] == prior["at"]
                            and candidate["decision"] == prior["decision"]
                            and json.loads(pulse.read_bytes()) == beat)
                monitor_dispatch(folder, lease, prior, refresh, send, witness, permitted)
            stop.wait(.5)
        return "stopped"
