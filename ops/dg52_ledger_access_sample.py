"""New fictional, non-deployable inputs for the DG52 ledger access check."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from uuid import UUID

from azure_isolation import local_info
from azure_isolation_policy import paths
from azure_isolation_sample import fixture_id, sample as isolation_sample
from dg52_ledger_access import digest
import dg52_ledger_policy as gate


def config():
    return dict(account="exampledg52ledger", site="example-dg52-ledger", host="example-dg52-ledger.azurewebsites.net",
                identity=fixture_id(501), audience=fixture_id(502), enterprise=fixture_id(503),
                clients={k: fixture_id(i) for i, k in enumerate(gate.ROLES, 510)},
                roleIds={k: fixture_id(i) for i, k in enumerate(gate.ROLES, 520)}, deploymentDigest="d"*64)


def directory(base, cfg):
    roles, edges, identities = [], [], []
    for who, value in gate.ROLES.items():
        principal = base["principals"][who]
        role = cfg["roleIds"][who]
        roles.append(dict(id=role, isEnabled=True, value=value, allowedMemberTypes=["Application"]))
        edges.append(dict(appRoleId=role, resourceId=cfg["enterprise"], principalId=principal,
                          principalType="ServicePrincipal"))
        identities.append(dict(id=principal, appId=cfg["clients"][who], accountEnabled=True,
                               servicePrincipalType="Application" if who == "launcher" else "ManagedIdentity"))
    return dict(tenant=base["tenant"], id=cfg["enterprise"], appId=cfg["audience"], signInAudience="AzureADMyOrg",
                appRoleAssignmentRequired=True, appRoles=dict(value=roles, nextLink=None),
                appRoleAssignedTo=dict(value=edges, nextLink=None), clients=dict(value=identities, nextLink=None))


def add_role(base, cfg, p, auth):
    role, assignment = fixture_id(530), fixture_id(531)
    r = paths(base)["subscription"] + "/providers/Microsoft.Authorization/roleDefinitions/" + role
    a = p["table"] + "/providers/Microsoft.Authorization/roleAssignments/" + assignment
    auth["roleDefinitions"]["value"].append(dict(id=r, name=role, type="Microsoft.Authorization/roleDefinitions",
        properties=dict(type="CustomRole", assignableScopes=[paths(base)["control"]],
                        permissions=[dict(actions=[], notActions=[], dataActions=list(gate.DATA), notDataActions=[])])))
    auth["roleAssignments"]["value"].append(dict(id=a, name=assignment, type="Microsoft.Authorization/roleAssignments",
        properties=dict(scope=p["table"], roleDefinitionId=r, principalId=cfg["identity"],
                        principalType="ServicePrincipal", condition=None)))


def sample():
    base, old = isolation_sample(with_arm=True)
    cfg = config()
    plan = dict(schema="dg52-access-plan-v1", isolation=base, ledger=cfg)
    old["planDigest"] = digest(plan)
    p = gate.layout(base, cfg)
    sections = old["sections"]
    sections["inventory"]["value"]["protected"].extend(gate.protected(p))
    sections["subscription"]["value"]["registered"].append("Microsoft.Web")
    add_role(base, cfg, p, sections["authorization"]["value"])
    monitors = sections["monitors"]["value"]
    jobs = monitors["window"]["acknowledgements"]
    state = dict(tenant=base["tenant"], subscription=base["subscription"], attempt=base["attempt"],
                 kitDigest=digest(base["kit"]), window=monitors["window"],
                 heartbeats={k: v["heartbeat"] for k, v in monitors["observers"].items()},
                 owner=base["principals"]["primary"], epoch=1, serial=0, submitted=False, pending=None,
                 proposal=None, receipt=None, history=[], observations=[], closed=False)
    row = dict(PartitionKey=UUID(base["attempt"]).hex, RowKey="state", etag='W/"test-version-1"',
               observedAt=old["finishedAt"], state=state)
    summary = dict(reader=cfg["identity"], audience=base["principals"]["primary"],
                   job=jobs["primary"]["jobId"], projection="preflight", operation="state")
    table = dict(id=p["table"], summary=summary, entities=[row], nextPartitionKey=None, nextRowKey=None)
    actors = {who: dict(account=account, jobId=jobs[who]["jobId"], principal=base["principals"][who],
                        endpoint="https://" + cfg["host"], audience=cfg["audience"], automationPrivateEndpoints=[],
                        webhooks=[], alternateJobs=[], credential="system-assigned")
              for who, account in base["automationAccounts"].items()}
    extension = dict(planDigest=digest(plan), source="synthetic", tenant=base["tenant"],
                     subscription=base["subscription"], attempt=base["attempt"], observedAt=old["finishedAt"],
                     coverage=dict.fromkeys(gate.REVIEW, True), blockers=[], directory=directory(base, cfg),
                     gateway=gate.gateway(base, cfg, p, jobs), network=gate.network(p, cfg), storage=gate.storage(p),
                     table=table, jobs=actors)
    return plan, dict(schema="dg52-access-snapshot-v1", isolation=old, ledger=deepcopy(extension))


def write(folder):
    plan, snap = sample()
    parent, _ = local_info(folder.parent)
    folder = parent / folder.name
    folder.mkdir()
    for name, payload in (("plan.json", plan), ("snapshot.json", snap)):
        raw = (json.dumps(payload, indent=2) + "\n").encode("ascii")
        with (folder / name).open("xb") as output:
            output.write(raw)
        pin = sha256(raw).hexdigest()
        if name == "plan.json":
            snap["ledger"]["planDigest"] = snap["isolation"]["planDigest"] = pin
        print(name, pin)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit("Usage: dg52_ledger_access_sample.py NEW_LOCAL_FOLDER")
    try:
        write(Path(sys.argv[1]))
    except (OSError, ValueError):
        sys.exit("HOLD DG52 LEDGER sample-folder | NO LAUNCH")
