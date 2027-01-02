"""Read-only DG52 checks over ARM response bodies supplied in the local snapshot."""
import json
import re

from azure_isolation_policy import REGION, exact, paths, require, timestamp


def same_id(value, expected, stage):
    require(isinstance(value, str) and value.isascii() and value.lower() == expected.lower(), stage)
    return expected


def single(rows, stage):
    require(isinstance(rows, list) and len(rows) == 1, stage)
    return rows[0]


def reference(value, expected, stage):
    # An expanded reference can carry a conflicting second copy of the target.
    exact(value, {"id"}, stage)
    return same_id(value["id"], expected, stage)


def resource(record, expected, stage, *, regional=False, provisioned=True, nested=False):
    same_id(record["id"], expected, stage)
    components = expected.split("/providers/")[1].split("/")
    kind = "/".join([components[0], *components[1::2]])
    same_id(record["name"], components[-1], stage)
    # Some inline network children omit type. Their complete ID above still fixes the parent and kind.
    if not nested or "type" in record:
        same_id(record["type"], kind, stage)
    if regional:
        require(record["location"] == REGION, stage)
    props = record.get("properties")
    require(isinstance(props, dict) and (not provisioned or props.get("provisioningState") == "Succeeded"), stage)
    return props


def child(row, parent, kind, stage):
    name = row["name"]
    require(isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}", name), stage)
    return resource(row, parent + "/" + kind + "/" + name, stage, nested=True)


def guest(plan, report):
    """Cross-check the pre-VM identity against the principal used for both container grants."""
    exact(report, {"guestIdentity", "federation", "associations"}, "guest-identity")
    expected = paths(plan)["guest"]
    properties = resource(report["guestIdentity"], expected, "guest-identity", regional=True, provisioned=False)
    require(properties["tenantId"] == plan["tenant"] and properties["principalId"] == plan["principals"]["guest"]
            and properties["clientId"] == plan["guestClientId"] and properties["isolationScope"] in ("None", "Regional"),
            "guest-identity")
    for key in ("federation", "associations"):
        row = report[key]
        keys = {"identityId", "value", "nextLink"}
        if key == "associations":
            keys.add("resourceInventoryChecked")
        exact(row, keys, "guest-" + key)
        same_id(row["identityId"], expected, "guest-" + key)
        require(row["value"] == [] and row["nextLink"] is None, "guest-" + key)
    # Azure's reverse association lookup can omit resources under preview.
    require(report["associations"]["resourceInventoryChecked"] is True, "guest-inventory")


def automation(plan, report, acks):
    """Check the three dedicated accounts after setup, while all three jobs must be present."""
    exact(report, {"subscriptionId", "region", "accountLimit", "activeAccountIds", "arm"}, "automation")
    accounts = plan["automationAccounts"]
    ids = report["activeAccountIds"]
    # VM quotas cannot substitute for the subscription's regional Automation account limit.
    require(report["subscriptionId"] == plan["subscription"] and report["region"] == REGION and
            type(report["accountLimit"]) is int and len(accounts) <= report["accountLimit"] <= 2_147_483_647,
            "automation-limit")
    require(isinstance(ids, list) and len(ids) == len(accounts) and
            all(isinstance(i, str) and i.isascii() for i in ids) and
            {i.lower() for i in ids} == {i.lower() for i in accounts.values()}, "automation-inventory")
    exact(report["arm"], accounts, "automation-accounts")
    for actor, rid in accounts.items():
        item = report["arm"][actor]
        exact(item, {"account", "activeJobs"}, "automation-account")
        account = item["account"]
        props = resource(account, rid, "automation-account", provisioned=False)
        require(account["location"] in (REGION, "Japan East") and props["state"] == "Ok" and
                props["disableLocalAuth"] is True and props["publicNetworkAccess"] is False, "automation-account")
        identity = account["identity"]
        require(identity["type"] == "SystemAssigned" and identity["tenantId"] == plan["tenant"] and
                identity["principalId"] == plan["principals"][actor] and
                identity.get("userAssignedIdentities") in (None, {}), "automation-identity")
        # A running job with the right name alone could be a replacement for a stopped one.
        job = single(item["activeJobs"], "automation-activity")
        require(re.fullmatch("[A-Za-z0-9_-]{1,128}", job["name"]), "automation-job")
        props = resource(job, rid + "/jobs/" + job["name"], "automation-job", provisioned=False)
        ack = acks[actor]
        require(props["jobId"] == ack["jobId"] and props["runbook"]["name"] == "dg52-" + actor and
                props["provisioningState"] in ("Processing", "Succeeded") and
                props["status"] == "Running" and props["endTime"] is None and props["runOn"] in (None, "") and
                props["parameters"] == {"attempt": plan["attempt"]}, "automation-job")
        require(timestamp(ack["start"]) <= timestamp(props["startTime"]) <= timestamp(ack["acceptedAt"]),
                "automation-start")


