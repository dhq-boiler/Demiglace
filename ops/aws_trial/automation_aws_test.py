"""Service-model and synthetic infrastructure checks. No sockets or operator credentials."""

import json
import os
import re
import socket
import unittest
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import boto3
import control_stack as cs
import handlers
import operator_test
import trial_cloud as tc
import trial_stack as ts
from authority import Contended, Dynamo, Refused, Trial, canonical, digest
from automation_test import APPROVAL, JOB, NOW, PIN, REQUEST, TERMS
from botocore import xform_name
from botocore.exceptions import ClientError
from botocore.session import Session
from botocore.validate import validate_parameters
from build_stack import ADDRESS, REGION
from stack_test import AMI, DISK, EP, NIC, SG, SUB, VM, VPC
from trial_storage import KIT, RESULT, Storage, checksum

ACCOUNT = "123456789012"
ANCHOR = (
    "arn:aws:rolesanywhere:ap-northeast-1:" + ACCOUNT + ":trust-anchor/01234567-0000-0000-0000-0123456789ab"
)
ZIP = b"synthetic fixture only"
SPEC = {
    "account": ACCOUNT,
    "anchor": ANCHOR,
    "zone": "ap-northeast-1a",
    "ami": AMI,
    "kit": sha256(ZIP).hexdigest(),
    "size": len(ZIP),
}
PREFIX = cs.prefix(ACCOUNT)
TOKEN = PREFIX + digest([APPROVAL, JOB, PIN])[:20]
CFG = dict(
    ACCOUNT=ACCOUNT,
    PROJECT=cs.FEATURE,
    TABLE=cs.NAME,
    KIT=SPEC["kit"],
    SIZE=str(len(ZIP)),
    AMI=AMI,
    ZONE=SPEC["zone"],
    RELEASE=PIN,
    PREFIX=PREFIX,
    AWS_REGION=REGION,
    VAULT="dg50-evidence-" + ACCOUNT,
    ARTIFACTS="dg50-artifacts-" + ACCOUNT,
    KIT_VERSION="fixture-version",
    GUARD=cs.regional(ACCOUNT, "states") + "stateMachine:" + cs.GUARD,
    **{
        k: cs.assume_role(ACCOUNT, v)
        for k, v in (("LAUNCH", "Launch"), ("SIGNER", "Sender"), ("REAPER", "Reaper"), ("SERVICE", "Service"))
    },
)
PLAN = {
    "project": cs.FEATURE,
    "token": TOKEN,
    "s3": ["52.219.0.0/20"],
    "size": len(ZIP),
    "zone": SPEC["zone"],
    "kit": SPEC["kit"],
    "ami": AMI,
    "run": JOB,
    "priced": NOW,
    "yen": 100,
}
PLAN["template"] = digest(ts.template(PLAN, CFG["SIGNER"]))
NET = {"VPC": VPC, "SUBNET": SUB, "GROUP": SG, "ENDPOINT": EP, "BUCKET": "dg50-" + TOKEN}
STACK = (
    cs.regional(ACCOUNT, "cloudformation") + "stack/DG50-T-" + TOKEN + "/12345678-1234-abcd-1234-0123456789ab"
)
ROW = {
    "plan": PLAN,
    "network": NET,
    "stack": STACK,
    "job": JOB,
    "grant": APPROVAL,
    "release": PIN,
    "phase": "preserving",
    "ids": {"vm": VM, "disk": DISK, "nic": NIC},
    "start": NOW,
    "deadline": NOW + 1800,
    "sent": NOW + 100,
    "zeros": [NOW + 400, NOW + 440],
    "charge": 100,
}
CONTEXT = SimpleNamespace(get_remaining_time_in_millis=lambda: 68000)


def error(code, operation):
    return ClientError({"Error": {"Code": code, "Message": "synthetic"}}, operation)


class Offline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sdk = Session()

    def setUp(self):
        for change in (
            patch.object(socket.socket, "connect", side_effect=AssertionError("offline only")),
            patch.dict(
                os.environ,
                dict(
                    CFG,
                    AWS_CONFIG_FILE=os.devnull,
                    AWS_SHARED_CREDENTIALS_FILE=os.devnull,
                    AWS_EC2_METADATA_DISABLED="true",
                ),
                clear=True,
            ),
        ):
            change.start()
            self.addCleanup(change.stop)
        self.row = deepcopy(ROW)

    def validate(self, service, method, kwargs):
        model = self.sdk.get_service_model(service)
        (op,) = [n for n in model.operation_names if xform_name(n) == method]
        validate_parameters(kwargs, model.operation_model(op).input_shape)


