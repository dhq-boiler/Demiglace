"""Compare local, independently pinned DG52 plan and pre-VM evidence. Never contact a service."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import re
import sys
from uuid import UUID

import azure_isolation as audit
from azure_isolation_policy import Hold, exact, paths, require, timestamp, valid_receipt_digest
import dg52_ledger_policy as gate


def digest(value):
    return sha256(audit.canonical(value)).hexdigest()


def config_check(base, cfg, mode):
    exact(cfg, ("site", "host", "account", "identity", "audience", "enterprise", "clients",
                "roleIds", "deploymentDigest"), "config")
    for mapping in ("clients", "roleIds"):
        exact(cfg[mapping], gate.ROLES, "config")
    ids = [base["tenant"], base["subscription"], base["attempt"], base["guestClientId"],
           *base["principals"].values(), cfg["identity"], cfg["audience"], cfg["enterprise"],
           *cfg["clients"].values(), *cfg["roleIds"].values()]
    require(len({audit.identifier(i, mode) for i in ids}) == len(ids), "identity-overlap")
    require(re.fullmatch("[a-z0-9]{3,24}", cfg["account"]) and cfg["account"] != base["storageAccount"],
            "ledger-account")
    require(re.fullmatch("[a-z][a-z0-9-]{1,45}[a-z0-9]", cfg["site"]) and
            re.fullmatch(re.escape(cfg["site"]) + r"(?:-[a-z0-9]{1,16}\.japaneast-[0-9]{2})?"
                         r"\.azurewebsites\.net", cfg["host"]), "api-host")
    require(valid_receipt_digest(cfg["deploymentDigest"]), "deployment")
    if mode == "readback":
        require(cfg["account"] != "exampledg52ledger" and cfg["site"] != "example-dg52-ledger" and
                len(set(cfg["deploymentDigest"])) > 1, "example-placeholder")
    return set(ids)


def remove_grant(base, cfg, resources, auth):
    # Check the whole ARM set before separating the extra role. Filtering by subject first would hide excess grants.
    parsed = audit.arm_roles(base, auth)
    for group, key in (("assignments", "assignmentId"), ("definitions", "id")):
        values = [row[key] for row in parsed[group]]
        require(len(set(values)) == len(values), "duplicate-role")
    extra = audit.arm.single([a for a in parsed["assignments"] if a["principalId"] == cfg["identity"]],
                             "ledger-assignment")
    require(extra["principalType"] == "ServicePrincipal" and extra["condition"] is None and
            extra["scope"] == resources["table"].lower(), "table-scope")
    assignment = extra["assignmentId"]
    role = extra["roleDefinitionId"]
    # An omitted field in an exported projection is not evidence that conditions were reviewed.
    raw = audit.arm.single([r for r in auth["roleAssignments"]["value"] if r["name"] == assignment],
                           "ledger-assignment")
    require("condition" in raw["properties"], "condition-unchecked")
    definition = audit.arm.single([d for d in auth["roleDefinitions"]["value"] if d["name"] == role],
                                  "ledger-role")
    props = definition["properties"]
    require(props["assignableScopes"] == [paths(base)["control"]], "ledger-role-scope")
    permissions = audit.arm.single(props["permissions"], "ledger-role")
    require(type(permissions["dataActions"]) is list and sorted(permissions["dataActions"]) == sorted(gate.DATA),
            "table-permissions")
    audit.match(permissions, dict(actions=[], notActions=[], dataActions=permissions["dataActions"],
                                  notDataActions=[]), "table-permissions")
    for group, name in (("roleDefinitions", role), ("roleAssignments", assignment)):
        page = auth[group]
        page["value"] = [r for r in page["value"] if r["name"] != name]


def check_base(plan, snapshot, mode, now, plan_digest):
    base, cfg = plan["isolation"], plan["ledger"]
    audit.plan_check(base, mode)
    require("window" in base and set(base["controlResources"]) == set(base["automationAccounts"].values()),
            "base-plan")
    identities = config_check(base, cfg, mode)
    resources = gate.layout(base, cfg)
    # v1 must still reject additional grants in its own right. Give it only a verified projection of v2.
    old = deepcopy(snapshot["isolation"])
    sections = old["sections"]
    inventory = sections["inventory"]["value"]
    protected = inventory["protected"]
    original = audit.policy.inventory(base)["protected"]
    require(isinstance(protected, list) and all(type(rid) is str for rid in protected)
            and sorted(protected) == sorted(original + gate.protected(resources)), "protected")
    inventory["protected"] = original
    registered = sections["subscription"]["value"]["registered"]
    require(isinstance(registered, list) and registered.count("Microsoft.Web") == 1, "web-registration")
    registered.remove("Microsoft.Web")
    remove_grant(base, cfg, resources, sections["authorization"]["value"])
    count = audit.inspect(base, old, mode, now, plan_digest=plan_digest, require_arm=True)
    require(count == 68, "base-contract")
    monitors = sections["monitors"]["value"]
    jobs = monitors["window"]["acknowledgements"]
    require(monitors["epoch"] == 1 and not identities.intersection(j["jobId"] for j in jobs.values()),
            "initial-jobs")
    return resources, monitors


def page(data, label):
    exact(data, ("value", "nextLink"), label)
    require(data["nextLink"] is None and type(data["value"]) is list, label)
    return data["value"]


def keyed(items, field, label):
    result = {}
    for item in page(items, label):
        key = item[field]
        require(isinstance(key, str) and key not in result, label)
        result[key] = item
    return result


def check_directory(base, cfg, directory):
    exact(directory, ("tenant", "appId", "id", "appRoleAssignmentRequired", "signInAudience", "appRoles",
                      "appRoleAssignedTo", "clients"), "directory")
    require(directory["tenant"] == base["tenant"] and directory["appId"] == cfg["audience"] and
            directory["id"] == cfg["enterprise"] and directory["signInAudience"] == "AzureADMyOrg" and
            directory["appRoleAssignmentRequired"] is True, "directory")
    definitions = keyed(directory["appRoles"], "id", "app-roles")
    assignments = keyed(directory["appRoleAssignedTo"], "principalId", "app-assignments")
    clients = keyed(directory["clients"], "id", "clients")
    ids = {base["principals"][who] for who in gate.ROLES}
    require(set(definitions) == set(cfg["roleIds"].values()) and set(assignments) == set(clients) == ids,
            "client-set")
    for who, name in gate.ROLES.items():
        role, principal = cfg["roleIds"][who], base["principals"][who]
        audit.match(definitions[role], dict(id=role, isEnabled=True, value=name,
                    allowedMemberTypes=["Application"]), "app-role")
        audit.match(assignments[principal], dict(appRoleId=role, resourceId=cfg["enterprise"],
                    principalId=principal, principalType="ServicePrincipal"), "app-assignment")
        audit.match(clients[principal], dict(id=principal, appId=cfg["clients"][who], accountEnabled=True,
                    servicePrincipalType="Application" if who == "launcher" else "ManagedIdentity"), "client")


def check_gateway(base, cfg, p, acks, report):
    # Directory enumeration order is not stable. Keep duplicates and compare caller tuples separately.
    normalized = deepcopy(report)
    aad = normalized["auth"]["identityProviders"]["azureActiveDirectory"]
    auth = aad["validation"]["defaultAuthorizationPolicy"]
    for values in (auth["allowedApplications"], auth["allowedPrincipals"]["identities"]):
        require(isinstance(values, list) and all(type(i) is str for i in values), "api-allowlist")
        values.sort()
    audit.match(normalized, gate.gateway(base, cfg, p, acks), "gateway")


def check_state(base, cfg, p, monitors, evidence, now, observed):
    exact(evidence, ("id", "summary", "entities", "nextPartitionKey", "nextRowKey"), "table")
    primary = monitors["window"]["acknowledgements"]["primary"]
    audit.match(evidence["summary"], dict(reader=cfg["identity"], audience=base["principals"]["primary"],
                job=primary["jobId"], projection="preflight", operation="state"), "summary-route")
    require(evidence["id"] == p["table"] and evidence["nextPartitionKey"] is None and
            evidence["nextRowKey"] is None, "table")
    row = audit.arm.single(evidence["entities"], "entity-count")
    exact(row, ("PartitionKey", "RowKey", "etag", "observedAt", "state"), "entity")
    require(timestamp(row["observedAt"]) == observed, "capture-time")
    require(row["PartitionKey"] == UUID(base["attempt"]).hex and row["RowKey"] == "state" and
            gate.ETAG.fullmatch(row["etag"]), "entity")
    beats = {k: v["heartbeat"] for k, v in monitors["observers"].items()}
    for beat in beats.values():
        require(timestamp(beat) <= observed and
                now < timestamp(beat) + audit.MAX_HEARTBEAT, "lease")
    expected = dict(tenant=base["tenant"], subscription=base["subscription"], attempt=base["attempt"],
                    kitDigest=digest(base["kit"]), window=monitors["window"], heartbeats=beats,
                    owner=base["principals"]["primary"], epoch=1, serial=0, submitted=False, pending=None,
                    proposal=None, receipt=None, history=[], observations=[], closed=False)
    audit.match(row["state"], expected, "initial-state")


def _inspect(plan, snapshot, mode, now, plan_digest):
    exact(plan, ("schema", "isolation", "ledger"), "plan")
    exact(snapshot, ("schema", "isolation", "ledger"), "snapshot")
    require(plan["schema"] == "dg52-access-plan-v1" and snapshot["schema"] == "dg52-access-snapshot-v1",
            "schema")
    pin = plan_digest or digest(plan)
    p, monitors = check_base(plan, snapshot, mode, now, pin)
    cfg, base, section = plan["ledger"], plan["isolation"], snapshot["ledger"]
    exact(section, ("planDigest", "source", "tenant", "subscription", "attempt", "observedAt", "coverage",
                    "blockers", "directory", "gateway", "network", "storage", "table", "jobs"), "evidence")
    require(section["planDigest"] == pin and section["source"] == mode and
            all(section[k] == base[k] for k in ("tenant", "subscription", "attempt")), "scope")
    observed = timestamp(section["observedAt"])
    require(timestamp(snapshot["isolation"]["startedAt"]) <= observed <=
            timestamp(snapshot["isolation"]["finishedAt"]), "capture-time")
    audit.match(section["coverage"], dict.fromkeys(gate.REVIEW, True), "coverage")
    require(section["blockers"] == [], "conflicts")
    check_directory(base, cfg, section["directory"])
    acks = monitors["window"]["acknowledgements"]
    check_gateway(base, cfg, p, acks, section["gateway"])
    audit.match(section["network"], gate.network(p, cfg), "network")
    audit.match(section["storage"], gate.storage(p), "storage")
    audit.match(section["jobs"], {who: dict(account=account, jobId=acks[who]["jobId"],
                principal=base["principals"][who], endpoint="https://" + cfg["host"], audience=cfg["audience"],
                automationPrivateEndpoints=[], webhooks=[], alternateJobs=[], credential="system-assigned")
                for who, account in base["automationAccounts"].items()}, "job-route")
    check_state(base, cfg, p, monitors, section["table"], now, observed)


def inspect(plan, snapshot, mode, now, *, plan_digest=None):
    try:
        _inspect(plan, snapshot, mode, now, plan_digest)
    except Hold:
        raise
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError, ValueError, RecursionError):
        raise Hold("incomplete-evidence") from None


def main(args):
    if args in (["--help"], ["-h"]):
        print("Usage: dg52_ledger_access.py (--sample|--readback) PLAN PLAN_SHA256 SNAPSHOT SNAPSHOT_SHA256")
        return 0
    try:
        require(len(args) == 5 and args[0] in ("--sample", "--readback"), "arguments")
        mode = "synthetic" if args[0] == "--sample" else "readback"
        plan = audit.read_pinned(args[1], args[2], 65_536)
        snapshot = audit.read_pinned(args[3], args[4], 1_048_576)
        now = (datetime.now(timezone.utc) if mode == "readback"
               else timestamp(snapshot["isolation"]["finishedAt"]))
        inspect(plan, snapshot, mode, now, plan_digest=args[2])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError, IndexError) as exc:
        # Never echo a path, a supplied ID or an exception from input decoding.
        label = str(exc) if isinstance(exc, Hold) else "invalid-input"
        print(f"HOLD DG52 LEDGER {label} | NO LAUNCH")
        return 2
    print(f"MATCH DG52 LEDGER {mode.upper()} | 68 base + 2 table operations | NO LAUNCH | LIVE UNVERIFIED")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