def absent(props, keys, stage):
    for key in keys:
        require(props.get(key) is None or props[key] == [], stage)


def subnet_data(resources, p, vnet):
    detail = resources["subnet"]
    inline = single(vnet["subnets"], "subnet-count")
    subnet = resource(detail, p["subnet"], "subnet")
    embedded = resource(inline, p["subnet"], "subnet", nested=True)
    # A second GET after a change must not supply just the missing security properties.
    require(isinstance(detail["etag"], str) and detail["etag"].strip() and detail["etag"] == inline["etag"] and
            json.dumps(subnet, sort_keys=True) == json.dumps(embedded, sort_keys=True), "subnet-changed")
    absent(subnet, ("natGateway", "routeTable", "sharingScope", "serviceGateway", "delegations", "privateEndpoints",
                    "ipConfigurations", "ipConfigurationProfiles", "applicationGatewayIPConfigurations",
                    "resourceNavigationLinks", "serviceAssociationLinks", "ipAllocations", "ipamPoolPrefixAllocations"),
           "subnet-links")
    reference(subnet["networkSecurityGroup"], p["nsg"], "subnet-nsg")
    reference(single(subnet["serviceEndpointPolicies"], "subnet-policy"), p["policy"], "subnet-policy")
    endpoint = single(subnet["serviceEndpoints"], "subnet-service")
    require(endpoint["service"] == "Microsoft.Storage" and endpoint["provisioningState"] == "Succeeded" and
            endpoint.get("networkIdentifier") is None and
            isinstance(endpoint["locations"], list) and any(x in endpoint["locations"] for x in (REGION, "*")),
            "subnet-service")
    return subnet


def nsg_rules(record, p):
    group = resource(record, p["nsg"], "nsg", regional=True)
    reference(single(group["subnets"], "nsg-subnet"), p["subnet"], "nsg-subnet")
    absent(group, ("networkInterfaces", "flowLogs"), "nsg-links")
    defaults = group.get("defaultSecurityRules", [])
    require(isinstance(defaults, list) and all(type(r["properties"]["priority"]) is int and
            r["properties"]["priority"] > 4096 for r in defaults), "nsg-default")
    rules, seen = [], set()
    require(isinstance(group["securityRules"], list) and len(group["securityRules"]) == 3, "nsg-rules")
    for rule in group["securityRules"]:
        props = child(rule, p["nsg"], "securityRules", "nsg-rule")
        name = rule["name"].lower()
        require(name not in seen and type(props["priority"]) is int and
                props["direction"] in ("Inbound", "Outbound"), "nsg-rule")
        seen.add(name)
        # Plural selectors must not be lost when extracting the single-address form.
        absent(props, ("sourceAddressPrefixes", "destinationAddressPrefixes", "sourcePortRanges",
                       "destinationPortRanges", "sourceApplicationSecurityGroups",
                       "destinationApplicationSecurityGroups"), "nsg-selector")
        rules.append(dict(direction=props["direction"], priority=props["priority"], access=props["access"],
                          protocol=props["protocol"], source=props["sourceAddressPrefix"],
                          sourcePort=props["sourcePortRange"], destination=props["destinationAddressPrefix"],
                          port=props["destinationPortRange"]))
    return sorted(rules, key=lambda x: (x["direction"], x["priority"]))


def storage_target(record, p):
    props = resource(record, p["policy"], "endpoint-policy", regional=True)
    reference(single(props["subnets"], "policy-subnet"), p["subnet"], "policy-subnet")
    absent(props, ("contextualServiceEndpointPolicies", "serviceAlias"), "policy-alias")
    entry = single(props["serviceEndpointPolicyDefinitions"], "policy-count")
    definition = child(entry, p["policy"], "serviceEndpointPolicyDefinitions", "policy-definition")
    require(definition["service"] == "Microsoft.Storage", "policy-service")
    return same_id(single(definition["serviceResources"], "policy-store"), p["store"], "policy-store")


