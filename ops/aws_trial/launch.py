"""CloudFormation inlines this handler. Only a named Standard execution can reach the single send."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
import base64
import os
import re
import time

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

E = os.environ
C = Config(retries={"total_max_attempts": 1}, connect_timeout=3, read_timeout=5)
GUEST = None  # replaced by build_stack.py


def need(condition):
    if not condition:
        raise ValueError("preflight")


def fresh(request, now):
    jp = timezone(timedelta(hours=9))
    for k in ("issued", "reserved", "committed"):
        need(type(request.get(k)) is int)
    need(0 <= now - request["issued"] < 900 and 0 < request["reserved"] <= 500 and
         0 <= request["committed"] <= 3000 - request["reserved"] and
         request.get("month") == datetime.fromtimestamp(now, jp).strftime("%Y-%m") ==
         datetime.fromtimestamp(now + 1800, jp).strftime("%Y-%m"))
    need(request.get("slot") == E["ATTEMPT"] and request.get("kit") == E["DIGEST"])


def parameters(deadline, E=E, guest=None):
    tags = [{"Key": k, "Value": v} for k, v in (
        ("Project", E["PROJECT"]), ("Run", E["RUN"]), ("Attempt", E["ATTEMPT"]), ("Expires", str(deadline)))]
    script = (GUEST if guest is None else guest).replace("@DEADLINE@", str(deadline))
    for name in ("ATTEMPT", "DIGEST", "BUCKET", "AMI", "ADDRESS"):
        script = script.replace("@"+name+"@", E[name])
    # XML user data can default to the local administrator instead of Session 0 SYSTEM.
    user = ("version: 1.1\ntasks:\n- task: executeScript\n  inputs:\n  - frequency: once\n"
            "    type: powershell\n    runAs: localSystem\n    content: |\n" +
            "".join("      "+line+"\n" for line in script.splitlines()))
    # EC2Launch v2 accepts a single zipped document. A fixed timestamp keeps probe and send identical.
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        entry = ZipInfo("user-data.yml")
        entry.create_system = 3
        archive.writestr(entry, user.encode("ascii"), compress_type=ZIP_DEFLATED)
    user = output.getvalue()
    need(len(user) < 16384)
    return dict(ImageId=E["AMI"], InstanceType="t3.medium", MinCount=1, MaxCount=1,
                ClientToken=E["ATTEMPT"], CreditSpecification={"CpuCredits": "standard"},
                Placement={"AvailabilityZone": E["ZONE"], "Tenancy": "default"},
                NetworkInterfaces=[dict(DeviceIndex=0, SubnetId=E["SUBNET"], Groups=[E["GROUP"]],
                                        PrivateIpAddress=E["ADDRESS"], AssociatePublicIpAddress=False,
                                        DeleteOnTermination=True)],
                BlockDeviceMappings=[dict(DeviceName="/dev/sda1", Ebs=dict(Encrypted=True, VolumeType="gp3",
                    VolumeSize=50, Iops=3000, Throughput=125, DeleteOnTermination=True))],
                MetadataOptions=dict(HttpTokens="required", HttpEndpoint="enabled", HttpPutResponseHopLimit=1),
                InstanceInitiatedShutdownBehavior="terminate", UserData=user,
                TagSpecifications=[dict(ResourceType=kind, Tags=tags)
                                   for kind in ("instance", "volume", "network-interface")])


def dry(ec2, payload, expected):
    try:
        ec2.run_instances(DryRun=True, **payload)
    except ClientError as exc:
        need(exc.response["Error"]["Code"] == expected)
        return
    raise ValueError("dry-run")


def check_catalog(ec2, E=E):
    def one(page, field):
        need(not page.get("NextToken") and len(page[field]) == 1)
        return page[field][0]

    image = one(ec2.describe_images(ImageIds=[E["AMI"]], Owners=["amazon"]), "Images")
    need(image["ImageId"] == E["AMI"] and image["State"] == "available" and image["Public"] and
         image["Platform"] == "windows" and image["UsageOperation"] == "RunInstances:0002" and
         image["Architecture"] == "x86_64" and image["VirtualizationType"] == "hvm" and
         re.fullmatch(r"Windows_Server-2022-Japanese-Full-Base-\d{4}\.\d{2}\.\d{2}", image["Name"]) and
         image["PlatformDetails"] == "Windows" and image["ImageType"] == "machine" and
         not image.get("ProductCodes") and image["RootDeviceName"] == "/dev/sda1" and
         image["RootDeviceType"] == "ebs" and image["EnaSupport"])
    if image.get("DeprecationTime"):
        need(datetime.fromisoformat(image["DeprecationTime"].replace("Z","+00:00")).timestamp() > time.time()+1800)
    disks = [b for b in image["BlockDeviceMappings"] if "Ebs" in b]
    need(len(disks) == 1 and disks[0]["DeviceName"] == image["RootDeviceName"] and
         0 < disks[0]["Ebs"]["VolumeSize"] <= 50 and disks[0]["Ebs"]["SnapshotId"].startswith("snap-"))
    net = one(ec2.describe_subnets(SubnetIds=[E["SUBNET"]]), "Subnets")
    need(net["OwnerId"] == E["ACCOUNT"] and net["AvailabilityZone"] == E["ZONE"] and
         net["State"] == "available" and net["VpcId"] == E["VPC"] and not net["MapPublicIpOnLaunch"] and
         not net["AssignIpv6AddressOnCreation"] and not net.get("Ipv6CidrBlockAssociationSet") and
         net["AvailableIpAddressCount"] > 0)
    group = one(ec2.describe_security_groups(GroupIds=[E["GROUP"]]), "SecurityGroups")
    need(group["OwnerId"] == E["ACCOUNT"] and group["VpcId"] == E["VPC"] and not group["IpPermissions"])
    allowed = set()
    for rule in group["IpPermissionsEgress"]:
        need(rule["IpProtocol"] == "tcp" and rule["FromPort"] == 443 == rule["ToPort"] and
             not rule.get("UserIdGroupPairs") and not rule.get("Ipv6Ranges") and not rule.get("PrefixListIds"))
        allowed.update(i["CidrIp"] for i in rule["IpRanges"])
    need(allowed == set(E["RANGES"].split(",")))
    rt = one(ec2.describe_route_tables(Filters=[{"Name": "association.subnet-id",
                                               "Values": [E["SUBNET"]]}]), "RouteTables")
    need(rt["VpcId"] == E["VPC"] and len(rt["Routes"]) == 2 and
         {r.get("GatewayId") for r in rt["Routes"]} == {"local", E["ENDPOINT"]} and
         all(r["State"] == "active" for r in rt["Routes"]))
    ep = one(ec2.describe_vpc_endpoints(VpcEndpointIds=[E["ENDPOINT"]]), "VpcEndpoints")
    need(ep["State"] == "available" and ep["VpcId"] == E["VPC"] and ep["VpcEndpointType"] == "Gateway"
         and ep["ServiceName"] == "com.amazonaws.ap-northeast-1.s3" and ep["RouteTableIds"] == [rt["RouteTableId"]])
    one(ec2.describe_instance_type_offerings(LocationType="availability-zone", Filters=[
        dict(Name="location", Values=[E["ZONE"]]), dict(Name="instance-type", Values=["t3.medium"])]),
        "InstanceTypeOfferings")


def handle(event, context):
    mode, now = event["mode"], int(time.time())
    need(mode in ("probe", "run") and E["AWS_REGION"] == "ap-northeast-1" and now < int(E["LIMIT"]))
    start = int(datetime.fromisoformat(event["start"].replace("Z","+00:00")).timestamp())
    need(0 <= now-start < 50)
    ec2 = boto3.client("ec2", config=C)
    check_catalog(ec2)
    payload = parameters(start + 1800)
    dry(ec2, payload, "DryRunOperation")
    dry(ec2, dict(payload, InstanceType="t3.large"), "UnauthorizedOperation")
    if mode == "probe":
        return {"dry":"passed"}
    need(event["name"] == E["ATTEMPT"] and event["ready"] == "clear")
    request = event["request"]
    fresh(request, int(time.time()))
    meta = boto3.client("s3", config=C).head_object(Bucket=E["BUCKET"], Key="kit.zip", ChecksumMode="ENABLED")
    need(meta["ContentLength"] == int(E["SIZE"]) and
         meta["ChecksumSHA256"] == base64.b64encode(bytes.fromhex(E["DIGEST"])).decode())
    db = boto3.client("dynamodb", config=C)

    def current():
        need(int(time.time()) - start < 50 and context.get_remaining_time_in_millis() >= 8000)
        fresh(request, int(time.time()))
        state = db.get_item(TableName=E["TABLE"], Key={"k":{"S":"beat"}}, ConsistentRead=True)["Item"]
        need(state["value"]["S"] == "active" and 0 <= time.time()-int(state["at"]["N"]) < 45)

    current()
    db.put_item(TableName=E["TABLE"], Item={"k":{"S":"sent"}, "at":{"N":str(start)},
                "digest":{"S":sha256(payload["UserData"]).hexdigest()}},
                ConditionExpression="attribute_not_exists(k)")
    current()
    # Drop the creation response intentionally. Recovery must independently prove ownership.
    ec2.run_instances(**payload)
    return {"request":"submitted"}
