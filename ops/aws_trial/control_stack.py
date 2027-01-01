"""Generate the fixed, owner-reviewed controller. Generation performs no AWS operations."""

import json
import re

from authority import SHA, canonical, digest, fields, require
from build_stack import (
    DRAFTS,
    REGION,
    att,
    check_values,
    ref,
    resource,
    role,
    rule,
)
from trial_stack import TYPES

NAME = "DG50-Control"
CN = "demiglace-aws-trial"
FEATURE = "DG50-Synthetic-WPF"
WORKER = NAME + "-Worker"
GUARD = NAME + "-Guardian"
SPEC_KEYS = ("account", "anchor", "ami", "zone", "kit", "size")
STAGING_BUCKET = "dg50-artifacts-"


def validate(spec):
    fields(spec, *SPEC_KEYS)
    account = spec["account"]
    require(re.fullmatch("[0-9]{12}", account), "account")
    require(
        re.fullmatch(
            f"arn:aws:rolesanywhere:{REGION}:{account}:trust-anchor/"
            r"[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}",
            spec["anchor"],
        ),
        "trust-anchor",
    )
    require(
        re.fullmatch(r"ami-[a-f0-9]{17}", spec["ami"]) and re.fullmatch(REGION + "[a-z]", spec["zone"]),
        "catalog",
    )
    require(
        re.fullmatch(SHA, spec["kit"]) and type(spec["size"]) is int and 0 < spec["size"] < 120 * 1024 * 1024,
        "fixture",
    )


def prefix(account):
    return digest([account, REGION, NAME])[:12]


def assume_role(account, name):
    return f"arn:aws:iam::{account}:role/{NAME}-{name}"


def regional(account, service):
    return f"arn:aws:{service}:{REGION}:{account}:"


def table_allow(*keys):
    return rule(
        "dynamodb:PutItem",
        att("Ledger"),
        **{
            "ForAllValues:StringLike": {"dynamodb:LeadingKeys": list(keys)},
            "Null": {"dynamodb:LeadingKeys": "false"},
        },
    )


def delegated_policy(spec, kind):
    text = (DRAFTS / (kind + "-policy.draft.json")).read_text(encoding="utf-8")
    values = {
        "REGION": REGION,
        "ACCOUNT_ID": spec["account"],
        "AMI_ID": spec["ami"],
        "INSTANCE_ID": "*",
        "ROOT_VOLUME_ID": "*",
        "INSTANCE_TYPE": "t3.medium",
        "PROJECT_VALUE": FEATURE,
    }
    for tag in ("Subnet", "Group", "Run", "Attempt", "Expires"):
        key = {"Subnet": "SUBNET_ID", "Group": "SG_ID"}.get(tag, tag.upper() + "_VALUE")
        values[key] = "${aws:PrincipalTag/" + tag + "}"
    for old, new in values.items():
        text = text.replace(old, new)
    statements = json.loads(text)["Statement"]
    for item in statements:
        # The session policy supplies the job-specific time ceiling. The reclaim role must outlive it.
        item["Condition"].pop("DateLessThan", None)
    return statements


def delegated(spec, caller, statements, extra=()):
    account = spec["account"]
    tags = ["Project", "Run", "Attempt", "Expires", *extra]
    tag_conditions = {
        "StringEquals": {"aws:RequestTag/Project": FEATURE},
        "StringLike": {
            "aws:RequestTag/Attempt": prefix(account) + "?" * 20,
            "aws:RequestTag/Run": "?" * 32,
            "aws:RequestTag/Expires": "?*",
            **{"aws:RequestTag/" + key: "?*" for key in extra},
        },
        "ForAllValues:StringEquals": {"aws:TagKeys": tags},
    }
    # TagSession does not provide sts:RoleSessionName. Both authorizations must still bind the same tags.
    assume = {
        **tag_conditions,
        "StringEquals": {
            **tag_conditions["StringEquals"],
            "sts:RoleSessionName": "dg50-${aws:RequestTag/Attempt}",
        },
    }
    principal = {"AWS": att(caller)}
    r = role(principal, statements, assume)
    r["Properties"]["AssumeRolePolicyDocument"]["Statement"].append(
        {"Effect": "Allow", "Principal": principal, "Action": "sts:TagSession", "Condition": tag_conditions}
    )
    return r