class Infrastructure(Offline):
    def setUp(self):
        super().setUp()
        self.stack = cs.build(SPEC, "a" * 64)
        self.res = self.stack["Resources"]

    def test_g1_iam_does_not_allow_operators_to_start_compute_or_set_grants(self):
        machine = self.res["Machine"]["Properties"]
        policy = machine["Policies"][0]["PolicyDocument"]["Statement"]
        self.assertEqual(
            policy,
            [
                {
                    "Effect": "Allow",
                    "Action": "lambda:InvokeFunction",
                    "Resource": {"Fn::GetAtt": ["Request", "Arn"]},
                }
            ],
        )
        (trust,) = machine["AssumeRolePolicyDocument"]["Statement"]
        self.assertEqual(trust["Principal"], {"Service": "rolesanywhere.amazonaws.com"})
        self.assertEqual(trust["Condition"]["ArnEquals"]["aws:SourceArn"], ANCHOR)
        self.assertEqual(trust["Condition"]["StringEquals"]["aws:PrincipalTag/x509Subject/CN"], cs.CN)
        self.assertEqual(self.res["Profile"]["Properties"]["DurationSeconds"], 900)
        self.assertNotIn("grant/*", canonical(self.res["RequestRole"]))
        self.assertNotIn("iam:", canonical(self.res["RequestRole"]))
        for name in ("OwnerRole", "RequestRole", "ProvisionRole", "SenderRole", "MonitorRole"):
            item = canonical(self.res[name])
            for action in (
                "ec2:RunInstances",
                "ec2:TerminateInstances",
                "iam:Create",
                "iam:Attach",
                "s3:*",
                "iam:*",
                "states:StopExecution",
                "states:RedriveExecution",
            ):
                self.assertNotIn(action, item)
            self.assertEqual("iam:PassRole" in item, name == "ProvisionRole")
            self.assertEqual("cloudformation:CreateStack" in item, name == "ProvisionRole")
            self.assertEqual("cloudformation:DeleteStack" in item, name == "MonitorRole")

    def test_g1_only_trial_tagged_resources_and_pinned_dependencies(self):
        policies = lambda k: self.res[k]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"]
        self.assertNotIn("AdministratorAccess", canonical(self.stack))
        self.assertNotIn("demiglace-login", canonical(self.stack))
        for key in ("Launch", "Reaper"):
            for statement in policies(key):
                self.assertNotEqual(statement["Resource"], "*")
                if statement["Sid"] == "PinnedDependencies":
                    self.assertIn(AMI, canonical(statement))
                    self.assertIn("aws:PrincipalTag/Subnet", canonical(statement))
                    self.assertIn("aws:PrincipalTag/Group", canonical(statement))
                else:
                    self.assertIn(cs.FEATURE, canonical(statement))
                    self.assertIn("aws:PrincipalTag/Attempt", canonical(statement))
        for stmt in policies("Service"):
            if "ec2:Delete" in canonical(stmt):
                self.assertEqual(stmt["Condition"]["StringEquals"]["aws:ResourceTag/Project"], cs.FEATURE)
            if "s3:DeleteBucket" in canonical(stmt):
                self.assertTrue(stmt["Resource"].startswith("arn:aws:s3:::dg50-" + PREFIX))
                self.assertNotIn("s3:DeleteObject", stmt["Action"])

    def test_g1_artifacts_and_windows_catalog_are_bound_to_release(self):
        for change in (
            {"account": "111111111111"},
            {"zone": "us-east-1a"},
            {"anchor": ANCHOR + "x"},
            {"ami": "ami-*"},
            {"size": True},
            {"kit": "not-pinned"},
            {"userData": "input"},
        ):
            with self.subTest(change=change), self.assertRaises(Refused):
                cs.build(dict(SPEC, **change), PIN)
        self.assertNotEqual(cs.build(SPEC, PIN)["Outputs"]["Release"], self.stack["Outputs"]["Release"])
        self.assertLess(len(canonical(self.stack)), 51201)
        for key in ("Ledger", "Vault"):
            self.assertEqual(self.res[key]["DeletionPolicy"], "Retain")

    def test_g1_trial_has_no_iam_executable_or_public_paths(self):
        body = ts.template(PLAN, CFG["SIGNER"])
        r = body["Resources"]
        self.assertEqual(len(r), 8)
        self.assertEqual({i["Type"] for i in r.values()}, set(ts.TYPES))
        self.assertFalse(r["Subnet"]["Properties"]["MapPublicIpOnLaunch"])
        self.assertNotIn("SecurityGroupIngress", r["Group"]["Properties"])
        self.assertNotIn("LifecycleConfiguration", r["Kit"]["Properties"])
        for logical in ("Network", "Subnet", "Group", "TableRoutes", "Gateway", "Kit"):
            tags = {t["Key"]: t["Value"] for t in r[logical]["Properties"]["Tags"]}
            self.assertEqual(tags, {"Project": cs.FEATURE, "Attempt": TOKEN})
        self.assertEqual(body["Parameters"]["Zone"]["AllowedValues"], [SPEC["zone"]])
        rules = r["PrivateOnly"]["Properties"]["PolicyDocument"]["Statement"]
        for key in (
            "aws:SourceVpce",
            "aws:VpcSourceIp",
            "aws:PrincipalArn",
            "s3:if-none-match",
            "s3:authType",
        ):
            self.assertTrue(any(key in canonical(s) for s in rules if s["Effect"] == "Deny"))
        self.assertIn(CFG["SIGNER"], canonical(rules))
        with self.assertRaises(ValueError):
            ts.template(dict(PLAN, s3=["10.0.0.0/8"]), CFG["SIGNER"])

    def test_g3_standard_guardian_runs_outside_worker_no_retries(self):
        for key in ("Guardian", "Worker"):
            item = self.res[key]["Properties"]
            self.assertEqual(item["StateMachineType"], "STANDARD")
            flow = json.loads(item["DefinitionString"])
            self.assertEqual(
                set(re.findall(r"\$\{(\w+)\}", item["DefinitionString"])),
                set(item["DefinitionSubstitutions"]),
            )
            for step in flow["States"].values():
                self.assertNotIn("Retry", step)
                for k in ("Next", "Default"):
                    if k in step:
                        self.assertIn(step[k], flow["States"])
            if key == "Guardian":
                self.assertEqual(flow["StartAt"], "Observe")
                self.assertEqual(
                    flow["States"]["Delegate"]["Resource"], "arn:aws:states:::states:startExecution"
                )
                self.assertEqual(flow["States"]["Delegate"]["Catch"][0]["Next"], "Pause")
                self.assertIsNone(flow["States"]["Delegate"]["Catch"][0]["ResultPath"])
                self.assertEqual(flow["States"]["Pause"]["Next"], "Observe")

    def test_g3_session_tags_and_expiry_are_bound_and_reaper_targets_only_ids(self):
        role = MagicMock()
        role.assume_role.return_value = {
            "Credentials": {"AccessKeyId": "x", "SecretAccessKey": "y", "SessionToken": "z"}
        }
        with patch("trial_cloud.api", return_value=role):
            tc.request_client(ROW, CFG)
            tc.reclaim_client(ROW, CFG, ROW["ids"])
        calls = role.assume_role.call_args_list
        self.assertEqual(len(calls), 2)
        for call in calls:
            self.validate("sts", "assume_role", call.kwargs)
            self.assertEqual(call.kwargs["DurationSeconds"], 900)
            self.assertIn({"Key": "Attempt", "Value": TOKEN}, call.kwargs["Tags"])
        self.assertIn("DateLessThan", calls[0].kwargs["Policy"])
        self.assertIn(DISK, calls[1].kwargs["Policy"])
        self.assertIn(VM, calls[1].kwargs["Policy"])
        self.assertNotIn("*", calls[1].kwargs["Policy"])
        with self.assertRaises(Refused):
            tc.reclaim_client(ROW, CFG, dict(ROW["ids"], vm="*"))


