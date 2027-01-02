"""Write a new, intentionally fictional DG52 input pair for offline rehearsals."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

import azure_isolation as audit
import azure_isolation_compute as compute_arm
import azure_isolation_policy as policy


def fixture_id(i):
    return audit.FIXTURE_PREFIX + f"{i:012d}"


def roles(plan):
    by_scope = {}
    for actor, target, plane, operation in policy.grants():
        entry = by_scope.setdefault((actor, target), dict(actions=[], notActions=[], dataActions=[], notDataActions=[]))
        entry[plane].append(operation)
    definitions, assignments = [], []
    for i, ((actor, target), permissions) in enumerate(by_scope.items(), 100):
        definitions.append(dict(id=fixture_id(i), permissions=[permissions]))
        assignments.append(dict(assignmentId=fixture_id(300+i), principalId=plan["principals"][actor],
                                scope=policy.paths(plan)[target],
                                principalType="User" if actor == "collector" else "ServicePrincipal",
                                roleDefinitionId=fixture_id(i), condition=None, via="direct"))
    return dict(coverage=dict.fromkeys(policy.REVIEW, True), blockers=[],
                definitions=definitions, assignments=assignments)



def as_arm(plan, normalized):
    root = policy.paths(plan)["subscription"]
    base = root + "/providers/Microsoft.Authorization/roleDefinitions/"
    definitions, assignments = [], []
    for row in normalized["definitions"]:
        definitions.append(dict(name=row["id"], type="Microsoft.Authorization/roleDefinitions", id=base + row["id"],
                                properties=dict(permissions=row["permissions"], type="CustomRole",
                                                assignableScopes=[root])))
    for row in normalized["assignments"]:
        name = row["assignmentId"]
        props = {k: row[k] for k in ("scope", "principalId", "principalType", "condition")}
        props["roleDefinitionId"] = base + row["roleDefinitionId"]
        assignments.append(dict(name=name, type="Microsoft.Authorization/roleAssignments",
                                id=row["scope"] + "/providers/Microsoft.Authorization/roleAssignments/" + name,
                                properties=props))
    return dict(coverage=normalized["coverage"], blockers=normalized["blockers"], roleDefinitions=dict(value=definitions),
                roleAssignments=dict(value=assignments, nextLink=None))


def net_resource(rid, kind, props, *, regional=False):
    row = dict(id=rid, name=rid.split("/")[-1], type="Microsoft.Network/" + kind,
               properties=dict(provisioningState="Succeeded", **props))
    if regional:
        row["location"] = "japaneast"
    return row


def arm_network(plan):
    p = policy.paths(plan)
    subnet = net_resource(p["subnet"], "virtualNetworks/subnets", dict(
        addressPrefix="10.52.0.0/26", defaultOutboundAccess=False, delegations=[],
        networkSecurityGroup=dict(id=p["nsg"]), serviceEndpointPolicies=[dict(id=p["policy"])],
        serviceEndpoints=[dict(service="Microsoft.Storage", locations=["japaneast", "japanwest"],
                               provisioningState="Succeeded")]))
    subnet["etag"] = 'W/"sample-1"'
    vnet = net_resource(p["vnet"], "virtualNetworks", dict(
        addressSpace=dict(addressPrefixes=["10.52.0.0/24"]), subnets=[deepcopy(subnet)],
        dhcpOptions=dict(dnsServers=[]), virtualNetworkPeerings=[]), regional=True)
    rules = []
    for name, direction, priority, access, protocol, dest, port in (
            ("deny-all-out", "Outbound", 110, "Deny", "*", "*", "*"),
            ("deny-all-in", "Inbound", 100, "Deny", "*", "*", "*"),
            ("archive", "Outbound", 100, "Allow", "Tcp", "Storage.JapanEast", "443")):
        rules.append(net_resource(p["nsg"] + "/securityRules/" + name, "networkSecurityGroups/securityRules",
                                  dict(direction=direction, priority=priority, access=access, protocol=protocol,
                                       sourceAddressPrefix="*", sourcePortRange="*", destinationAddressPrefix=dest,
                                       destinationPortRange=port, sourceAddressPrefixes=[], destinationPortRanges=[])))
    nsg = net_resource(p["nsg"], "networkSecurityGroups",
                       dict(subnets=[dict(id=p["subnet"])], securityRules=rules, networkInterfaces=[]), regional=True)
    definition = net_resource(p["policy"] + "/serviceEndpointPolicyDefinitions/selected",
                              "serviceEndpointPolicies/serviceEndpointPolicyDefinitions",
                              dict(service="Microsoft.Storage", serviceResources=[p["store"]]))
    endpoint = net_resource(p["policy"], "serviceEndpointPolicies",
                            dict(subnets=[dict(id=p["subnet"])], serviceEndpointPolicyDefinitions=[definition]),
                            regional=True)
    return dict(arm=dict(vnet=vnet, subnet=subnet, nsg=nsg, policy=endpoint), publicAddresses=[], loadBalancers=[])


def arm_storage(plan):
    p = policy.paths(plan)
    acl = dict(defaultAction="Deny", bypass="None", resourceAccessRules=[], ipv6Rules=[],
               ipRules=[dict(value=plan["collectorIPv4"], action="Allow")],
               virtualNetworkRules=[dict(id=p["subnet"], action="Allow", state="Succeeded")])
    props = dict(provisioningState="Succeeded", primaryLocation="japaneast", accessTier="Hot",
                 supportsHttpsTrafficOnly=True, minimumTlsVersion="TLS1_2", publicNetworkAccess="Enabled",
                 allowSharedKeyAccess=False, allowBlobPublicAccess=False, privateEndpointConnections=[],
                 isHnsEnabled=False, allowCrossTenantReplication=False, isLocalUserEnabled=False, isSftpEnabled=False,
                 isNfsV3Enabled=False, networkAcls=acl)
    account = dict(id=p["store"], type="Microsoft.Storage/storageAccounts", kind="StorageV2",
                   name=plan["storageAccount"], location="japaneast", sku=dict(name="Standard_LRS"), properties=props)
    arm = dict(account=account)
    for slot in ("package", "results"):
        arm[slot] = dict(id=p[slot], name=p[slot].split("/")[-1],
                         type="Microsoft.Storage/storageAccounts/blobServices/containers",
                         properties=dict(publicAccess="None", leaseStatus="Unlocked", leaseState="Available"))
    return dict(arm=arm, localUsers=[], unreviewedAccess=[], digests=deepcopy(plan["kit"]), blobs=[], pendingBlocks=[])


def arm_guest(plan):
    rid = policy.paths(plan)["guest"]
    account = dict(id=rid, name=rid.rsplit("/", 1)[1], type="Microsoft.ManagedIdentity/userAssignedIdentities",
                   location=policy.REGION, properties=dict(principalId=plan["principals"]["guest"],
                       clientId=plan["guestClientId"], tenantId=plan["tenant"], isolationScope="Regional"))
    return dict(guestIdentity=account, federation=dict(identityId=rid, value=[], nextLink=None),
                associations=dict(identityId=rid, value=[], nextLink=None, resourceInventoryChecked=True))


def arm_automation(plan, acknowledgements):
    rows = {}
    for actor, rid in plan["automationAccounts"].items():
        account = dict(id=rid, name=rid.rsplit("/", 1)[1], type="Microsoft.Automation/AutomationAccounts",
                       location="Japan East", identity=dict(type="SystemAssigned", tenantId=plan["tenant"],
                                                            principalId=plan["principals"][actor]),
                       properties=dict(state="Ok", disableLocalAuth=True, publicNetworkAccess=False))
        job_id = acknowledgements[actor]["jobId"]
        job = dict(id=rid + "/jobs/" + job_id, name=job_id, type="Microsoft.Automation/AutomationAccounts/Jobs",
                   properties=dict(jobId=job_id, status="Running", provisioningState="Processing",
                                   startTime=plan["window"]["start"], endTime=None,
                                   runOn="", runbook=dict(name="dg52-" + actor), parameters=dict(attempt=plan["attempt"])))
        rows[actor] = dict(account=account, activeJobs=[job])
    return dict(subscriptionId=plan["subscription"], region=policy.REGION, accountLimit=3,
                activeAccountIds=list(plan["automationAccounts"].values()), arm=rows)


def sample(*, with_arm=False, attempt=None, kit=None):
    plan = dict(schema="dg52-plan-v1", source="synthetic", tenant=fixture_id(1), subscription=fixture_id(2),
                attempt=fixture_id(3) if attempt is None else audit.identifier(attempt, "synthetic"),
                storageAccount="exampledg52only", collectorIPv4="192.0.2.52",
                family="standarddasv7family",
                kit=dict(Artifact="a"*64, Symbols="b"*64, Recipe="c"*64) if kit is None else deepcopy(kit),
                principals={k: fixture_id(i) for i, k in enumerate(policy.SUBJECTS, 10)})
    control = policy.paths(plan)["control"] + "/providers/Microsoft.Automation/automationAccounts/"
    plan["controlResources"] = [control + who for who in ("primary", "standby", "reaper")]
    captured = datetime.now(timezone.utc).replace(microsecond=0)
    now = captured.strftime("%Y-%m-%dT%H:%M:%SZ")
    ids = plan["principals"]
    observers = {k: dict(id=ids[k], state=state, heartbeat=now, attempt=plan["attempt"], epoch=1,
                         guestDependent=False, pcDependent=False) for k, state in
                 (("primary", "active"), ("standby", "blocked"))}
    quota = [dict(name=k, unit="Count", currentValue=0, limit=2) for k in ("cores", plan["family"])]
    sections = dict(
        subscription=dict(name="demiglace-trial", tag="dg52-synthetic-only", state="Enabled", cloud="AzureCloud",
                          region="japaneast", registered=["Microsoft.Compute", "Microsoft.Network", "Microsoft.Storage",
                                                         "Microsoft.ManagedIdentity", "Microsoft.Insights"]),
        compute=dict(machine=policy.platform(plan), quota=quota, osGiB=127),
        inventory=policy.inventory(plan), authorization=roles(plan),
        network=policy.isolation(plan), storage=policy.storage(plan),
        monitors=dict(active=ids["primary"], executor=ids["reaper"], epoch=1, fenced=True,
                      pending=[], ready=True, observers=observers))
    if with_arm:
        start = captured - timedelta(minutes=2)
        stamp = "%Y-%m-%dT%H:%M:%SZ"
        plan["window"] = dict(start=start.strftime(stamp), deadline=(start+timedelta(minutes=30)).strftime(stamp))
        plan["automationAccounts"] = {actor: control + actor for actor in ("primary", "standby", "reaper")}
        plan["guestClientId"] = fixture_id(65)
        sections["compute"]["arm"] = compute_arm.sample(plan, sections["compute"])
        sections["inventory"]["arm"] = arm_guest(plan)
        acknowledgements = {
            name: dict(principalId=ids[name], attempt=plan["attempt"], epoch=1, jobId=fixture_id(i),
                       acceptedAt=(start+timedelta(seconds=1)).strftime(stamp), **plan["window"])
            for i, name in enumerate(plan["automationAccounts"], 70)}
        sections["monitors"]["automation"] = arm_automation(plan, acknowledgements)
        sections["monitors"]["window"] = dict(firstTemporaryRequestAt=(start+timedelta(seconds=2)).strftime(stamp),
                                             acknowledgements=acknowledgements)
        sections["subscription"]["registered"].append("Microsoft.Automation")
        sections.update(authorization=as_arm(plan, sections["authorization"]), network=arm_network(plan),
                        storage=arm_storage(plan))
    snapshot = dict(schema="dg52-snapshot-v1", source="synthetic", planDigest=sha256(audit.canonical(plan)).hexdigest(),
                    startedAt=now, finishedAt=now, sections={
                        name: dict(tenant=plan["tenant"], subscription=plan["subscription"], attempt=plan["attempt"],
                                   complete=True, pages=1, nextLink=None, errors=[], observedAt=now, value=value)
                        for name, value in sections.items()})
    return plan, snapshot


def write(folder, *, with_arm=False):
    plan, snapshot = sample(with_arm=with_arm)
    folder.mkdir()
    for name, value in (("plan.json", plan), ("snapshot.json", snapshot)):
        raw = (json.dumps(value, indent=2) + "\n").encode()
        with (folder / name).open("xb") as f:
            f.write(raw)
        digest = sha256(raw).hexdigest()
        if name == "plan.json":
            snapshot["planDigest"] = digest
        print(name, digest)


if __name__ == "__main__":
    with_arm = sys.argv[1:2] == ["--arm"]
    if len(sys.argv) != 2 + int(with_arm) or sys.argv[-1].startswith("-"):
        sys.exit("Usage: azure_isolation_sample.py [--arm] NEW_FOLDER")
    write(Path(sys.argv[-1]), with_arm=with_arm)
