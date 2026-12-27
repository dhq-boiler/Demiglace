"""C06 recovery dispatch boundary. No default transport or credential source."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
from uuid import UUID
from time import monotonic

from aws_reclaim_witness import WitnessPair
from aws_inventory import incomplete, inventory, read_lease, require, writer

DLL = Path(__file__).resolve().parents[1]/"experiments/aws-poc/bin/Release/net10.0/AwsPoc.dll"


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


def dispatch_once(folder, expected_lease, refresh, send, *, witness=None, creation_settled=False, permitted=None):
    """Use an isolated per-attempt directory. Only a confirmed empty scan can close a lease."""
    lease = json.loads(json.dumps(expected_lease))
    require(isinstance(witness, WitnessPair) and creation_settled is True and read_lease(folder) == lease)
    journal = folder / "journal.json"
    source = journal.read_bytes()
    prior = json.loads(source)
    action = prior["decision"]["action"]
    if action not in ("Terminate", "DeleteDisk"):
        return "inspect"
    if permitted and not permitted(prior):
        return "inspect"
    marker = folder / (action + ".intent")
    if marker.exists():
        return "reconcile"
    expires = monotonic() + 30
    scan = incomplete(lease)
    credentials = refresh()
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
    command = ("terminate_instances", {"InstanceIds": [target]}) if vm else ("delete_volume", {"VolumeId": target})
    record = dict(attempt=lease["plan"]["key"]["id"], account=lease["account"],
                  region=lease["plan"]["key"]["scope"]["region"], target=target,
                  action=action, observed=scan["at"], decided=prior["at"])
    if permitted and not permitted(prior):
        return "inspect"
    if not same_decision(journal, prior) or read_lease(folder) != lease:
        return "inspect"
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
    if ((permitted and not permitted(prior)) or not same_decision(journal, prior)
            or read_lease(folder) != lease or monotonic() >= expires
            or not 0 <= (datetime.now(timezone.utc)-datetime.fromisoformat(prior["at"])).total_seconds() < 30):
        reserve(marker.with_suffix(".unsent"), record)
        return "reconcile"
    try:
        response = send(credentials, record["region"], *command)
        if vm:
            change, = response["TerminatingInstances"]
            require(change["InstanceId"] == target and change["CurrentState"]["Name"] in ("shutting-down", "terminated"))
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

    def tracked_send(*args):
        nonlocal entered
        entered = True
        return send(*args)

    try:
        outcome = dispatch_once(folder, lease, refresh, tracked_send, witness=witness,
                                creation_settled=True, permitted=permitted)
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