class StackIdentity(Offline):
    def setUp(self):
        super().setUp()
        self.cf = MagicMock()
        self.stacks = ts.Stacks(self.cf, CFG)
        self.info = {
            "StackId": STACK,
            "StackName": ts.stack_name(ROW),
            "StackStatus": "CREATE_COMPLETE",
            "RoleARN": CFG["SERVICE"],
            "Tags": [{"Key": k, "Value": v} for k, v in ts.tags(ROW).items()],
            "Outputs": [{"OutputKey": k, "OutputValue": v} for k, v in NET.items()],
        }
        self.cf.describe_stacks.return_value = {"Stacks": [self.info]}
        self.cf.get_template.return_value = {"TemplateBody": canonical(ts.template(PLAN, CFG["SIGNER"]))}
        self.events = [
            {
                "StackId": STACK,
                "ResourceType": "AWS::CloudFormation::Stack",
                "PhysicalResourceId": STACK,
                "ResourceStatus": s,
                "ClientRequestToken": ts.token(ROW, s.split("_")[0].lower()),
            }
            for s in ("CREATE_IN_PROGRESS", "CREATE_COMPLETE", "DELETE_COMPLETE")
        ]
        self.cf.describe_stack_events.return_value = {"StackEvents": self.events}

    def test_g3_lost_create_can_resolve_name_only_with_evidence(self):
        self.cf.create_stack.return_value = {"StackId": STACK}
        self.row.pop("stack")
        self.row.pop("network")
        self.assertEqual(self.stacks.create(self.row), STACK)
        sent = self.cf.create_stack.call_args.kwargs
        self.validate("cloudformation", "create_stack", sent)
        self.assertNotIn("Capabilities", sent)
        self.assertEqual(sent["ResourceTypes"], ts.TYPES)
        self.assertEqual(self.stacks.identify(self.row), ("ready", STACK, NET))
        self.events[0]["ClientRequestToken"] = "different"
        with self.assertRaisesRegex(Refused, "event"):
            self.stacks.identify(self.row)

    def test_g3_foreign_stack_template_and_subnet_stop_progress(self):
        for changes in (
            {"Tags": []},
            {"StackId": STACK[:-1] + "0"},
            {"ParentId": "other"},
            {"RoleARN": CFG["LAUNCH"]},
            {"Outputs": []},
        ):
            with self.subTest(changes=changes), patch.dict(self.info, changes), self.assertRaises(Refused):
                self.stacks.identify(ROW)
        self.cf.get_template.return_value = {"TemplateBody": "{}"}
        with self.assertRaisesRegex(Refused, "template"):
            self.stacks.identify(ROW)
        self.cf.delete_stack.assert_not_called()

    def test_g5_delete_uses_exact_id_and_all_pages_require_no_skipped_resource(self):
        self.stacks.delete(ROW)
        sent = self.cf.delete_stack.call_args.kwargs
        self.validate("cloudformation", "delete_stack", sent)
        self.assertEqual(sent, {"StackName": STACK, "ClientRequestToken": ts.token(ROW, "delete")})
        self.info["StackStatus"] = "DELETE_COMPLETE"
        self.assertEqual(self.stacks.deletion(ROW), "complete")
        self.cf.describe_stacks.assert_called_once_with(StackName=STACK)
        self.cf.describe_stack_events.side_effect = [
            {"StackEvents": self.events, "NextToken": "more"},
            {"StackEvents": [dict(self.events[0], ResourceStatus="DELETE_SKIPPED")]},
        ]
        with self.assertRaisesRegex(Refused, "retained"):
            self.stacks.deletion(ROW)

    def test_g5_missing_history_or_foreign_token_cannot_prove_delete(self):
        self.info["StackStatus"] = "DELETE_COMPLETE"
        self.events[-1]["ClientRequestToken"] = "foreign"
        with self.assertRaisesRegex(Refused, "event"):
            self.stacks.deletion(ROW)
        self.cf.describe_stacks.side_effect = error("ValidationError", "DescribeStacks")
        with self.assertRaises(ClientError):
            self.stacks.deletion(ROW)