def network(plan, value):
    exact(value, {"arm", "publicAddresses", "loadBalancers"}, "network-source")
    rows, p = value["arm"], paths(plan)
    exact(rows, {"vnet", "subnet", "nsg", "policy"}, "network-resources")
    vnet = resource(rows["vnet"], p["vnet"], "vnet", regional=True)
    absent(vnet, ("defaultPublicNatGateway", "ipAllocations", "flowLogs", "ddosProtectionPlan"), "vnet-links")
    subnet = subnet_data(rows, p, vnet)
    return dict(region=rows["vnet"]["location"], vnet=p["vnet"], subnet=p["subnet"], nsg=p["nsg"],
                subnets=[p["subnet"]], defaultOutboundAccess=subnet["defaultOutboundAccess"],
                publicAddresses=value["publicAddresses"], natGateway=subnet.get("natGateway"),
                peerings=vnet["virtualNetworkPeerings"], attachedInterfaces=subnet.get("ipConfigurations", []),
                loadBalancers=value["loadBalancers"], routeTable=subnet.get("routeTable"),
                customDns=vnet["dhcpOptions"]["dnsServers"], serviceEndpoints=[subnet["serviceEndpoints"][0]["service"]],
                endpointPolicies=[p["policy"]], permittedStorage=[storage_target(rows["policy"], p)],
                provisioningState=vnet["provisioningState"], rules=nsg_rules(rows["nsg"], p))


def container(record, expected):
    props = resource(record, expected, "container", provisioned=False)
    require(props.get("deleted", False) is False and props["leaseStatus"] == "Unlocked" and
            props["leaseState"] == "Available", "container-state")
    return dict(id=expected, publicAccess=props["publicAccess"])


def storage(plan, value):
    exact(value, {"arm", "localUsers", "unreviewedAccess", "digests", "blobs", "pendingBlocks"}, "storage-source")
    rows, p = value["arm"], paths(plan)
    exact(rows, {"account", "package", "results"}, "storage-resources")
    account = rows["account"]
    props = resource(account, p["store"], "storage-account", regional=True)
    require(account["kind"] == "StorageV2" and props["primaryLocation"] == REGION and
            all(props[k] is False for k in ("allowCrossTenantReplication", "isLocalUserEnabled", "isSftpEnabled",
                                           "isNfsV3Enabled", "isHnsEnabled")), "storage-access")
    absent(props, ("customDomain", "azureFilesIdentityBasedAuthentication", "secondaryLocation"), "storage-links")
    rules = props["networkAcls"]
    exact(rules, {"virtualNetworkRules", "ipRules", "ipv6Rules", "resourceAccessRules", "defaultAction", "bypass"},
          "storage-acls")
    require(rules["ipv6Rules"] == [], "storage-ipv6")
    link = single(rules["virtualNetworkRules"], "storage-subnet")
    exact(link, {"id", "action", "state"}, "storage-subnet")
    subnet = same_id(link["id"], p["subnet"], "storage-subnet")
    kit = container(rows["package"], p["package"])
    result = container(rows["results"], p["results"])
    return dict(id=p["store"], region=account["location"], sku=account["sku"]["name"], tier=props["accessTier"],
                httpsOnly=props["supportsHttpsTrafficOnly"], minimumTlsVersion=props["minimumTlsVersion"],
                allowBlobPublicAccess=props["allowBlobPublicAccess"], allowSharedKeyAccess=props["allowSharedKeyAccess"],
                publicNetworkAccess=props["publicNetworkAccess"], defaultAction=rules["defaultAction"],
                bypass=rules["bypass"], virtualNetworkRules=[dict(link, id=subnet)], ipRules=rules["ipRules"],
                resourceAccessRules=rules["resourceAccessRules"], privateEndpoints=props["privateEndpointConnections"],
                localUsers=value["localUsers"], unreviewedAccess=value["unreviewedAccess"],
                package=dict(kit, digests=value["digests"]),
                results=dict(result, blobs=value["blobs"], pendingBlocks=value["pendingBlocks"]))
