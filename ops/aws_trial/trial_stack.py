"""The ephemeral stack has no IAM, compute, arbitrary templates or custom resources."""

import json
import re

from authority import canonical, digest, require
from botocore.exceptions import ClientError
from build_stack import ADDRESS, REGION, att, check_values, ref, sandbox

OUTPUTS = {
    "VPC": ref("Network"),
    "SUBNET": ref("Subnet"),
    "GROUP": att("Group", "GroupId"),
    "ENDPOINT": ref("Gateway"),
    "BUCKET": ref("Kit"),
}
TYPES = [
    "AWS::EC2::VPC",
    "AWS::EC2::Subnet",
    "AWS::EC2::RouteTable",
    "AWS::EC2::SubnetRouteTableAssociation",
    "AWS::EC2::SecurityGroup",
    "AWS::EC2::VPCEndpoint",
    "AWS::S3::Bucket",
    "AWS::S3::BucketPolicy",
]


def template(plan, signer):
    resources = sandbox(plan, signer)
    # Propagation of stack-level tags varies by resource. The service role relies on both tags for removal.
    for logical in ("Network", "Subnet", "Group", "TableRoutes", "Gateway", "Kit"):
        resources[logical]["Properties"]["Tags"] = [
            {"Key": "Project", "Value": plan["project"]},
            {"Key": "Attempt", "Value": plan["token"]},
        ]
    # Automatic expiry could destroy an unexamined result during a prolonged incident.
    del resources["Kit"]["Properties"]["LifecycleConfiguration"]
    name = "dg50-" + plan["token"]
    target = "arn:aws:s3:::" + name + "/result.json"
    rules = resources["PrivateOnly"]["Properties"]["PolicyDocument"]["Statement"]
    # Even a second identity policy must not make the one-time upload portable outside the guest.
    for condition in (
        {"StringNotEquals": {"aws:SourceVpce": ref("Gateway")}},
        {"NotIpAddress": {"aws:VpcSourceIp": ADDRESS + "/32"}},
        {"StringNotEquals": {"s3:authType": "REST-QUERY-STRING"}},
        {"ArnNotEquals": {"aws:PrincipalArn": signer}},
        {"Null": {"s3:if-none-match": "true"}},
    ):
        rules.append(
            {
                "Effect": "Deny",
                "Principal": "*",
                "Action": "s3:PutObject",
                "Resource": target,
                "Condition": condition,
            }
        )
    out = {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Description": "Temporary network and staging for one Demiglace synthetic Windows trial.",
        "Parameters": {"Zone": {"Type": "String", "Default": plan["zone"], "AllowedValues": [plan["zone"]]}},
        "Mappings": {"Regions": {REGION: {"Cidr": "10.250.50.0/24"}}},
        "Resources": resources,
        "Outputs": {key: {"Value": value} for key, value in OUTPUTS.items()},
    }
    check_values(out)
    require(
        sorted(r["Type"] for r in resources.values()) == sorted(TYPES) and len(canonical(out)) <= 51200,
        "template",
    )
    return out


def stack_name(row):
    return "DG50-T-" + row["plan"]["token"]


def tags(row):
    return {
        "Project": row["plan"]["project"],
        "Attempt": row["plan"]["token"],
        "Release": row["release"],
        "Job": row["job"],
    }


def token(row, verb):
    return stack_name(row) + "-" + verb