class SyntheticObjects:
    def __init__(self, test):
        self.test = test
        self.data = {(CFG["ARTIFACTS"], "fixture.zip"): ZIP}
        self.metadata = {}
        self.writes = Counter()
        self.deletes = []
        self.multipart = False
        self.versioned = False
        self.signer = boto3.Session(
            aws_access_key_id="fixture",
            aws_secret_access_key="fixture",
            aws_session_token="fixture",
            region_name=REGION,
        ).client("s3", config=tc.S3)

    def check(self, name, args):
        self.test.validate("s3", name, args)
        self.test.assertEqual(args["ExpectedBucketOwner"], ACCOUNT)

    def generate_presigned_url(self, *args, **kwargs):
        return self.signer.generate_presigned_url(*args, **kwargs)

    def put_object(self, **args):
        self.check("put_object", args)
        pair = args["Bucket"], args["Key"]
        self.test.assertEqual(args["IfNoneMatch"], "*")
        if pair in self.data:
            raise error("PreconditionFailed", "PutObject")
        raw = args["Body"]
        self.test.assertEqual(args["ChecksumSHA256"], checksum(sha256(raw).hexdigest()))
        self.data[pair] = raw
        self.metadata[pair] = args.get("Metadata", {})
        self.writes[pair] += 1

    @staticmethod
    def meta(data):
        return {
            "ContentLength": len(data),
            "ETag": '"' + sha256(data).hexdigest() + '"',
            "ChecksumSHA256": checksum(sha256(data).hexdigest()),
        }

    def head_object(self, **args):
        self.check("head_object", args)
        pair = args["Bucket"], args["Key"]
        return dict(self.meta(self.data[pair]), Metadata=self.metadata.get(pair, {}))

    def get_object(self, **args):
        self.check("get_object", args)
        pair = args["Bucket"], args["Key"]
        if args["Bucket"] == CFG["ARTIFACTS"]:
            self.test.assertEqual(args["VersionId"], CFG["KIT_VERSION"])
        raw = self.data[pair]
        if "IfMatch" in args:
            self.test.assertEqual(args["IfMatch"], self.meta(raw)["ETag"])
        return dict(self.meta(raw), Body=BytesIO(raw))

    def list_objects_v2(self, **args):
        self.check("list_objects_v2", args)
        items = [dict(Key=k, **self.meta(v)) for (b, k), v in self.data.items() if b == args["Bucket"]]
        return {"IsTruncated": False, "Contents": items, "KeyCount": len(items)}

    def get_bucket_versioning(self, **args):
        self.check("get_bucket_versioning", args)
        return {"Status": "Enabled"} if self.versioned else {}

    def list_multipart_uploads(self, **args):
        self.check("list_multipart_uploads", args)
        return {"IsTruncated": False, "Uploads": [{}] if self.multipart else []}

    def delete_object(self, **args):
        self.check("delete_object", args)
        pair = args["Bucket"], args["Key"]
        self.test.assertEqual(args["Bucket"], NET["BUCKET"])
        self.test.assertEqual(args["IfMatch"], self.meta(self.data[pair])["ETag"])
        self.deletes.append(pair)
        del self.data[pair]


def sample():
    return dict(operator_test.example(), kit=SPEC["kit"], instance=VM, attempt=TOKEN)


