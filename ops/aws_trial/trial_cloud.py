"""Trusted AWS adapter. No AWS credentials, template fragments or prices come from a job request."""

import re
from copy import deepcopy
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import boto3
import launch
import quote
import watch
from authority import canonical, digest, require
from botocore.config import Config
from build_stack import ADDRESS, REGION
from trial_stack import Stacks, template
from trial_storage import Storage

SINGLE = Config(
    retries={"total_max_attempts": 1}, ignore_configured_endpoint_urls=True, connect_timeout=3, read_timeout=6
)
S3 = SINGLE.merge(
    Config(
        signature_version="s3v4",
        s3={"addressing_style": "virtual"},
        request_checksum_calculation="when_required",
        read_timeout=25,
    )
)
GUEST = (Path(__file__).parent / "guest.ps1").read_text(encoding="ascii")


def api(name, **kwargs):
    return boto3.client(name, region_name=REGION, config=S3 if name == "s3" else SINGLE, **kwargs)


def estimate(prices):
    # Two workflows, a quote download and durable evidence exceed the manual observer's allowances.
    copy = deepcopy(prices)
    for service, key, units in (
        ("AmazonStates", "StateTransition", 2000),
        ("AWSLambda", "Request", 350),
        ("AWSLambda", "Lambda-GB-Second", 3200),
        ("AmazonDynamoDB", "WriteRequestUnits", 1500),
        ("AmazonDynamoDB", "ReadRequestUnits", 5000),
    ):
        entry = copy["services"][service]["rates"][key]
        entry["units"] = max(entry["units"], units)
    return quote.estimate(copy)["reserved"]


def env(row, cfg):
    plan = row["plan"]
    return dict(
        row["network"],
        ACCOUNT=cfg["ACCOUNT"],
        ATTEMPT=plan["token"],
        PROJECT=plan["project"],
        RUN=plan["run"],
        AMI=plan["ami"],
        ADDRESS=ADDRESS,
        DIGEST=plan["kit"],
        ZONE=plan["zone"],
        RANGES=",".join(plan["s3"]),
    )


def scope(row):
    plan = row["plan"]
    return {
        "Project": plan["project"],
        "Run": plan["run"],
        "Attempt": plan["token"],
        "Expires": str(row["deadline"]),
    }


def session(row, role, tags, statements):
    policy = canonical({"Version": "2012-10-17", "Statement": statements})
    require(len(policy) <= 2048, "session-policy")
    args = {
        "RoleArn": role,
        "RoleSessionName": "dg50-" + row["plan"]["token"],
        "Policy": policy,
        "DurationSeconds": 900,
        "Tags": [{"Key": k, "Value": v} for k, v in tags.items()],
    }
    creds = api("sts").assume_role(**args)["Credentials"]
    return api(
        "ec2",
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
    )


