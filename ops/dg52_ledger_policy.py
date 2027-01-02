"""Proposed DG52 control plane. No Azure client, token or deployment instructions."""
import re
from uuid import UUID

from azure_isolation_policy import REGION, paths


ROLES = {"launcher": "Trial.Admit", "primary": "Monitor.Primary",
         "standby": "Monitor.Standby", "reaper": "Recovery.Execute"}
WATCH = ("state", "heartbeat", "receipt", "propose")
ACTIONS = {
    "launcher": {"admit": "unsubmitted"},
    "primary": dict.fromkeys(WATCH, "active-1"),
    "standby": {"state": "submitted", "takeover": "expired-1",
                **dict.fromkeys(WATCH[1:], "active-2")},
    "reaper": {"state": "submitted", "reserve": "current-proposal",
               "reconcile": "same-pending", "observe": "all-confirmed"},
}
ENTITY = "Microsoft.Storage/storageAccounts/tableServices/tables/entities/"
DATA = [ENTITY + "read", ENTITY + "update/action"]
ZONE = "privatelink.table.core.windows.net"
PRIVATE_IP = "10.52.0.68"
ETAG = re.compile(r'(?:W/)?"[a-zA-Z0-9%:._+\x27=-]{1,180}"')
REVIEW = ("inheritedAccess", "groups", "eligibleAccess", "delegation", "otherWriters",
          "appRoleAssignments", "automationJobWriters", "sitePublishers", "setupRevocation",
          "privateLinks", "dns", "routes", "policyAndLocks", "storageKeys", "tableContents")


def layout(base, config):
    root = paths(base)["control"] + "/providers/"
    name = config["account"]
    table = "dg52" + UUID(base["attempt"]).hex
    store = root + "Microsoft.Storage/storageAccounts/" + name
    network = root + "Microsoft.Network/"
    vnet = network + "virtualNetworks/ledger"
    dns = network + "privateDnsZones/" + ZONE
    web = root + "Microsoft.Web/"
    return dict(account=store, table=store + "/tableServices/default/tables/" + table,
                site=web + "sites/" + config["site"], server=web + "serverfarms/dg52-ledger",
                vnet=vnet, delegated=vnet + "/subnets/api", private=vnet + "/subnets/table",
                endpoint=network + "privateEndpoints/ledger", nic=network + "networkInterfaces/ledger",
                zone=dns, link=dns + "/virtualNetworkLinks/ledger", record=dns + "/A/" + name)


def protected(resources):
    # Inventory enumerates top-level resources. Child resources have separate evidence below.
    return [resources[k] for k in ("account", "site", "server", "vnet", "endpoint", "nic", "zone")]


def policy():
    return dict(operations=ACTIONS, default="deny", clock="service-utc", epochLimit=2,
                beforeAdmissionRead="primary-summary-only", arbitraryQueries=False,
                leaseSeconds=60, emptyGapSeconds=30, deadlineSeconds=1800,
                update="exact-if-match", conflict="reread", unknown="lookup-only",
                send="reserve-once", history="match-operation-and-inventory",
                expiry="continue-cleanup-mark-late", autoRetry=False, upsert=False,
                binding=["tenant", "trial", "kit", "principal", "client", "role", "job", "epoch", "serial"])


def auth(base, config):
    app = config["audience"]
    return dict(platform=dict(enabled=True),
                globalValidation=dict(requireAuthentication=True, unauthenticatedClientAction="Return401",
                                      excludedPaths=[]),
                identityProviders=dict(azureActiveDirectory=dict(
                    enabled=True, registration=dict(clientId=app,
                        openIdIssuer=f"https://login.microsoftonline.com/{base['tenant']}/v2.0"),
                    validation=dict(allowedAudiences=[app], defaultAuthorizationPolicy=dict(
                        allowedApplications=sorted(config["clients"].values()),
                        allowedPrincipals=dict(identities=sorted(base["principals"][who] for who in ROLES),
                                               groups=[]))))),
                httpSettings=dict(requireHttps=True), login=dict(tokenStore=dict(enabled=False)))