class Proof(Offline):
    def setUp(self):
        super().setUp()
        self.s3 = SyntheticObjects(self)
        self.files = Storage(self.s3, CFG)
        self.files.stage(self.row)
        self.bucket = NET["BUCKET"]
        self.key = self.bucket, RESULT
        self.s3.data[self.key] = canonical(sample()).encode()

    def test_g4_if_none_match_and_independent_receipt_precede_delete(self):
        proof = self.files.preserve(self.row)
        self.assertEqual(proof["result"], "observed")
        self.assertEqual(self.files.preserve(self.row), proof)
        self.assertEqual(self.s3.writes[CFG["VAULT"], JOB + "/receipt.json"], 1)
        self.assertNotIn(b"X-Amz", self.s3.data[CFG["VAULT"], JOB + "/receipt.json"])
        self.assertIn("X-Amz-SignedHeaders", self.s3.metadata[self.bucket, KIT]["return"])
        self.row["proof"] = proof
        self.files.empty(self.row)
        self.files.empty(self.row)
        self.assertEqual(set(self.s3.deletes), {(self.bucket, KIT), self.key})
        self.assertEqual(len(self.s3.deletes), 2)
        self.assertEqual(
            sha256(self.s3.data[CFG["VAULT"], JOB + "/result.json"]).hexdigest(), proof["received"]
        )

    def test_g4_bad_task_output_cannot_be_archived_or_removed(self):
        for data in (
            b"{}",
            b"x" * 360001,
            canonical(dict(sample(), instance="wrong")).encode(),
            canonical(dict(sample(), credentials="unauthorized")).encode(),
        ):
            self.s3.data[self.key] = data
            with self.assertRaises(Refused):
                self.files.preserve(self.row)
        self.assertFalse(self.s3.deletes)
        self.assertFalse(any(b == CFG["VAULT"] for b, _ in self.s3.data))

    def test_g4_images_are_available_only_after_closure_and_only_when_matched(self):
        self.row["proof"] = self.files.preserve(self.row)
        with self.assertRaisesRegex(Refused, "no-images"):
            self.files.images(self.row)
        self.row["phase"] = "closed"
        images = self.files.images(self.row)
        self.assertEqual(set(images), {"frames", "steps"})
        self.assertEqual(len(images["frames"]), 4)
        self.assertNotIn(VM, canonical(images))
        self.s3.data[CFG["VAULT"], JOB + "/result.json"] = b"replaced"
        with self.assertRaisesRegex(Refused, "archive-conflict"):
            self.files.images(self.row)

    def test_g4_unknown_changed_versioned_multipart_and_missing_archive_block_removal(self):
        self.row["proof"] = self.files.preserve(self.row)
        for patch_ in (
            {(self.bucket, "notes.txt"): b"foreign"},
            {self.key: b"replaced"},
            {(CFG["VAULT"], JOB + "/result.json"): b"different"},
        ):
            with patch.dict(self.s3.data, patch_), self.assertRaises(Refused):
                self.files.empty(self.row)
        for flag in ("multipart", "versioned"):
            with patch.object(self.s3, flag, True), self.assertRaises(Refused):
                self.files.empty(self.row)
        self.assertFalse(self.s3.deletes)

    def test_g4_error_phase_is_saved_but_never_success(self):
        self.s3.data[self.key] = canonical(
            {"ok": False, "phase": "task-check", "kit": SPEC["kit"], "instance": VM, "attempt": TOKEN}
        ).encode()
        proof = self.files.preserve(self.row)
        self.assertEqual((proof["stage"], proof["result"]), ("task-check", "guest-failed"))

    def test_g4_unknown_object_not_lost_when_kit_or_result_is_invalid(self):
        self.s3.data[self.bucket, KIT] = b"not the kit"
        with self.assertRaisesRegex(Refused, "unknown-kit"):
            self.files.preserve(self.row)
        self.assertFalse(self.s3.deletes)


class SyntheticLedger:
    def __init__(self, test):
        self.test, self.items = test, {}
        self.interrupt = False

    def get_item(self, **args):
        self.test.validate("dynamodb", "get_item", args)
        self.test.assertTrue(args["ConsistentRead"])
        key = args["Key"]["k"]["S"]
        return {"Item": deepcopy(self.items[key])} if key in self.items else {}

    def transact_write_items(self, **args):
        self.test.validate("dynamodb", "transact_write_items", args)
        pending = {}
        for command in args["TransactItems"]:
            (operation,) = command
            entry = command[operation]
            self.test.assertEqual(entry["TableName"], cs.NAME)
            item = entry.get("Item", entry.get("Key"))
            key = item["k"]["S"]
            if entry["ConditionExpression"] == "attribute_not_exists(k)":
                valid = key not in self.items
            else:
                self.test.assertEqual(entry["ConditionExpression"], "v = :expected")
                valid = self.items[key]["v"] == entry["ExpressionAttributeValues"][":expected"]
            if not valid:
                raise error("TransactionCanceledException", "TransactWriteItems")
            if operation == "Put":
                pending[key] = item
        self.items.update(deepcopy(pending))
        if self.interrupt:
            self.interrupt = False
            raise TimeoutError()


def prices():
    extra = {
        s: {"rates": {k: {"usd": "0.000001", "units": n} for k, (_, n) in ks.items()}}
        for s, ks in tc.quote.METERS.items()
    }
    extra.update(
        {
            s: {"rates": {k: {"usd": "0.000001", "unit": u} for k, u in units.items()}}
            for s, units in tc.quote.aws_total.SERVICES.items()
        }
    )
    return {
        "issued": NOW,
        "JPY": "150",
        "USD": "1",
        "s3": PLAN["s3"],
        "services": extra,
        "ec2": {
            "rates": {"t3.medium": {"usd": "0.12", "vcpu": 2, "memory": "4 GiB"}, "gp3": {"usd": "0.10"}}
        },
    }