def request_client(row, cfg):
    net = row["network"]
    cutoff = datetime.fromtimestamp(row["start"] + 600, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    tags = dict(scope(row), Subnet=net["SUBNET"], Group=net["GROUP"])
    return session(
        row,
        cfg["LAUNCH"],
        tags,
        [
            {
                "Effect": "Allow",
                "Action": ["ec2:RunInstances", "ec2:CreateTags"],
                "Resource": "*",
                "Condition": {"DateLessThan": {"aws:CurrentTime": cutoff}},
            }
        ],
    )


def reclaim_client(row, cfg, ids):
    statements = []
    for action, kind, prefix, value in (
        ("TerminateInstances", "instance", "i", ids["vm"]),
        ("DeleteVolume", "volume", "vol", ids["disk"]),
    ):
        require(re.fullmatch(prefix + "-[a-f0-9]{17}", value), "resource-id")
        arn = f"arn:aws:ec2:{REGION}:{cfg['ACCOUNT']}:{kind}/{value}"
        statements.append({"Effect": "Allow", "Action": "ec2:" + action, "Resource": arn})
    return session(row, cfg["REAPER"], scope(row), statements)


PROBE_ID = "0123456789abcdef0"


def check_reaper(row, cfg):
    iam = api("iam")
    tags = scope(row)
    for op, kind in (("TerminateInstances", "instance/i-"), ("DeleteVolume", "volume/vol-")):
        action = "ec2:" + op
        target = f"arn:aws:ec2:{REGION}:{cfg['ACCOUNT']}:{kind}{PROBE_ID}"
        for same in (True, False):
            ctx = {"aws:RequestedRegion": REGION}
            ctx.update({"aws:PrincipalTag/" + k: v for k, v in tags.items()})
            ctx.update({"aws:ResourceTag/" + k: v for k, v in tags.items()})
            if not same:
                ctx["aws:ResourceTag/Attempt"] = "other"
            resp = iam.simulate_principal_policy(
                PolicySourceArn=cfg["REAPER"],
                ActionNames=[action],
                ResourceArns=[target],
                ContextEntries=[
                    {"ContextKeyName": k, "ContextKeyValues": [v], "ContextKeyType": "string"}
                    for k, v in ctx.items()
                ],
            )
            results = resp.get("EvaluationResults", [])
            require(len(results) == 1 and not resp.get("IsTruncated"), "recovery-policy")
            verdict = results[0]
            expected = ("allowed",) if same else ("implicitDeny", "explicitDeny")
            # The aggregate EvalResourceName may be an ARN template, not the requested resource.
            resources = verdict.get("ResourceSpecificResults", [verdict])
            require(
                verdict.get("EvalActionName", "").lower() == action.lower()
                and not verdict.get("MissingContextValues")
                and verdict.get("EvalDecision") in expected
                and len(resources) == 1
                and resources[0].get("EvalResourceName") == target
                and not resources[0].get("MissingContextValues")
                and (
                    "ResourceSpecificResults" not in verdict
                    or resources[0].get("EvalResourceDecision") == verdict["EvalDecision"]
                ),
                "recovery-policy",
            )


class Cloud:
    def __init__(self, cfg, context):
        self.cfg = cfg
        self.context = context
        self.stacks = Stacks(api("cloudformation"), cfg)
        self.storage = Storage(api("s3"), cfg)
        self.ec = api("ec2")

    def check_guard(self, row):
        machine = self.cfg["GUARD"]
        name = "guard-" + row["job"]
        arn = machine.replace(":stateMachine:", ":execution:") + ":" + name
        state = api("stepfunctions").describe_execution(executionArn=arn)
        require(
            state["status"] == "RUNNING"
            and state["executionArn"] == arn
            and state["stateMachineArn"] == machine
            and state["name"] == name
            and state["input"] == canonical({"job": row["job"]}),
            "guard-inactive",
        )

    def plan(self, row):
        cfg = self.cfg
        prices = quote.collect()
        self.storage.seal(row["job"] + "/quote.json", canonical(prices).encode())
        require(self.context.get_remaining_time_in_millis() > 15000, "setup-time")
        plan = {
            "token": cfg["PREFIX"] + digest([row["grant"], row["job"], row["release"]])[:20],
            "project": cfg["PROJECT"],
            "run": row["job"],
            "zone": cfg["ZONE"],
            "ami": cfg["AMI"],
            "kit": cfg["KIT"],
            "size": int(cfg["SIZE"]),
            "progressRequired": True,
            "observationRequired": True,
            "runtimeRequired": True,
            "movieRequired": True,
            "s3": prices["s3"],
            "priced": prices["issued"],
            "priceHash": digest(prices),
            "yen": estimate(prices),
        }
        plan["template"] = digest(template(plan, cfg["SIGNER"]))
        return plan

    def create(self, row):
        return self.stacks.create(row)

    def identify(self, row):
        return self.stacks.identify(row)

    def inventory(self, row):
        result = watch.scan(self.ec, row["deadline"], row.get("ids"), env(row, self.cfg))
        if result[0] in ("empty", "absent"):
            require(
                not watch.matches(
                    self.ec.describe_network_interfaces, "NetworkInterfaces", "vpc-id", row["network"]["VPC"]
                ),
                "foreign-interface",
            )
        return result

    def check_reaper_policy(self, row):
        check_reaper(row, self.cfg)

    def check_reaper_session(self, row):
        reclaim_client(row, self.cfg, {"vm": "i-" + PROBE_ID, "disk": "vol-" + PROBE_ID})

    def stage(self, row):
        require(self.identify(row)[0] == "ready" and not self.storage.keys(row), "not-pristine")
        e = env(row, self.cfg)
        launch.check_catalog(self.ec, e)
        # The standalone, stills-only runner shares the bootstrap but has no movie approval.
        require(row["plan"].get("movieRequired") is True and GUEST.count("$film = $false") == 1, "film-mode")
        args = launch.parameters(row["deadline"], e, GUEST.replace("$film = $false", "$film = $true"))
        client = request_client(row, self.cfg)
        launch.dry(client, args, "DryRunOperation")
        launch.dry(client, dict(args, InstanceType="t3.large"), "UnauthorizedOperation")
        self.storage.stage(row)
        require(self.context.get_remaining_time_in_millis() > 12000, "stage-time")
        return (client, args), sha256(args["UserData"]).hexdigest()

    def send(self, spec):
        client, args = spec
        client.run_instances(**args)

    def protect_result(self, row):
        return self.storage.protect_result(row)

    def check_reclaim(self, row, action):
        ids = row["ids"]
        client = reclaim_client(row, self.cfg, ids)
        if action == "terminate":
            fn, args = client.terminate_instances, {"InstanceIds": [ids["vm"]]}
        else:
            require(action == "removeDisk", "action")
            fn, args = client.delete_volume, {"VolumeId": ids["disk"]}
        watch.dry_delete(fn, args)
        require(self.context.get_remaining_time_in_millis() > 10500, "low-time")
        return lambda: fn(**args)

    def preserve(self, row):
        return self.storage.preserve(row)

    def empty(self, row):
        self.storage.empty(row)

    def before_delete(self, row, rollback):
        status, arn, _ = self.identify(row)
        require(arn == row["stack"] and status == ("rolled-back" if rollback else "ready"), "stack-changed")
        if not rollback:
            require(
                self.inventory(row)[0] == ("empty" if row.get("sent") else "absent")
                and not self.storage.keys(row),
                "not-empty",
            )
        require(self.context.get_remaining_time_in_millis() > 11000, "cleanup-time")

    def delete_stack(self, row):
        self.stacks.delete(row)

    def deletion(self, row):
        return self.stacks.deletion(row)