def service_permissions(spec, bucket):
    region = {"aws:RequestedRegion": REGION}
    acct = spec["account"]
    ec = regional(acct, "ec2")
    objects = [
        ec + key + "/*"
        for key in ("vpc", "subnet", "route-table", "security-group", "vpc-endpoint", "security-group-rule")
    ]
    authored = dict(region, **{"aws:ResourceTag/Project": FEATURE})
    bound = {"StringEquals": authored, "StringLike": {"aws:ResourceTag/Attempt": prefix(acct) + "?" * 20}}
    new = ["CreateVpc", "CreateSubnet", "CreateRouteTable", "CreateSecurityGroup", "CreateVpcEndpoint"]
    return [
        rule(
            [
                "ec2:Describe" + k
                for k in (
                    "Vpcs",
                    "VpcAttribute",
                    "Subnets",
                    "RouteTables",
                    "SecurityGroups",
                    "SecurityGroupRules",
                    "VpcEndpoints",
                    "VpcEndpointServices",
                    "Tags",
                    "AvailabilityZones",
                    "NetworkInterfaces",
                    "AccountAttributes",
                )
            ],
            "*",
            StringEquals=region,
        ),
        rule(["ec2:" + k for k in new], objects, StringEquals=region),
        rule("ec2:CreateTags", objects, StringEquals=dict(region, **{"ec2:CreateAction": new})),
        rule(
            [
                "ec2:" + k
                for k in (
                    "DeleteVpc",
                    "DeleteSubnet",
                    "DeleteSecurityGroup",
                    "DeleteRouteTable",
                    "DeleteVpcEndpoints",
                    "ModifyVpcAttribute",
                    "ModifySubnetAttribute",
                    "AssociateRouteTable",
                    "DisassociateRouteTable",
                    "AuthorizeSecurityGroupEgress",
                    "RevokeSecurityGroupEgress",
                    "ModifyVpcEndpoint",
                    "CreateTags",
                    "DeleteTags",
                )
            ],
            objects,
            **bound,
        ),
        rule(["s3:CreateBucket", "s3:GetBucketLocation"], bucket, StringEquals=region),
        rule(
            [
                "s3:" + k
                for k in (
                    "GetBucketPolicy",
                    "PutBucketPolicy",
                    "DeleteBucketPolicy",
                    "GetBucketPublicAccessBlock",
                    "PutBucketPublicAccessBlock",
                    "GetBucketOwnershipControls",
                    "PutBucketOwnershipControls",
                    "GetEncryptionConfiguration",
                    "PutEncryptionConfiguration",
                    "GetBucketTagging",
                    "PutBucketTagging",
                    "GetBucketVersioning",
                    "GetBucketAcl",
                    "ListBucket",
                    "DeleteBucket",
                    "TagResource",
                    "ListTagsForResource",
                )
            ],
            bucket,
            StringEquals=dict(region, **{"aws:ResourceAccount": acct}),
        ),
    ]