def network(p, config):
    # These are normalized observations. No implicit public DNS, alternate PE or default VNet is allowed.
    return dict(vnet=p["vnet"], region=REGION, cidr="10.52.0.0/24", peerings=[], customDns=[],
                integration=dict(id=p["delegated"], cidr="10.52.0.0/26", delegation="Microsoft.Web/serverFarms",
                                 apps=[p["site"]], routeTable=None),
                destination=dict(id=p["private"], cidr="10.52.0.64/27", endpoints=[p["endpoint"]],
                                 routeTable=None),
                endpoint=dict(id=p["endpoint"], subnet=p["private"], groupIds=["table"],
                              privateLinkServiceId=p["account"], status="Approved", state="Succeeded",
                              networkInterfaces=[p["nic"]]),
                interface=dict(id=p["nic"], privateEndpoint=p["endpoint"], subnet=p["private"],
                               privateIPAddress=PRIVATE_IP, publicIPAddress=None),
                dns=dict(zone=p["zone"], link=p["link"], registrationEnabled=False, virtualNetwork=p["vnet"],
                         record=p["record"], a=[PRIVATE_IP], otherLinks=[],
                         queryFrom=p["site"], host=config["account"] + ".table.core.windows.net",
                         resolved=[PRIVATE_IP], protocol="https", port=443, tlsValidated=True))


def gateway(base, config, p, jobs):
    callers = {who: dict(principal=base["principals"][who], client=config["clients"][who], role=role,
                         job=jobs[who]["jobId"] if who in jobs else None)
               for who, role in ROLES.items()}
    return dict(id=p["site"], location=REGION, serverFarmId=p["server"], state="Running",
                identity=dict(type="SystemAssigned", principalId=config["identity"], tenantId=base["tenant"]),
                host=config["host"], publicNetworkAccess="Enabled", httpsOnly=True, minTlsVersion="1.2",
                virtualNetworkSubnetId=p["delegated"], redirects=[], slots=[], alternateIngress=[],
                scm=dict(defaultAction="Deny", rules=[], useMain=False, basicAuth=False),
                ftp="Disabled", auth=auth(base, config), deploymentDigest=config["deploymentDigest"],
                tokenChecks=dict(version=2, appOnly=True, signature=True, lifetime=True, delegated=False,
                                 requirePrincipalClientRoleTuple=True, clientSecrets=False),
                storage=dict(uri="https://" + config["account"] + ".table.core.windows.net",
                             table=p["table"], credential="system-assigned", fallback=False),
                callers=callers, attempt=base["attempt"], policy=policy())


def storage(p):
    return dict(id=p["account"], kind="StorageV2", location=REGION, sku="Standard_LRS",
                properties=dict(provisioningState="Succeeded", allowSharedKeyAccess=False,
                                allowBlobPublicAccess=False, publicNetworkAccess="Disabled",
                                supportsHttpsTrafficOnly=True, minimumTlsVersion="TLS1_2",
                                networkAcls=dict(defaultAction="Deny", bypass="None", ipRules=[],
                                                 virtualNetworkRules=[], resourceAccessRules=[]),
                                privateEndpointConnections=[dict(privateEndpoint=dict(id=p["endpoint"]),
                                    privateLinkServiceConnectionState=dict(status="Approved"))]),
                localUsers=[], otherAccessPaths=[])


def permits(gateway, who, caller, operation, trial, state, *, epoch, if_match, etag, order=None, instance=None):
    """Exercise the proposed API policy against a local Ledger state after authentication."""
    if who not in ROLES or gateway["callers"][who] != caller or state.closed is not None:
        return False
    if gateway["attempt"] != trial.attempt or (who == "reaper" and instance != state.reaper.instance):
        return False
    if type(epoch) is not int or epoch != state.epoch:
        return False
    if operation != "state" and (type(etag) is not str or not ETAG.fullmatch(etag) or etag != if_match):
        return False
    condition = gateway["policy"]["operations"][who].get(operation)
    live = state.now < state.until
    if state.submitted is None:
        if operation == "state" and who == "primary":
            return condition == "active-1" and epoch == 1 and live and state.now < trial.deadline
        return (condition == "unsubmitted" and epoch == 1 and live
                and state.now + gateway["policy"]["emptyGapSeconds"] * 1000 < trial.deadline)
    if operation == "receipt" and (state.receipt is not None or state.pending or state.done):
        return False
    if operation == "propose" and (state.pending or state.done == len(trial.targets)):
        return False
    if condition == "current-proposal":
        if not live or state.proposal is None or state.pending is not None or order is None:
            return False
        worker = trial.primary if epoch == 1 else trial.standby
        expected = trial.order(worker, epoch, state.done, state.serial)
        return state.proposal == expected.operation and type(order) is type(expected) and order.matches(expected)
    if condition == "same-pending":
        return state.pending is not None and type(order) is type(state.pending) and order.matches(state.pending)
    return {
        "submitted": True,
        "active-1": epoch == 1 and live,
        "expired-1": epoch == 1 and not live,
        "active-2": epoch == 2 and live,
        "all-confirmed": state.done == len(trial.targets) and state.pending is None,
    }.get(condition, False)
