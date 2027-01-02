"""Compare a pinned DG52 plan with a normalized local snapshot. No Azure client or launch path."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import UUID

import azure_isolation_policy as policy
from azure_isolation_policy import Hold, exact, require, timestamp
import azure_isolation_arm as arm
import azure_isolation_compute as compute_arm


MAX_AGE = timedelta(minutes=15)
MAX_HEARTBEAT = timedelta(seconds=60)
RECOVERY_LIMIT = timedelta(minutes=30)
EMPTY_OBSERVATION_GAP = timedelta(seconds=30)
FIXTURE_PREFIX = "00000000-0000-0000-0000-"
HEX = re.compile("[0-9a-f]{64}")


def unique(pairs):
    require(len(pairs) == len(dict(pairs)), "duplicate-key")
    return dict(pairs)


def invalid(_):
    raise Hold("number")


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def local_info(path):
    require(not str(path).replace("\\", "/").startswith("//"), "local-file")
    path = Path(os.path.abspath(path))
    if os.name == "nt":
        import ctypes
        require(re.fullmatch(r"[a-zA-Z]:\\", path.anchor) and
                ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 3 and ":" not in str(path)[2:], "local-file")
    for node in [*reversed(path.parents), path]:
        info = node.lstat()
        require(not stat.S_ISLNK(info.st_mode) and
                not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT, "local-file")
    return path, info


def read_pinned(path, digest, limit):
    require(isinstance(digest, str) and HEX.fullmatch(digest), "digest")
    path, info = local_info(path)
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= limit, "local-file")
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    require(len(raw) == info.st_size and sha256(raw).hexdigest() == digest, "digest")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique, parse_constant=invalid, parse_float=invalid)


def match(data, target, stage):
    # Python treats True as equal to 1, which would turn a numeric status into permission.
    require(canonical(data) == canonical(target), stage)


def identifier(value, mode):
    require(isinstance(value, str) and UUID(value).int and str(UUID(value)) == value and
            (mode == "synthetic") == value.startswith(FIXTURE_PREFIX), "identity")
    return value


def plan_check(plan, mode):
    keys = {"schema", "source", "tenant", "subscription", "attempt", "storageAccount", "family", "kit",
            "collectorIPv4", "principals", "controlResources"}
    if isinstance(plan, dict) and "window" in plan:
        keys.update(("window", "automationAccounts", "guestClientId"))
    exact(plan, keys, "plan")
    require(mode in ("synthetic", "readback") and plan["schema"] == "dg52-plan-v1" and plan["source"] == mode, "source")
    exact(plan["principals"], policy.SUBJECTS, "principals")
    ids = [plan["tenant"], plan["subscription"], plan["attempt"], *plan["principals"].values()]
    if "window" in plan:
        ids.append(plan["guestClientId"])
    require(len({identifier(i, mode) for i in ids}) == len(ids), "principal-overlap")
    require(re.fullmatch("[a-z0-9]{3,24}", plan["storageAccount"]) and
            re.fullmatch("standardd[a-z0-9_]{1,28}v7family", plan["family"]), "plan")
    exact(plan["kit"], ("Artifact", "Symbols", "Recipe"), "kit")
    require(all(HEX.fullmatch(v) and int(v, 16) for v in plan["kit"].values()) and
            len(set(plan["kit"].values())) == 3, "kit")
    if mode == "readback":
        require(plan["storageAccount"] != "exampledg52only" and
                all(len(set(v)) > 1 for v in plan["kit"].values()), "example-placeholder")
    ip = IPv4Address(plan["collectorIPv4"])
    require(str(ip) == plan["collectorIPv4"] and
            (str(ip) == "192.0.2.52" if mode == "synthetic" else
             ip.is_global and not ip.is_multicast and not ip.is_reserved), "collector")
    control = plan["controlResources"]
    prefix = policy.paths(plan)["control"] + "/providers/"
    require(isinstance(control, list) and 0 < len(control) <= 64 and
            all(isinstance(item, str) and item.startswith(prefix) and
                re.fullmatch(r"Microsoft\.(?:Automation/automationAccounts|ManagedIdentity/userAssignedIdentities|"
                             r"Storage/storageAccounts)/[a-zA-Z0-9_-]{1,64}", item[len(prefix):])
                for item in control), "control")
    require(len({s.lower() for s in [*control, policy.paths(plan)["guest"]]}) == len(control)+1, "control")
    if "window" in plan:
        accounts = plan["automationAccounts"]
        exact(accounts, ("primary", "standby", "reaper"), "automation-plan")
        automation = [s for s in control if s.startswith(prefix + "Microsoft.Automation/automationAccounts/")]
        require(len(automation) == len(accounts) and all(isinstance(i, str) for i in accounts.values()) and
                set(automation) == set(accounts.values()), "automation-plan")


def sections(plan, snapshot, mode, now, plan_digest):
    exact(snapshot, ("schema", "source", "planDigest", "startedAt", "finishedAt", "sections"), "snapshot")
    require(snapshot["schema"] == "dg52-snapshot-v1" and snapshot["source"] == mode, "source")
    require(snapshot["planDigest"] == plan_digest, "plan-mismatch")
    first, last = timestamp(snapshot["startedAt"]), timestamp(snapshot["finishedAt"])
    require(first <= last <= now and now-first <= MAX_AGE, "stale")
    rows = snapshot["sections"]
    exact(rows, policy.SECTIONS, "incomplete")
    values = {}
    for name, entry in rows.items():
        exact(entry, ("tenant", "subscription", "attempt", "complete", "pages", "nextLink", "errors",
                      "observedAt", "value"), "incomplete")
        require(all(entry[k] == plan[k] for k in ("tenant", "subscription", "attempt")), "mixed-scope")
        require(entry["complete"] is True and entry["nextLink"] is None and entry["errors"] == [] and
                type(entry["pages"]) is int and entry["pages"] >= 1, "incomplete-" + name)
        require(first <= timestamp(entry["observedAt"]) <= last, "time-" + name)
        values[name] = entry["value"]
    return values, last


def check_platform(plan, data):
    exact(data, ("machine", "quota", "osGiB"), "compute")
    match(data["machine"], policy.platform(plan), "platform")
    require(type(data["osGiB"]) is int and 0 < data["osGiB"] <= 128, "os-disk")
    rows = data["quota"]
    require(isinstance(rows, list) and len(rows) == 2 and
            {r["name"] for r in rows} == {"cores", plan["family"]}, "quota-family")
    for row in rows:
        exact(row, ("name", "unit", "currentValue", "limit"), "quota")
        require(row["unit"] == "Count" and type(row["currentValue"]) is int and row["currentValue"] == 0 and
                type(row["limit"]) is int and 2 <= row["limit"] <= 2_147_483_647, "quota")


def arm_roles(plan, data):
    """Resolve the Azure REST role and assignment properties without trusting display names."""
    exact(data, ("coverage", "blockers", "roleDefinitions", "roleAssignments"), "authorization")
    definitions, assignments, scopes = [], [], {}
    root = policy.paths(plan)["subscription"].lower()
    for kind in ("roleDefinitions", "roleAssignments"):
        page = data[kind]
        require(isinstance(page, dict) and set(page) <= {"value", "nextLink"} and page.get("nextLink") is None
                and isinstance(page.get("value"), list), "role-pages")
        for row in page["value"]:
            rid, name, props = row["id"].lower(), row["name"], row["properties"]
            expected_type = "Microsoft.Authorization/" + kind
            suffix = "/providers/" + expected_type.lower() + "/" + identifier(name, plan["source"])
            require(row["type"].lower() == expected_type.lower() and rid.endswith(suffix) and
                    rid.isascii() and isinstance(props, dict), "role-id")
            if kind == "roleDefinitions":
                allowed = props["assignableScopes"]
                require(rid in (root+suffix, suffix) and rid not in scopes and props["type"] == "CustomRole" and
                        isinstance(allowed, list) and allowed and all(x.isascii() and (x.lower() == root or
                        x.lower().startswith(root + "/resourcegroups/")) for x in allowed), "role-source")
                scopes[rid] = [x.lower() for x in allowed]
                definitions.append(dict(id=name, permissions=props["permissions"]))
            else:
                scope, role = props["scope"].lower(), props["roleDefinitionId"].lower()
                require(rid == scope + suffix and role in scopes and
                        any(scope == p or scope.startswith(p + "/") for p in scopes[role]) and
                        props.get("conditionVersion") is None and props.get("delegatedManagedIdentityResourceId") is None,
                        "assignment-source")
                assignments.append(dict(assignmentId=name, principalId=props["principalId"],
                                        principalType=props["principalType"],
                                        scope=scope, via="direct", roleDefinitionId=role.rsplit("/", 1)[1],
                                        condition=props.get("condition")))
    return dict(coverage=data["coverage"], blockers=data["blockers"], definitions=definitions, assignments=assignments)


def check_authorization(plan, data):
    if "roleAssignments" in data or "roleDefinitions" in data:
        data = arm_roles(plan, data)
    exact(data, ("coverage", "blockers", "definitions", "assignments"), "authorization")
    match(data["coverage"], dict.fromkeys(policy.REVIEW, True), "review-incomplete")
    require(data["blockers"] == [], "access-blocked")
    paths = policy.paths(plan)
    scopes = {v.lower(): k for k, v in paths.items()}
    people = {v: k for k, v in plan["principals"].items()}
    definitions, used, seen = {}, set(), set()
    for row in data["definitions"]:
        exact(row, ("id", "permissions"), "role")
        role = identifier(row["id"], plan["source"])
        require(role not in definitions and isinstance(row["permissions"], list) and len(row["permissions"]) == 1,
                "role")
        block, = row["permissions"]
        exact(block, ("actions", "notActions", "dataActions", "notDataActions"), "role")
        require(block["notActions"] == block["notDataActions"] == [] and
                all(isinstance(block[p], list) for p in ("actions", "dataActions")) and
                bool(block["actions"]) != bool(block["dataActions"]), "role")
        definitions[role] = block
    desired = {(who, scope, plane, op.lower()) for who, scope, plane, op in policy.grants()}
    assignment_ids = set()
    for row in data["assignments"]:
        exact(row, ("assignmentId", "principalId", "principalType", "scope", "roleDefinitionId", "condition", "via"),
              "assignment")
        # Distinct grants can still be conflicting versions of the same tenant-wide assignment.
        assignment_id = identifier(row["assignmentId"], plan["source"])
        require(assignment_id not in assignment_ids, "duplicate-assignment")
        assignment_ids.add(assignment_id)
        actor = people.get(row["principalId"])
        require(isinstance(row["scope"], str) and row["scope"].isascii(), "assignment")
        scope = scopes.get(row["scope"].lower())
        role = row["roleDefinitionId"]
        require(actor and scope and role in definitions and row["via"] == "direct" and row["condition"] is None and
                row["principalType"] == ("User" if actor == "collector" else "ServicePrincipal"), "assignment")
        used.add(role)
        for plane in ("actions", "dataActions"):
            for value in definitions[role][plane]:
                require(isinstance(value, str) and value.isascii() and "*" not in value, "operation")
                grant = (actor, scope, plane, value.lower())
                require(grant in desired, "excess-" + actor)
                require(grant not in seen, "duplicate-grant")
                seen.add(grant)
    require(used == set(definitions), "unbound-role")
    require(seen == desired, "missing-grant")
    return len(seen)


def check_window(plan, data, snapshot_start, now):
    # Reserving the network already consumes recovery time. A later VM submission cannot restart this clock.
    fixed = plan["window"]
    exact(fixed, {"start", "deadline"}, "window")
    start, deadline = timestamp(fixed["start"]), timestamp(fixed["deadline"])
    record = data["window"]
    exact(record, {"firstTemporaryRequestAt", "acknowledgements"}, "window")
    first = timestamp(record["firstTemporaryRequestAt"])
    require(deadline == start + RECOVERY_LIMIT and start <= first <= snapshot_start and now < deadline, "window")
    # Even if the first empty inventory were available immediately, the second must precede the deadline.
    require(now + EMPTY_OBSERVATION_GAP < deadline, "window-no-room")
    acks = record["acknowledgements"]
    exact(acks, {"primary", "standby", "reaper"}, "window-owners")
    jobs = set()
    for name, ack in acks.items():
        exact(ack, {"principalId", "attempt", "epoch", "start", "deadline", "acceptedAt", "jobId"}, "window-owner")
        jobs.add(identifier(ack["jobId"], plan["source"]))
        require(ack["principalId"] == plan["principals"][name] and ack["attempt"] == plan["attempt"] and
                type(ack["epoch"]) is int and ack["epoch"] == data["epoch"] and
                ack["start"] == fixed["start"] and ack["deadline"] == fixed["deadline"] and
                start <= timestamp(ack["acceptedAt"]) <= first, "window-" + name)
        if name in data["observers"]:
            require(timestamp(ack["acceptedAt"]) <= timestamp(data["observers"][name]["heartbeat"]),
                    "heartbeat-before-ready")
    require(len(jobs) == len(acks), "duplicate-job")


def check_monitors(plan, data, observed, finished):
    keys = {"active", "epoch", "ready", "pending", "fenced", "executor", "observers"}
    if "window" in plan:
        keys.update(("window", "automation"))
    exact(data, keys, "monitor")
    ids = plan["principals"]
    require(data["active"] == ids["primary"] and data["executor"] == ids["reaper"] and
            type(data["epoch"]) is int and data["epoch"] > 0 and data["fenced"] is True and
            data["pending"] == [] and data["ready"] is True, "ownership")
    observers = data["observers"]
    exact(observers, ("primary", "standby"), "monitor")
    for name, actor in observers.items():
        exact(actor, ("id", "state", "heartbeat", "attempt", "epoch", "guestDependent", "pcDependent"), "monitor")
        require(actor["id"] == ids[name] and actor["attempt"] == plan["attempt"] and
                type(actor["epoch"]) is int and actor["epoch"] == data["epoch"] and
                actor["guestDependent"] is False and actor["pcDependent"] is False and
                actor["state"] == ("active" if name == "primary" else "blocked"), "observer")
        require(finished-MAX_HEARTBEAT <= timestamp(actor["heartbeat"]) <= observed, "heartbeat")


def inspect(plan, snapshot, mode, now, *, plan_digest=None, require_arm=False):
    plan_check(plan, mode)
    data, end = sections(plan, snapshot, mode, now, plan_digest or sha256(canonical(plan)).hexdigest())
    compute, inventory, network, storage = (data[k] for k in ("compute", "inventory", "network", "storage"))
    sources = (compute, inventory, network, storage)
    direct = require_arm or "window" in plan or any("arm" in s for s in sources)
    if direct:
        require("window" in plan and all("arm" in s for s in sources) and
                "roleAssignments" in data["authorization"] and "roleDefinitions" in data["authorization"],
                "arm-incomplete")
    registered = ["Microsoft.Compute", "Microsoft.Network", "Microsoft.Storage",
                  "Microsoft.ManagedIdentity", "Microsoft.Insights"]
    if direct:
        registered.append("Microsoft.Automation")
    match(data["subscription"], dict(name="demiglace-trial", tag="dg52-synthetic-only",
                                     state="Enabled", cloud="AzureCloud", region=policy.REGION,
                                     registered=registered), "subscription")
    if direct:
        compute_arm.check(plan, compute)
        compute = {k: v for k, v in compute.items() if k != "arm"}
        try:
            arm.guest(plan, inventory["arm"])
        except (KeyError, TypeError, AttributeError) as exc:
            raise Hold("guest-response") from exc
        inventory = {k: v for k, v in inventory.items() if k != "arm"}
        try:
            network = arm.network(plan, network)
        except (KeyError, TypeError, AttributeError) as exc:
            raise Hold("network-response") from exc
        try:
            storage = arm.storage(plan, storage)
        except (KeyError, TypeError, AttributeError) as exc:
            raise Hold("storage-response") from exc
    check_platform(plan, compute)
    match(inventory, policy.inventory(plan), "inventory")
    grants = check_authorization(plan, data["authorization"])
    match(network, policy.isolation(plan), "network")
    match(storage, policy.storage(plan), "storage")
    observed = timestamp(snapshot["sections"]["monitors"]["observedAt"])
    check_monitors(plan, data["monitors"], observed, end)
    if direct:
        check_window(plan, data["monitors"], timestamp(snapshot["startedAt"]), now)
        try:
            arm.automation(plan, data["monitors"]["automation"], data["monitors"]["window"]["acknowledgements"])
        except (KeyError, TypeError, AttributeError) as exc:
            raise Hold("automation-response") from exc
    return grants


def check_files(plan_path, plan_pin, snapshot_path, snapshot_pin, mode, *, require_arm=False):
    plan = read_pinned(plan_path, plan_pin, 32_768)
    snapshot = read_pinned(snapshot_path, snapshot_pin, 1_048_576)
    now = datetime.now(timezone.utc) if mode == "readback" else timestamp(snapshot["finishedAt"])
    return inspect(plan, snapshot, mode, now, plan_digest=plan_pin, require_arm=require_arm)


def main(args):
    # Echoing an argument, path, API diagnostic or JSON fragment can disclose a tenant or credential.
    if args in (["-h"], ["--help"]):
        print("Usage: azure_isolation.py [--require-arm] (--sample|--readback) PLAN PLAN_SHA256 SNAPSHOT SNAPSHOT_SHA256")
        return 0
    try:
        require_arm = args[:1] == ["--require-arm"]
        if require_arm:
            args = args[1:]
        require(len(args) == 5 and args[0] in ("--sample", "--readback"), "arguments")
        mode = "synthetic" if args[0] == "--sample" else "readback"
        count = check_files(*args[1:], mode, require_arm=require_arm)
    except (Hold, OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        label = str(exc) if isinstance(exc, Hold) else "invalid-input"
        print(f"HOLD DG52 ISOLATION {label} | NO LAUNCH")
        return 2
    label = "SYNTHETIC" if mode == "synthetic" else "READBACK"
    source = " | ARM" if require_arm else ""
    print(f"MATCH DG52 ISOLATION {label}{source} | {count} scoped operations | NO LAUNCH | LIVE UNVERIFIED")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