def workflows():
    def call(fn, seconds):
        return {"Type": "Task", "Resource": "${" + fn + "}", "TimeoutSeconds": seconds, "End": True}

    child = {
        "StartAt": "Choose",
        "TimeoutSeconds": 260,
        "States": {
            "Choose": {
                "Type": "Choice",
                "Choices": [
                    {"Variable": "$.step", "StringEquals": s, "Next": t}
                    for s, t in (("setup", "Setup"), ("launch", "Launch"))
                ],
                "Default": "Refused",
            },
            "Refused": {"Type": "Fail"},
            "Setup": call("Setup", 235),
            "Launch": call("Launch", 90),
        },
    }
    catch = [{"ErrorEquals": ["States.ALL"], "ResultPath": None, "Next": "Pause"}]
    states = {
        "Observe": {
            "Type": "Task",
            "Resource": "${Monitor}",
            "TimeoutSeconds": 80,
            "Parameters": {"job.$": "$.job"},
            "ResultPath": "$.outcome",
            "Next": "Select",
            "Catch": catch,
        },
        "Select": {
            "Type": "Choice",
            "Choices": [
                {"Variable": "$.outcome", "StringEquals": s, "Next": t}
                for s, t in (
                    ("setup", "Delegate"),
                    ("launch", "Delegate"),
                    ("done", "Verified"),
                    ("hold", "NeedsOwner"),
                )
            ],
            "Default": "Pause",
        },
        "Delegate": {
            "Type": "Task",
            "Resource": "arn:aws:states:::states:startExecution",
            "Parameters": {
                "StateMachineArn": "${Worker}",
                "Name.$": "States.Format('{}-{}', $.outcome, $.job)",
                "Input": {"job.$": "$.job", "step.$": "$.outcome"},
            },
            "ResultPath": None,
            "Next": "Pause",
            "Catch": catch,
        },
        "Pause": {"Type": "Wait", "Seconds": 12, "Next": "Observe"},
        "Verified": {"Type": "Succeed"},
        "NeedsOwner": {"Type": "Fail", "Error": "RecoveryRequired"},
    }
    return child, {"StartAt": "Observe", "TimeoutSeconds": 2400, "States": states}


def machine_role(spec):
    trust = {
        "ArnEquals": {"aws:SourceArn": spec["anchor"]},
        "StringEquals": {"aws:PrincipalTag/x509Subject/CN": CN, "aws:SourceAccount": spec["account"]},
    }
    item = role(
        {"Service": "rolesanywhere.amazonaws.com"},
        [rule("lambda:InvokeFunction", att("Request"))],
        trust,
        RoleName=NAME + "-Machine",
    )
    item["Properties"]["AssumeRolePolicyDocument"]["Statement"][0]["Action"] = [
        "sts:AssumeRole",
        "sts:TagSession",
        "sts:SetSourceIdentity",
    ]
    return item


