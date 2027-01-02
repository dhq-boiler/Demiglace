"""Compare locally supplied Azure Compute resource SKU and usage records for DG52."""
import re

from azure_isolation_policy import REGION, SIZE, exact, require


FAMILY = re.compile(r"standardd[a-z0-9_]{1,28}v7family", re.ASCII)
MAX_QUOTA = 2_147_483_647


def token(value):
    return value.lower() if isinstance(value, str) and value.isascii() and value == value.strip() else ""


def rows(page, subscription):
    require(isinstance(page, dict) and {"subscriptionId", "region", "value"} <= set(page) <=
            {"subscriptionId", "region", "value", "nextLink"}, "compute-arm-pages")
    require(page["subscriptionId"] == subscription and token(page["region"]) == REGION, "compute-arm-scope")
    require(page.get("nextLink") is None and isinstance(page["value"], list), "compute-arm-pages")
    return page["value"]


def region_list(values):
    require(isinstance(values, list), "compute-arm-sku-region")
    names = [token(value) for value in values]
    require(all(names) and len(set(names)) == len(names) and REGION in names, "compute-arm-sku-region")


def capabilities(sku):
    entries = sku.get("capabilities")
    require(isinstance(entries, list), "compute-arm-capabilities")
    caps = {}
    for entry in entries:
        exact(entry, {"name", "value"}, "compute-arm-capabilities")
        key = token(entry["name"])
        require(key and key not in caps and isinstance(entry["value"], str), "compute-arm-capabilities")
        caps[key] = token(entry["value"])
    return caps


def contains(value, needed, allowed):
    parts = [part.strip(" ") for part in value.split(",")]
    unique = set(parts)
    return len(unique) == len(parts) and needed in unique and unique <= allowed


def sku_family(skus):
    candidates = []
    for sku in skus:
        require(isinstance(sku, dict) and token(sku.get("name")) and token(sku.get("resourceType")),
                "compute-arm-sku")
        if token(sku["name"]) == SIZE.lower():
            candidates.append(sku)
    require(len(candidates) == 1, "compute-arm-sku-count")
    sku, = candidates
    require(token(sku["resourceType"]) == "virtualmachines" and token(sku.get("tier")) == "standard",
            "compute-arm-sku")
    region_list(sku.get("locations"))
    if "locationInfo" in sku:
        info = sku["locationInfo"]
        require(isinstance(info, list) and all(isinstance(entry, dict) for entry in info), "compute-arm-sku-region")
        region_list([entry.get("location") for entry in info])
    require(sku.get("restrictions") == [], "compute-arm-restrictions")

    caps = capabilities(sku)
    require(re.fullmatch(r"2(?:\.0+)?", caps.get("vcpus", "")) and
            re.fullmatch(r"2(?:\.0+)?", caps.get("vcpusavailable", "2")) and
            re.fullmatch(r"8(?:\.0+)?", caps.get("memorygb", "")) and caps.get("cpuarchitecturetype") == "x64",
            "compute-arm-sku-shape")
    require(contains(caps.get("hypervgenerations", ""), "v2", {"v1", "v2"}) and
            contains(caps.get("diskcontrollertypes", ""), "nvme", {"nvme", "scsi"}), "compute-arm-sku-boot")
    # Azure can omit TrustedLaunchDisabled for a Gen2 SKU that supports Trusted Launch.
    require(caps.get("trustedlaunchdisabled", "false") == "false", "compute-arm-trusted-launch")
    family = token(sku.get("family"))
    require(FAMILY.fullmatch(family), "compute-arm-family")
    return family


def quota_values(usage, family):
    quotas, names = {}, set()
    for row in usage:
        require(isinstance(row, dict) and isinstance(row.get("name"), dict), "compute-arm-usage")
        name = token(row["name"].get("value"))
        require(name and name not in names, "compute-arm-usage")
        names.add(name)
        if name in ("cores", family):
            used, limit = row.get("currentValue"), row.get("limit")
            require(row.get("unit") == "Count" and type(used) is int and type(limit) is int and
                    0 <= used <= limit <= MAX_QUOTA, "compute-arm-usage")
            quotas[name] = used, limit
    require(set(quotas) == {"cores", family}, "compute-arm-quota-family")
    require(all(used == 0 for used, _ in quotas.values()), "compute-arm-quota-in-use")
    require(all(limit - used >= 2 for used, limit in quotas.values()), "compute-arm-quota-capacity")
    return quotas


def check(plan, compute):
    """Raise Hold with a fixed label when the ARM evidence and compute summary cannot be reconciled."""
    exact(compute, {"machine", "quota", "osGiB", "arm"}, "compute-arm-incomplete")
    arm = compute["arm"]
    exact(arm, {"skus", "usages"}, "compute-arm-incomplete")
    require(isinstance(plan, dict) and isinstance(plan.get("subscription"), str) and plan["subscription"],
            "compute-arm-scope")
    subscription = plan["subscription"]
    family = sku_family(rows(arm["skus"], subscription))
    require(plan.get("family") == family, "compute-arm-family")

    machine = compute["machine"]
    target = dict(region=REGION, name=SIZE, family=family, vCPUs=2, memoryGiB=8, tier="Standard", restrictions=[],
                  architecture="x64", hyperVGeneration="V2", diskController="NVMe", trustedLaunch=True)
    require(isinstance(machine, dict) and all(type(machine.get(key)) is type(value) and machine[key] == value
                                             for key, value in target.items()), "compute-arm-machine-mismatch")

    observed = quota_values(rows(arm["usages"], subscription), family)
    summary = compute["quota"]
    require(isinstance(summary, list) and len(summary) == len(observed), "compute-arm-quota-mismatch")
    for row in summary:
        exact(row, {"name", "unit", "currentValue", "limit"}, "compute-arm-quota-mismatch")
        name, used, limit = row["name"], row["currentValue"], row["limit"]
        require(isinstance(name, str) and row["unit"] == "Count" and type(used) is int and type(limit) is int and
                observed.get(name) == (used, limit), "compute-arm-quota-mismatch")
        del observed[name]


def sample(plan, compute):
    """Build synthetic SKU and usage pages for the example generator."""
    machine = compute["machine"]
    capabilities = dict(vCPUs=str(machine["vCPUs"]), MemoryGB=str(machine["memoryGiB"]),
                        CpuArchitectureType=machine["architecture"], HyperVGenerations=machine["hyperVGeneration"],
                        DiskControllerTypes=machine["diskController"],
                        TrustedLaunchDisabled=str(not machine["trustedLaunch"]).lower())
    region = machine["region"]
    scope = dict(subscriptionId=plan["subscription"], region=region, nextLink=None)
    sku = dict(name=machine["name"], resourceType="virtualMachines", tier=machine["tier"], family=machine["family"],
               locations=[region], locationInfo=[dict(location=region)], restrictions=list(machine["restrictions"]),
               capabilities=[dict(name=key, value=value) for key, value in capabilities.items()])
    usage = [dict(row, name=dict(value=row["name"])) for row in compute["quota"]]
    return dict(skus=dict(scope, value=[sku]), usages=dict(scope, value=usage))