class Stacks:
    def __init__(self, client, config):
        self.cf, self.cfg = client, config

    def identity(self, row, arn):
        prefix = "arn:aws:cloudformation:" + REGION + ":" + self.cfg["ACCOUNT"] + ":stack/"
        require(
            re.fullmatch(
                re.escape(prefix + stack_name(row)) + r"/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", arn
            )
            and row.get("stack", arn) == arn,
            "foreign-stack",
        )
        return arn

    def create(self, row):
        body = template(row["plan"], self.cfg["SIGNER"])
        require(digest(body) == row["plan"]["template"], "template")
        reply = self.cf.create_stack(
            StackName=stack_name(row),
            TemplateBody=canonical(body),
            OnFailure="ROLLBACK",
            TimeoutInMinutes=8,
            ClientRequestToken=token(row, "create"),
            RoleARN=self.cfg["SERVICE"],
            ResourceTypes=TYPES,
            Tags=[{"Key": k, "Value": v} for k, v in tags(row).items()],
        )
        return self.identity(row, reply["StackId"])

    def events(self, row, arn):
        args = {"StackName": arn}
        events = []
        for _ in range(12):
            reply = self.cf.describe_stack_events(**args)
            events.extend(reply["StackEvents"])
            if not reply.get("NextToken"):
                break
            args["NextToken"] = reply["NextToken"]
        else:
            raise ValueError("event pagination")
        require(events and all(e["StackId"] == arn for e in events), "foreign-event")
        require(not any(e["ResourceStatus"] == "DELETE_SKIPPED" for e in events), "retained-resource")
        return events

    @staticmethod
    def marker(events, arn, row, status, verb):
        require(
            any(
                e["ResourceType"] == "AWS::CloudFormation::Stack"
                and e.get("PhysicalResourceId") == arn
                and e.get("ClientRequestToken") == token(row, verb)
                and e["ResourceStatus"] == status
                for e in events
            ),
            "stack-event",
        )

    def lookup(self, row):
        name = self.identity(row, row["stack"]) if row.get("stack") else stack_name(row)
        try:
            result = self.cf.describe_stacks(StackName=name)
        except ClientError as exc:
            if "stack" not in row and exc.response["Error"]["Code"] == "ValidationError":
                return None
            raise
        require(len(result["Stacks"]) == 1 and not result.get("NextToken"), "ambiguous-stack")
        stack = result["Stacks"][0]
        arn = self.identity(row, stack["StackId"])
        require(
            stack["StackName"] == stack_name(row)
            and stack.get("RoleARN") == self.cfg["SERVICE"]
            and not stack.get("ParentId")
            and not stack.get("LastUpdatedTime")
            and {t["Key"]: t["Value"] for t in stack["Tags"]} == tags(row),
            "stack-identity",
        )
        body = self.cf.get_template(StackName=arn, TemplateStage="Original")["TemplateBody"]
        body = json.loads(body) if isinstance(body, str) else body
        require(
            digest(body) == row["plan"]["template"] and body == template(row["plan"], self.cfg["SIGNER"]),
            "template",
        )
        return stack

    def identify(self, row):
        stack = self.lookup(row)
        if stack is None:
            return "unknown", None, None
        arn, status = stack["StackId"], stack["StackStatus"]
        if status in ("CREATE_IN_PROGRESS", "ROLLBACK_IN_PROGRESS"):
            return "pending", arn, None
        if status not in ("CREATE_COMPLETE", "ROLLBACK_COMPLETE"):
            return "failed", arn, None
        events = self.events(row, arn)
        self.marker(events, arn, row, "CREATE_IN_PROGRESS", "create")
        if status == "ROLLBACK_COMPLETE":
            return "rolled-back", arn, None
        self.marker(events, arn, row, "CREATE_COMPLETE", "create")
        net = {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}
        require(net.keys() == OUTPUTS.keys() and net["BUCKET"] == "dg50-" + row["plan"]["token"], "outputs")
        for key, prefix in (("VPC", "vpc"), ("SUBNET", "subnet"), ("GROUP", "sg"), ("ENDPOINT", "vpce")):
            require(re.fullmatch(prefix + "-[0-9a-f]{17}", net[key]), "network-id")
        require(row.get("network", net) == net, "replaced-network")
        return "ready", arn, net

    def delete(self, row):
        self.cf.delete_stack(
            StackName=self.identity(row, row["stack"]), ClientRequestToken=token(row, "delete")
        )

    def deletion(self, row):
        # Names may disappear before the caller sees the response, and may later be reused.
        arn = self.identity(row, row["stack"])
        stack = self.lookup(row)
        state = stack["StackStatus"]
        if state == "DELETE_COMPLETE":
            events = self.events(row, arn)
            self.marker(events, arn, row, "CREATE_IN_PROGRESS", "create")
            self.marker(events, arn, row, state, "delete")
            return "complete"
        return "failed" if state == "DELETE_FAILED" else "pending"