def build(spec, code_hash):
    validate(spec)
    require(re.fullmatch(SHA, code_hash), "package")
    acct = spec["account"]
    ns = prefix(acct)
    secure = {"Bool": {"aws:SecureTransport": "true"}, "StringEquals": {"aws:ResourceAccount": acct}}
    bucket = "arn:aws:s3:::dg50-" + ns + "?" * 20
    artifacts = STAGING_BUCKET + acct
    stack = regional(acct, "cloudformation") + "stack/DG50-T-" + ns + "?" * 20 + "/*"
    region = {"StringEquals": {"aws:RequestedRegion": REGION}}
    state = regional(acct, "states") + "stateMachine:"
    guard_access = rule(
        "states:DescribeExecution", regional(acct, "states") + "execution:" + GUARD + ":guard-" + "?" * 32
    )
    roles = {key: assume_role(acct, key) for key in ("Service", "Sender", "Launch", "Reaper")}
    service = roles["Service"]
    r = {}
    r["Ledger"] = resource(
        "DynamoDB::Table",
        TableName=NAME,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": "k", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "k", "KeyType": "HASH"}],
        DeletionProtectionEnabled=True,
    )
    r["Vault"] = private_bucket("dg50-evidence-" + acct)
    for item in ("Ledger", "Vault"):
        r[item].update(DeletionPolicy="Retain", UpdateReplacePolicy="Retain")
    r["Service"] = role(
        {"Service": "cloudformation.amazonaws.com"},
        service_permissions(spec, bucket),
        RoleName=NAME + "-Service",
    )
    read = rule(["dynamodb:GetItem", "dynamodb:ConditionCheckItem"], att("Ledger"))
    worker = table_allow("trial/*")
    shared = table_allow("trial/*", "control")
    start = rule("states:StartExecution", state + GUARD)
    check = rule(
        ["cloudformation:DescribeStacks", "cloudformation:DescribeStackEvents", "cloudformation:GetTemplate"],
        stack,
    )
    assume = ["sts:AssumeRole", "sts:TagSession"]
    inventory, *delete_rules = delegated_policy(spec, "recovery")
    vault = {"Fn::Join": ["", [att("Vault"), "/*"]]}
    write = rule("s3:PutObject", vault, Null={"s3:if-none-match": "false"}, **secure)
    verify = rule("s3:GetObject", vault, **secure)
    stock = rule("s3:ListBucket", bucket, **secure)
    rights = {
        "Owner": [
            read,
            table_allow("control", "grant/*", "revoked/*", "trial/*"),
            start,
            rule(
                "states:DescribeExecution",
                regional(acct, "states") + "execution:" + GUARD + ":recover-*-" + "?" * 32,
            ),
        ],
        "Request": [
            read,
            shared,
            start,
            rule(
                "s3:GetObject", {"Fn::Join": ["", [att("Vault"), "/" + "?" * 32 + "/result.json"]]}, **secure
            ),
        ],
        "Provision": [
            read,
            worker,
            write,
            verify,
            guard_access,
            rule(
                "iam:PassRole", service, StringEquals={"iam:PassedToService": "cloudformation.amazonaws.com"}
            ),
            rule(
                "cloudformation:CreateStack",
                stack,
                StringEquals={"cloudformation:RoleArn": service},
                Null={"cloudformation:ResourceTypes": "false"},
                **{"ForAllValues:StringEquals": {"cloudformation:ResourceTypes": TYPES}},
            ),
        ],
        "Sender": [
            read,
            worker,
            check,
            stock,
            guard_access,
            rule(assume, roles["Launch"]),
            rule(
                [
                    "ec2:Describe" + c
                    for c in (
                        "Images",
                        "Subnets",
                        "SecurityGroups",
                        "RouteTables",
                        "VpcEndpoints",
                        "InstanceTypeOfferings",
                    )
                ],
                "*",
                **region,
            ),
            rule("s3:GetObjectVersion", "arn:aws:s3:::" + artifacts + "/fixture.zip", **secure),
            rule("s3:GetObject", bucket + "/kit.zip", **secure),
            rule("s3:PutObject", bucket + "/kit.zip", Null={"s3:if-none-match": "false"}, **secure),
        ],
        "Monitor": [
            read,
            shared,
            check,
            stock,
            inventory,
            write,
            verify,
            rule("cloudformation:DeleteStack", stack),
            rule(assume + ["iam:SimulatePrincipalPolicy"], roles["Reaper"]),
            rule(["s3:GetBucketVersioning", "s3:ListBucketMultipartUploads"], bucket, **secure),
            rule(
                ["s3:GetObject", "s3:DeleteObject"], [bucket + "/kit.zip", bucket + "/result.json"], **secure
            ),
        ],
    }
    common = {"TABLE": ref("Ledger"), "RELEASE": "pending", "ACCOUNT": acct}
    cfg = dict(
        common,
        PROJECT=FEATURE,
        PREFIX=ns,
        SIGNER=roles["Sender"],
        SERVICE=service,
        GUARD=state + GUARD,
        AMI=spec["ami"],
        ZONE=spec["zone"],
        KIT=spec["kit"],
        SIZE=str(spec["size"]),
        VAULT=ref("Vault"),
    )
    config = {
        "Owner": dict(common, GUARD=state + GUARD),
        "Request": dict(common, GUARD=state + GUARD, VAULT=ref("Vault")),
        "Provision": cfg,
        "Monitor": dict(cfg, REAPER=roles["Reaper"]),
        "Sender": dict(cfg, LAUNCH=roles["Launch"], ARTIFACTS=artifacts, KIT_VERSION=ref("KitVersion")),
    }
    limits = {
        "Provision": (1024, 220),
        "Owner": (256, 25),
        "Request": (256, 25),
        "Sender": (1024, 80),
        "Monitor": (768, 70),
    }
    for key, grants in rights.items():
        r[key + "Role"] = role({"Service": "lambda.amazonaws.com"}, grants, RoleName=NAME + "-" + key)
        memory, timeout = limits[key]
        r[key] = resource(
            "Lambda::Function",
            FunctionName=NAME + "-" + key,
            Runtime="python3.13",
            Handler="handlers." + key.lower(),
            Role=att(key + "Role"),
            MemorySize=memory,
            Timeout=timeout,
            Environment={"Variables": config[key]},
            Code={"S3Bucket": artifacts, "S3Key": "control.zip", "S3ObjectVersion": ref("CodeVersion")},
        )
    r["Launch"] = delegated(spec, "SenderRole", delegated_policy(spec, "launch"), ("Subnet", "Group"))
    r["Reaper"] = delegated(spec, "MonitorRole", delete_rules)
    for name in ("Launch", "Reaper"):
        r[name]["Properties"]["RoleName"] = NAME + "-" + name
    child, guard = workflows()
    for logical, name, definition, links, permissions in [
        (
            "Worker",
            WORKER,
            child,
            {"Setup": att("Provision"), "Launch": att("Sender")},
            [rule("lambda:InvokeFunction", [att("Provision"), att("Sender")])],
        ),
        (
            "Guardian",
            GUARD,
            guard,
            {"Monitor": att("Monitor"), "Worker": ref("Worker")},
            [rule("lambda:InvokeFunction", att("Monitor")), rule("states:StartExecution", ref("Worker"))],
        ),
    ]:
        trust = {"StringEquals": {"aws:SourceAccount": acct}, "ArnEquals": {"aws:SourceArn": state + name}}
        r[logical + "Role"] = role({"Service": "states.amazonaws.com"}, permissions, trust)
        r[logical] = resource(
            "StepFunctions::StateMachine",
            StateMachineName=name,
            StateMachineType="STANDARD",
            RoleArn=att(logical + "Role"),
            DefinitionString=canonical(definition),
            DefinitionSubstitutions=links,
        )
    r["Machine"] = machine_role(spec)
    r["Profile"] = resource(
        "RolesAnywhere::Profile", Name=NAME, Enabled=True, DurationSeconds=900, RoleArns=[att("Machine")]
    )
    release = digest([code_hash, spec, r])
    for key in rights:
        r[key]["Properties"]["Environment"]["Variables"]["RELEASE"] = release
    out = {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Description": "Demiglace #50 synthetic trial control",
        "Parameters": {k: {"Type": "String", "MinLength": 1} for k in ("CodeVersion", "KitVersion")},
        "Resources": r,
        "Outputs": {
            k: {"Value": v}
            for k, v in {
                "Release": release,
                "Request": att("Request"),
                "Machine": att("Machine"),
                "Anchor": spec["anchor"],
                "Profile": att("Profile", "ProfileArn"),
            }.items()
        },
    }
    check_values(out)
    require(len(canonical(out)) <= 51200, "template-length")
    return out


def private_bucket(name):
    return resource(
        "S3::Bucket",
        BucketName=name,
        VersioningConfiguration={"Status": "Enabled"},
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": True,
            "BlockPublicPolicy": True,
            "IgnorePublicAcls": True,
            "RestrictPublicBuckets": True,
        },
        BucketEncryption={
            "ServerSideEncryptionConfiguration": [
                {"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}
            ]
        },
        OwnershipControls={"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]},
    )
