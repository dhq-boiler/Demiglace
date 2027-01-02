"""DG52 local design targets. These are observations to compare, not Azure deployment payloads."""
from datetime import datetime
import re
from uuid import UUID


REGION = "japaneast"
SIZE = "Standard_D2as_v7"
IMAGE = "MicrosoftWindowsServer:WindowsServer:2025-datacenter-g2:26100.34034.261209"
SUBJECTS = ("networkSetup", "launcher", "primary", "standby", "reaper", "guest", "collector")
SECTIONS = ("subscription", "compute", "inventory", "authorization", "network", "storage", "monitors")
REVIEW = ("ancestors", "subscriptions", "children", "groups", "delegation", "eligibleRoles",
          "denyAssignments", "locks", "policy", "otherWriters", "networkRules", "blobAccess")


class Hold(ValueError):
    pass


def require(ok, stage):
    if not ok:
        raise Hold(stage)


def exact(data, keys, stage):
    require(isinstance(data, dict) and set(data) == set(keys), stage)


def valid_receipt_digest(value):
    return type(value) is str and value != "0"*64 and re.fullmatch("[0-9a-f]{64}", value) is not None


def timestamp(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9]{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value, re.ASCII), "time")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise Hold("time") from exc


def paths(plan):
    root = "/subscriptions/" + plan["subscription"]
    groups = root + "/resourceGroups/"
    trial = UUID(plan["attempt"]).hex
    work, net = groups + "dg-" + trial, groups + "dg-net-" + trial
    control, archive = groups + "control", groups + "archive"
    network = net + "/providers/Microsoft.Network/"
    vnet = network + "virtualNetworks/isolated"
    guest = control + "/providers/Microsoft.ManagedIdentity/userAssignedIdentities/guest-" + trial
    store = archive + "/providers/Microsoft.Storage/storageAccounts/" + plan["storageAccount"]
    containers = store + "/blobServices/default/containers/"
    return dict(subscription=root, work=work, net=net, control=control, archive=archive, vnet=vnet,
                subnet=vnet + "/subnets/work", nsg=network + "networkSecurityGroups/work",
                policy=network + "serviceEndpointPolicies/storage", guest=guest, store=store,
                package=containers + "kit-" + trial, results=containers + "capture-" + trial)


def grants():
    """Exact (actor, scope, plane, operation) tuples for the window before a single VM submission."""
    rg = "Microsoft.Resources/subscriptions/resourceGroups/"
    compute, network = "Microsoft.Compute/", "Microsoft.Network/"
    blob = "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/"
    work = (compute + "virtualMachines", compute + "disks", network + "networkInterfaces")
    net = tuple(network + kind for kind in ("virtualNetworks", "virtualNetworks/subnets",
                                             "networkSecurityGroups", "serviceEndpointPolicies"))
    # Neither observer can delete resources. A process lock on one PC does not fence Azure writers.
    for actor in ("primary", "standby", "reaper"):
        for op in (compute + "locations/operations/read", compute + "locations/diskOperations/read",
                   network + "locations/operations/read", "Microsoft.Insights/eventtypes/values/read"):
            yield actor, "subscription", "actions", op
        for scope, kinds in (("work", work), ("net", net)):
            for op in (rg + "read", rg + "resources/read"):
                yield actor, scope, "actions", op
            for kind in kinds:
                yield actor, scope, "actions", kind + "/read"
                if actor == "reaper":
                    yield actor, scope, "actions", kind + "/delete"
            if actor == "reaper":
                yield actor, scope, "actions", rg + "delete"
    for kind in work:
        for action in ("read", "write"):
            yield "launcher", "work", "actions", kind + "/" + action
    yield "launcher", "work", "actions", network + "networkInterfaces/join/action"
    yield "launcher", "subnet", "actions", network + "virtualNetworks/subnets/join/action"
    yield "launcher", "subnet", "actions", network + "virtualNetworks/subnets/read"
    yield "launcher", "guest", "actions", "Microsoft.ManagedIdentity/userAssignedIdentities/assign/action"
    yield "launcher", "guest", "actions", "Microsoft.ManagedIdentity/userAssignedIdentities/read"
    yield "guest", "package", "dataActions", blob + "read"
    yield "guest", "results", "dataActions", blob + "add/action"
    yield "collector", "results", "dataActions", blob + "read"


def inventory(plan):
    p = paths(plan)
    return dict(groups=[p[k] for k in ("work", "net", "archive", "control")],
                workload=[], network=[p[k] for k in ("nsg", "policy", "vnet")],
                protected=[p["guest"], p["store"], *plan["controlResources"]],
                unexpected=[], unreviewedDependencies=[], temporaryOwner=plan["attempt"],
                guestPrincipalId=plan["principals"]["guest"])


def isolation(plan):
    p = paths(plan)
    return dict(region=REGION, vnet=p["vnet"], subnet=p["subnet"], nsg=p["nsg"],
                subnets=[p["subnet"]], defaultOutboundAccess=False, publicAddresses=[], natGateway=None,
                peerings=[], attachedInterfaces=[], loadBalancers=[], routeTable=None, customDns=[],
                serviceEndpoints=["Microsoft.Storage"], endpointPolicies=[p["policy"]],
                permittedStorage=[p["store"]], provisioningState="Succeeded",
                rules=[
                    dict(direction="Inbound", priority=100, access="Deny", protocol="*", source="*",
                         sourcePort="*", destination="*", port="*"),
                    dict(direction="Outbound", priority=100, access="Allow", protocol="Tcp", source="*",
                         sourcePort="*", destination="Storage.JapanEast", port="443"),
                    dict(direction="Outbound", priority=110, access="Deny", protocol="*", source="*",
                         sourcePort="*", destination="*", port="*")])


def storage(plan):
    p = paths(plan)
    return dict(id=p["store"], region=REGION, sku="Standard_LRS", tier="Hot", httpsOnly=True,
                minimumTlsVersion="TLS1_2", allowBlobPublicAccess=False, allowSharedKeyAccess=False,
                publicNetworkAccess="Enabled", defaultAction="Deny", bypass="None",
                virtualNetworkRules=[dict(id=p["subnet"], action="Allow", state="Succeeded")],
                ipRules=[dict(value=plan["collectorIPv4"], action="Allow")],
                resourceAccessRules=[], privateEndpoints=[], localUsers=[], unreviewedAccess=[],
                package=dict(id=p["package"], publicAccess="None", digests=plan["kit"]),
                results=dict(id=p["results"], publicAccess="None", blobs=[], pendingBlocks=[]))


def platform(plan):
    return dict(region=REGION, name=SIZE, family=plan["family"], vCPUs=2, memoryGiB=8, tier="Standard",
                restrictions=[], architecture="x64", hyperVGeneration="V2", diskController="NVMe",
                trustedLaunch=True, image=IMAGE, latest=IMAGE, imageState="Active", deprecation=None,
                imageArchitecture="x64", imageGeneration="V2", imageNVMe=True, imageTrustedLaunch=True,
                additionalDisks=[], purchasePlan=None)
