"""Independent, read-mostly AWS observer for a single Tokyo trial."""
from datetime import datetime
import json
import os
import re
import time

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

E = os.environ
C = Config(retries={"total_max_attempts": 1}, connect_timeout=2, read_timeout=4)


def need(ok):
    if not ok:
        raise ValueError("identity")


def query(api, field, E=E, **params):
    out = []
    for page in range(10):
        result = api(**params)
        for item in result[field]:
            if field == "Reservations":
                need(item["OwnerId"] == E["ACCOUNT"])
                out.extend(item["Instances"])
            else:
                out.append(item)
        if not result.get("NextToken"):
            return out
        params["NextToken"] = result["NextToken"]
    raise ValueError("pagination")


def matches(api, field, key, val, E=E):
    return query(api, field, E, Filters=[{"Name":key, "Values":[val]}])


def tagged(tags, expires, E=E):
    need(isinstance(tags, list) and len(tags) == 4)
    pairs = {t["Key"]:t["Value"] for t in tags}
    need(pairs == dict(Project=E["PROJECT"], Run=E["RUN"], Attempt=E["ATTEMPT"], Expires=str(expires)))


def scan(ec, expires, ids, E=E):
    f = [dict(Name="tag:Attempt", Values=[E["ATTEMPT"]])]
    by_tag = query(ec.describe_instances, "Reservations", E, Filters=f)
    by_token = matches(ec.describe_instances, "Reservations", "client-token", E["ATTEMPT"], E)
    disks = query(ec.describe_volumes, "Volumes", Filters=f)
    nics = query(ec.describe_network_interfaces, "NetworkInterfaces", Filters=f)
    need(not query(ec.describe_addresses, "Addresses", Filters=f))
    need(not query(ec.describe_snapshots, "Snapshots", OwnerIds=["self"], Filters=f))
    if ids:
        for key, call, field, rows, prop, arg in [
            ("vm",ec.describe_instances,"Reservations",by_token,"InstanceId","instance-id"),
            ("disk",ec.describe_volumes,"Volumes",disks,"VolumeId","volume-id"),
            ("nic",ec.describe_network_interfaces,"NetworkInterfaces",nics,"NetworkInterfaceId","network-interface-id")]:
            item = matches(call, field, arg, ids[key], E)
            need([i[prop] for i in item] == [i[prop] for i in rows])
            need(not item or item[0][prop] == ids[key])
    need([x["InstanceId"] for x in by_tag] == [x["InstanceId"] for x in by_token] and
         max(len(by_token),len(disks),len(nics)) <= 1)
    for row in by_token+by_tag+disks:
        tagged(row.get("Tags"), expires, E)
    for row in nics:
        tagged(row.get("TagSet"), expires, E)
    if disks:
        d = disks[0]
        need(d["Encrypted"] and d["Size"] == 50 and d["VolumeType"] == "gp3" and
             d["AvailabilityZone"] == E["ZONE"] and d["Iops"] == 3000 and d["Throughput"] == 125)
    if nics:
        n = nics[0]
        need(n["VpcId"] == E["VPC"] and n["SubnetId"] == E["SUBNET"] and n["OwnerId"] == E["ACCOUNT"]
             and not n.get("Association") and not n.get("Ipv6Addresses") and
             [x["GroupId"] for x in n["Groups"]] == [E["GROUP"]] and
             n["PrivateIpAddress"] == E["ADDRESS"] and len(n["PrivateIpAddresses"]) == 1)
    ended = False
    if by_token:
        v = by_token[0]
        need(v["ClientToken"] == E["ATTEMPT"] and v["ImageId"] == E["AMI"] and
             v["InstanceType"] == "t3.medium" and v["Placement"]["AvailabilityZone"] == E["ZONE"] and
             not v.get("InstanceLifecycle") and v.get("Platform") == "windows" and
             not v.get("PublicIpAddress") and not v.get("IamInstanceProfile"))
        ended = v["State"]["Name"] == "terminated"
        if not ended:
            if v["State"]["Name"] == "shutting-down" and ids:
                return "terminating", ids
            need(v["SubnetId"] == E["SUBNET"] and v["VpcId"] == E["VPC"] and
                 v["PrivateIpAddress"] == E["ADDRESS"] and v["MetadataOptions"]["HttpTokens"] == "required" and
                 v["UsageOperation"] == "RunInstances:0002" and v["RootDeviceName"] == "/dev/sda1")
            root, = v["BlockDeviceMappings"]
            iface, = v["NetworkInterfaces"]
            attached, = d["Attachments"]
            need(root["DeviceName"] == "/dev/sda1" and root["Ebs"]["DeleteOnTermination"] and
                 root["Ebs"]["VolumeId"] == d["VolumeId"] == attached["VolumeId"] and
                 attached["InstanceId"] == v["InstanceId"] and attached["DeleteOnTermination"] and
                 iface["NetworkInterfaceId"] == n["NetworkInterfaceId"] and n["Attachment"]["DeviceIndex"] == 0 and
                 n["Attachment"]["InstanceId"] == v["InstanceId"] and n["Attachment"]["DeleteOnTermination"])
            found = {"vm":v["InstanceId"], "disk":d["VolumeId"], "nic":n["NetworkInterfaceId"]}
            need(not ids or ids == found)
            return "live", found
    if not ids:
        need(not disks and not nics and not by_token)
        return "absent", None
    if not ended:
        return "unconfirmed", ids
    if disks and disks[0]["State"] == "available" and not disks[0]["Attachments"]:
        return "orphan", ids
    return ("draining" if disks or nics else "empty"), ids