class Integration(Offline):
    def setUp(self):
        super().setUp()
        self.clock = NOW
        self.db = SyntheticLedger(self)
        self.store = Dynamo(self.db, cs.NAME)
        self.s3 = SyntheticObjects(self)
        self.cf, self.ec, self.sts, self.iam, self.sfn = (MagicMock() for _ in range(5))
        self.sfn.describe_execution.return_value = {
            "executionArn": CFG["GUARD"].replace(":stateMachine:", ":execution:") + ":guard-" + JOB,
            "stateMachineArn": CFG["GUARD"],
            "status": "RUNNING",
            "name": "guard-" + JOB,
            "input": canonical({"job": JOB}),
        }
        self.clients = {
            "dynamodb": self.db,
            "s3": self.s3,
            "cloudformation": self.cf,
            "ec2": self.ec,
            "sts": self.sts,
            "iam": self.iam,
            "stepfunctions": self.sfn,
        }
        self.sts.assume_role.return_value = {
            "Credentials": {"AccessKeyId": "fixture", "SecretAccessKey": "fixture", "SessionToken": "fixture"}
        }
        self.iam.simulate_principal_policy.side_effect = self.evaluate
        self.events = []
        self.cf.create_stack.side_effect = self.create_stack
        self.cf.delete_stack.side_effect = self.delete_stack
        self.cf.describe_stack_events.return_value = {"StackEvents": self.events}
        self.ec.run_instances.side_effect = self.run_instances
        self.ec.terminate_instances.side_effect = self.terminate
        self.catalog()
        for change in (
            patch("time.time", side_effect=lambda: self.clock),
            patch("trial_cloud.api", side_effect=self.client),
            patch("handlers.api", side_effect=self.client),
            patch("trial_cloud.quote.collect", side_effect=prices),
        ):
            change.start()
            self.addCleanup(change.stop)

    def client(self, name, **kwargs):
        return self.clients[name]

    def evaluate(self, **args):
        self.validate("iam", "simulate_principal_policy", args)
        allow = all(x["ContextKeyValues"] != ["other"] for x in args["ContextEntries"])
        return {"EvaluationResults": [{"EvalDecision": "allowed" if allow else "implicitDeny"}]}

    def create_stack(self, **args):
        self.validate("cloudformation", "create_stack", args)
        self.cf.get_template.return_value = {"TemplateBody": args["TemplateBody"]}
        self.info = {
            "StackId": STACK,
            "StackName": args["StackName"],
            "StackStatus": "CREATE_COMPLETE",
            "RoleARN": args["RoleARN"],
            "Tags": args["Tags"],
            "Outputs": [{"OutputKey": k, "OutputValue": v} for k, v in NET.items()],
        }
        self.cf.describe_stacks.return_value = {"Stacks": [self.info]}
        for state in ("CREATE_IN_PROGRESS", "CREATE_COMPLETE"):
            self.events.append(
                {
                    "StackId": STACK,
                    "ResourceType": "AWS::CloudFormation::Stack",
                    "PhysicalResourceId": STACK,
                    "ResourceStatus": state,
                    "ClientRequestToken": args["ClientRequestToken"],
                }
            )
        raise TimeoutError("lost create")

    def delete_stack(self, **args):
        self.validate("cloudformation", "delete_stack", args)
        self.assertFalse(any(b == NET["BUCKET"] for b, k in self.s3.data))
        self.assertIn((CFG["VAULT"], JOB + "/receipt.json"), self.s3.data)
        self.assertEqual(args["StackName"], STACK)
        self.info["StackStatus"] = "DELETE_COMPLETE"
        self.events.append(
            dict(
                self.events[0],
                ResourceStatus="DELETE_COMPLETE",
                ClientRequestToken=args["ClientRequestToken"],
            )
        )
        raise TimeoutError("lost delete")

    def catalog(self):
        ec = self.ec
        ec.describe_instances.return_value = {"Reservations": []}
        ec.describe_volumes.return_value = {"Volumes": []}
        ec.describe_network_interfaces.return_value = {"NetworkInterfaces": []}
        ec.describe_addresses.return_value = {"Addresses": []}
        ec.describe_snapshots.return_value = {"Snapshots": []}
        image = {
            "ImageId": AMI,
            "State": "available",
            "Public": True,
            "Platform": "windows",
            "UsageOperation": "RunInstances:0002",
            "Architecture": "x86_64",
            "VirtualizationType": "hvm",
            "Name": "Windows_Server-2022-Japanese-Full-Base-2026.12.15",
            "ImageType": "machine",
            "PlatformDetails": "Windows",
            "RootDeviceName": "/dev/sda1",
            "RootDeviceType": "ebs",
            "EnaSupport": True,
            "BlockDeviceMappings": [
                {"DeviceName": "/dev/sda1", "Ebs": {"VolumeSize": 30, "SnapshotId": "snap-0123"}}
            ],
        }
        ec.describe_images.return_value = {"Images": [image]}
        ec.describe_subnets.return_value = {
            "Subnets": [
                {
                    "OwnerId": ACCOUNT,
                    "AvailabilityZone": SPEC["zone"],
                    "State": "available",
                    "VpcId": VPC,
                    "MapPublicIpOnLaunch": False,
                    "AssignIpv6AddressOnCreation": False,
                    "AvailableIpAddressCount": 8,
                }
            ]
        }
        ec.describe_security_groups.return_value = {
            "SecurityGroups": [
                {
                    "OwnerId": ACCOUNT,
                    "VpcId": VPC,
                    "IpPermissions": [],
                    "IpPermissionsEgress": [
                        {
                            "IpProtocol": "tcp",
                            "FromPort": 443,
                            "ToPort": 443,
                            "IpRanges": [{"CidrIp": PLAN["s3"][0]}],
                        }
                    ],
                }
            ]
        }
        ec.describe_route_tables.return_value = {
            "RouteTables": [
                {
                    "VpcId": VPC,
                    "RouteTableId": "table",
                    "Routes": [{"GatewayId": g, "State": "active"} for g in ("local", EP)],
                }
            ]
        }
        ec.describe_vpc_endpoints.return_value = {
            "VpcEndpoints": [
                {
                    "State": "available",
                    "VpcId": VPC,
                    "VpcEndpointType": "Gateway",
                    "ServiceName": "com.amazonaws." + REGION + ".s3",
                    "RouteTableIds": ["table"],
                }
            ]
        }
        ec.describe_instance_type_offerings.return_value = {"InstanceTypeOfferings": [{}]}

    def run_instances(self, **args):
        self.validate("ec2", "run_instances", args)
        if args.get("DryRun"):
            code = "DryRunOperation" if args["InstanceType"] == "t3.medium" else "UnauthorizedOperation"
            raise error(code, "RunInstances")
        self.assertEqual((args["MinCount"], args["MaxCount"], args["ClientToken"]), (1, 1, TOKEN))
        self.assertFalse(args["NetworkInterfaces"][0]["AssociatePublicIpAddress"])
        self.assertNotIn("X-Amz-", args["UserData"])
        self.assertIn(SPEC["kit"], args["UserData"])
        tags = args["TagSpecifications"][0]["Tags"]
        self.vm = {
            "InstanceId": VM,
            "ClientToken": TOKEN,
            "ImageId": AMI,
            "InstanceType": "t3.medium",
            "Placement": args["Placement"],
            "Platform": "windows",
            "State": {"Name": "running"},
            "SubnetId": SUB,
            "VpcId": VPC,
            "PrivateIpAddress": ADDRESS,
            "MetadataOptions": args["MetadataOptions"],
            "UsageOperation": "RunInstances:0002",
            "RootDeviceName": "/dev/sda1",
            "NetworkInterfaces": [{"NetworkInterfaceId": NIC}],
            "Tags": tags,
            "BlockDeviceMappings": [
                {"DeviceName": "/dev/sda1", "Ebs": {"VolumeId": DISK, "DeleteOnTermination": True}}
            ],
        }
        disk = {
            "Tags": tags,
            "Encrypted": True,
            "VolumeId": DISK,
            "VolumeType": "gp3",
            "Size": 50,
            "Iops": 3000,
            "Throughput": 125,
            "AvailabilityZone": SPEC["zone"],
            "Attachments": [{"VolumeId": DISK, "InstanceId": VM, "DeleteOnTermination": True}],
        }
        nic = {
            "TagSet": tags,
            "NetworkInterfaceId": NIC,
            "SubnetId": SUB,
            "VpcId": VPC,
            "OwnerId": ACCOUNT,
            "PrivateIpAddresses": [{}],
            "Groups": [{"GroupId": SG}],
            "PrivateIpAddress": ADDRESS,
            "Attachment": {"DeviceIndex": 0, "InstanceId": VM, "DeleteOnTermination": True},
        }
        self.ec.describe_instances.return_value = {
            "Reservations": [{"OwnerId": ACCOUNT, "Instances": [self.vm]}]
        }
        self.ec.describe_volumes.return_value = {"Volumes": [disk]}
        self.ec.describe_network_interfaces.return_value = {"NetworkInterfaces": [nic]}
        raise TimeoutError("lost ec2 creation")

    def terminate(self, **args):
        self.assertEqual(args["InstanceIds"], [VM])
        if args.get("DryRun"):
            raise error("DryRunOperation", "TerminateInstances")
        self.vm["State"]["Name"] = "terminated"
        self.ec.describe_volumes.return_value = {"Volumes": []}
        self.ec.describe_network_interfaces.return_value = {"NetworkInterfaces": []}
        raise TimeoutError("lost termination")

    def test_g2_transaction_receipt_lost_and_stale_control_rejected(self):
        self.assertEqual(handlers.owner(TERMS, CONTEXT)["grant"], APPROVAL)
        old = self.store.get("control")
        self.db.interrupt = True
        self.assertEqual(handlers.request(REQUEST, CONTEXT)["error"], "check-status")
        self.sfn.start_execution.assert_not_called()
        after = handlers.request(dict(REQUEST, action="sync"), CONTEXT)
        self.assertEqual(after["number"], 1)
        self.assertEqual(self.store.get("control")["committed"], 100)
        with self.assertRaises(Contended):
            self.store.save({"draft": {"version": 0}}, {"control": old})
        self.assertNotIn("draft", self.db.items)

    def test_g3_wrong_guardian_cannot_provision(self):
        handlers.owner(TERMS, CONTEXT)
        handlers.request(REQUEST, CONTEXT)
        job = {"job": JOB}
        self.assertEqual(handlers.monitor(job, CONTEXT), "setup")
        self.sfn.describe_execution.return_value["input"] = canonical({"job": "0" * 32})
        handlers.provision(dict(job, step="setup"), CONTEXT)
        self.assertEqual(handlers.monitor(job, CONTEXT), "done")
        self.assertEqual(Trial(self.store, JOB, PIN).read()["verdict"], "guard-inactive")
        self.cf.create_stack.assert_not_called()

    def test_g4_guard_lost_after_setup_prevents_paid_launch_and_allows_cleanup(self):
        handlers.owner(TERMS, CONTEXT)
        handlers.request(REQUEST, CONTEXT)
        job = {"job": JOB}
        self.assertEqual(handlers.monitor(job, CONTEXT), "setup")
        handlers.provision(dict(job, step="setup"), CONTEXT)
        self.assertEqual(handlers.monitor(job, CONTEXT), "launch")
        self.sfn.describe_execution.return_value["status"] = "ABORTED"
        handlers.sender(dict(job, step="launch"), CONTEXT)
        self.assertEqual(self.ec.run_instances.call_count, 2)
        self.assertTrue(all(c.kwargs["DryRun"] for c in self.ec.run_instances.call_args_list))
        handlers.admin(self.store, PIN, {"action": "recover", "job": JOB})
        for expected in ("wait", "wait", "done"):
            self.clock += 30
            self.assertEqual(handlers.monitor(job, CONTEXT), expected)
        self.assertEqual(Trial(self.store, JOB, PIN).read()["verdict"], "guard-inactive")
        self.assertEqual(self.cf.delete_stack.call_count, 1)

    def test_g2_requester_control_cannot_exceed_separate_owner_record(self):
        handlers.owner(TERMS, CONTEXT)
        home = self.store.get("control")
        home["grant"]["count"] = 100
        self.store.save({"control": home})
        self.assertEqual(handlers.request(REQUEST, CONTEXT)["error"], "authority-changed")
        self.sfn.start_execution.assert_not_called()

    def test_g2_discovery_cannot_spend_or_change_the_window(self):
        request = {"action": "window", "release": PIN}
        self.assertEqual(handlers.request(request, CONTEXT)["error"], "not-authorized")
        handlers.owner(TERMS, CONTEXT)
        self.assertEqual(
            handlers.request(request, CONTEXT), {"grant": APPROVAL, "release": PIN, "mode": "wpf"}
        )
        self.assertEqual(handlers.request(dict(request, budget=500), CONTEXT)["error"], "fields")
        self.assertEqual(self.store.get("control")["used"], 0)
        handlers.owner({"action": "revoke", "id": APPROVAL}, CONTEXT)
        self.assertEqual(handlers.request(request, CONTEXT)["error"], "not-authorized")
        self.sfn.start_execution.assert_not_called()

    def test_g1_to_g5_controller_and_wpf_receipt_without_client_or_live_services(self):
        self.assertEqual(handlers.owner(TERMS, CONTEXT)["grant"], APPROVAL)
        booked = handlers.request(REQUEST, CONTEXT)
        self.assertEqual(booked["phase"], "booked")
        start = self.sfn.start_execution.call_args.kwargs
        self.validate("stepfunctions", "start_execution", start)
        job = json.loads(start["input"])
        self.assertEqual(job, {"job": JOB})
        self.assertEqual(handlers.monitor(job, CONTEXT), "setup")
        self.assertEqual(handlers.provision(dict(job, step="setup"), CONTEXT), "observing")
        self.clock += 60
        self.assertEqual(handlers.monitor(job, CONTEXT), "launch")
        self.assertEqual(handlers.sender(dict(job, step="launch"), CONTEXT), "observing")
        self.clock += 90
        self.assertEqual(handlers.monitor(job, CONTEXT), "wait")
        self.assertEqual(Trial(self.store, JOB, PIN).read().get("ids"), ROW["ids"])
        self.s3.data[NET["BUCKET"], RESULT] = canonical(sample()).encode()
        for dt, expected in ((60, "wait"), (30, "wait"), (30, "wait"), (25, "done")):
            self.clock += dt
            self.assertEqual(handlers.monitor(job, CONTEXT), expected)
        ready = handlers.request(dict(REQUEST, action="sync"), CONTEXT)
        self.assertEqual((ready["verdict"], ready["phase"]), ("observed", "closed"))
        self.assertEqual(ready["zeros"][1] - ready["zeros"][0], 30)
        self.assertEqual(self.cf.create_stack.call_count, 1)
        self.assertEqual(self.cf.delete_stack.call_count, 1)
        self.assertEqual(self.ec.run_instances.call_count, 3)
        self.assertEqual(self.ec.terminate_instances.call_count, 3)
        self.assertEqual(self.store.get("control")["busy"], "")
        self.assertEqual(handlers.request(REQUEST, CONTEXT), ready)
        saved = handlers.request(dict(REQUEST, action="images"), CONTEXT)
        self.assertEqual(saved["receipt"], ready["receipt"])
        self.assertEqual(len(saved["images"]["frames"]), 4)
        self.assertEqual(
            handlers.request(dict(REQUEST, action="images", grant="5" * 32), CONTEXT),
            {"error": "wrong-grant"},
        )
        self.sfn.start_execution.assert_called_once()
        for forbidden in ("X-Amz", "UserData", "return", "SecretAccessKey"):
            self.assertNotIn(forbidden, canonical(self.db.items))
        for value in (ACCOUNT, NET["BUCKET"], VM, VPC, "arn:aws:"):
            self.assertNotIn(value, canonical(ready))

    def test_g5_interrupted_recovery_without_hold_can_only_replace_its_own_failed_execution(self):
        handlers.owner(TERMS, CONTEXT)
        handlers.request(REQUEST, CONTEXT)
        recover = {"action": "recover", "job": JOB}
        self.assertIn("cancelled", handlers.owner(recover, CONTEXT))
        previous = self.sfn.start_execution.call_args.kwargs
        name = previous["name"]
        snapshot = self.sfn.describe_execution.return_value
        snapshot.update(
            name=name,
            status="TIMED_OUT",
            executionArn=CFG["GUARD"].replace(":stateMachine:", ":execution:") + ":" + name,
            input=canonical({"job": "f" * 32}),
        )
        existing = error("ExecutionAlreadyExists", "StartExecution")
        self.sfn.start_execution.side_effect = [existing, existing, {}]
        self.assertEqual(handlers.owner(recover, CONTEXT), {"error": "recovery-identity"})
        self.assertEqual(self.sfn.start_execution.call_args.kwargs, previous)
        snapshot["input"] = previous["input"]
        self.assertIn("cancelled", handlers.owner(recover, CONTEXT))
        self.assertNotEqual(self.sfn.start_execution.call_args.kwargs["name"], name)
        self.assertEqual(self.sfn.start_execution.call_args.kwargs["input"], previous["input"])
        self.assertEqual(handlers.monitor({"job": JOB}, CONTEXT), "done")
        self.cf.create_stack.assert_not_called()
        self.ec.run_instances.assert_not_called()


if __name__ == "__main__":
    unittest.main()