def narrow(ids):
    statements = []
    for action, prefix, id_ in [("TerminateInstances", "instance", ids["vm"]), ("DeleteVolume","volume",ids["disk"])]:
        need(re.fullmatch(("i" if prefix == "instance" else "vol")+"-[a-f0-9]{17}", id_))
        resource = "arn:aws:ec2:ap-northeast-1:"+E["ACCOUNT"]+":"+prefix+"/"+id_
        statements.append(dict(Effect="Allow", Action="ec2:"+action, Resource=resource))
    policy = json.dumps({"Version":"2012-10-17","Statement":statements})
    c = boto3.client("sts", config=C).assume_role(RoleArn=E["REAPER"], RoleSessionName="reclaim-"+E["ATTEMPT"],
                                                   Policy=policy, DurationSeconds=900)["Credentials"]
    return boto3.client("ec2", aws_access_key_id=c["AccessKeyId"], aws_secret_access_key=c["SecretAccessKey"],
                        aws_session_token=c["SessionToken"], config=C)


def dry_delete(api, arguments):
    try:
        api(DryRun=True, **arguments)
    except ClientError as err:
        need(err.response["Error"]["Code"] == "DryRunOperation")
        return
    raise ValueError("dry-run")


def inspect_access(expires):
    iam = boto3.client("iam", config=C)
    wanted = {"Project":E["PROJECT"],"Run":E["RUN"],"Attempt":E["ATTEMPT"],"Expires":str(expires)}
    for operation, kind in [("TerminateInstances","instance/i-"), ("DeleteVolume","volume/vol-")]:
        resource = "arn:aws:ec2:ap-northeast-1:"+E["ACCOUNT"]+":"+kind+"0123456789abcdef0"
        for attempt, ok in [(E["ATTEMPT"], True), ("unrelated", False)]:
            wanted["Attempt"] = attempt
            ctx = {"aws:ResourceTag/"+k:v for k,v in wanted.items()}
            ctx["aws:RequestedRegion"] = "ap-northeast-1"
            result = iam.simulate_principal_policy(PolicySourceArn=E["REAPER"], ActionNames=["ec2:"+operation],
                ResourceArns=[resource], ContextEntries=[dict(ContextKeyName=k,ContextKeyValues=[v],
                    ContextKeyType="string") for k,v in ctx.items()])
            row, = result["EvaluationResults"]
            need((row["EvalDecision"] == "allowed") == ok)
    narrow({"vm":"i-0123456789abcdef0", "disk":"vol-0123456789abcdef0"})


def handle(event, context):
    need(E["AWS_REGION"] == "ap-northeast-1")
    db = boto3.client("dynamodb", config=C)
    tbl = E["TABLE"]
    now = int(time.time())
    start = int(datetime.fromisoformat(event["start"].replace("Z","+00:00")).timestamp())
    expires = start + 1800
    ec = boto3.client("ec2", config=C)

    def read(k):
        return db.get_item(TableName=tbl, ConsistentRead=True, Key={"k":{"S":k}}).get("Item",{})

    def mark(k, val, reason=None):
        item={"k":{"S":k},"v":{"S":json.dumps(val)},"at":{"N":str(int(time.time()))}}
        if reason:
            item["reason"]={"S":reason}
        db.put_item(TableName=tbl, Item=item, ConditionExpression="attribute_not_exists(k)")

    if event["check"]:
        need(not read("sent") and not read("bound") and scan(ec,expires,None)[0] == "absent")
        inspect_access(expires)
        return "clear"
    need(event["name"] == E["ATTEMPT"])
    sent = read("sent")
    if not sent:
        need(now-start > 65)
        return {"state":"not-sent"}
    need(int(sent["at"]["N"]) == start)
    record = read("bound")
    ids = json.loads(record["v"]["S"]) if record else None
    state, ids = scan(ec, expires, ids)
    if state == "absent":
        return {"state":"unknown"}
    if not record:
        need(state == "live")
        mark("bound",ids)
        dry_delete(narrow(ids).terminate_instances, {"InstanceIds":[ids["vm"]]})
        mark("verified",True)
    if state == "unconfirmed":
        return {"state":"unknown"}
    if state == "empty":
        return {"state":"empty","at":int(time.time())}
    if state in ("terminating","draining"):
        return {"state":state}
    reason = None
    if state == "live":
        beat = read("beat")
        # The controller may renew the lease while inventory or the consistent read is in flight.
        checked = int(time.time())
        signal = beat.get("value",{}).get("S")
        stamp = beat.get("at",{}).get("N","")
        if checked >= expires-330:
            reason = "deadline"
        elif signal == "stop":
            reason = "stop"
        elif signal != "active" or not re.fullmatch(r"[0-9]{1,12}",stamp):
            reason = "invalid"
        elif int(stamp) > checked:
            reason = "future"
        elif checked-int(stamp) >= 60:
            reason = "expired"
        elif not read("verified"):
            reason = "unverified"
        elif not read("terminate"):
            return {"state":"watching"}
        key = "terminate"
        api = narrow(ids).terminate_instances
        args = {"InstanceIds":[ids["vm"]]}
    else:
        need(state == "orphan")
        key = "delete"
        api = narrow(ids).delete_volume
        args = {"VolumeId":ids["disk"]}
    if read(key):
        return {"state":"pending"}
    dry_delete(api,args)
    need(time.time()-now < 25 and context.get_remaining_time_in_millis() >= 7000)
    mark(key,True,reason)
    api(**args)
    return {"state":key}
