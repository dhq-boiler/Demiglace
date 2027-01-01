"""Service-model and synthetic infrastructure checks. No sockets or operator credentials."""

import json
import os
import re
import socket
import unittest
from collections import Counter
from copy import deepcopy
from fnmatch import fnmatchcase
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
from stack_test import AMI, DISK, EP, NIC, SG, SUB, VM, VPC, sdk_parameters, unpack_user_data
from trial_evidence import closed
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

    def test_g1_only_assume_role_can_require_a_session_name_and_both_actions_limit_tags(self):
        sts = MagicMock()
        sts.assume_role.return_value = {
            "Credentials": {"AccessKeyId": "fixture", "SecretAccessKey": "fixture", "SessionToken": "fixture"}
        }
        with patch("trial_cloud.api", return_value=sts):
            tc.reclaim_client(ROW, CFG, ROW["ids"])
            tc.request_client(ROW, CFG)
        for (role, caller), call in zip(
            (("Reaper", "MonitorRole"), ("Launch", "SenderRole")), sts.assume_role.call_args_list, strict=True
        ):
            with self.subTest(role=role):
                doc = self.res[role]["Properties"]["AssumeRolePolicyDocument"]
                self.assertEqual(doc["Version"], "2012-10-17")
                self.assertLessEqual(len(canonical(doc)), 2048)
                self.assertCountEqual(
                    [s["Action"] for s in doc["Statement"]], ["sts:AssumeRole", "sts:TagSession"]
                )
                tags = {item["Key"]: item["Value"] for item in call.kwargs["Tags"]}
                self.assertEqual(call.kwargs["RoleSessionName"], "dg50-" + tags["Attempt"])
                for statement in doc["Statement"]:
                    self.assertEqual(statement["Principal"], {"AWS": {"Fn::GetAtt": [caller, "Arn"]}})
                    self.assertEqual(statement["Effect"], "Allow")
                    conditions = statement["Condition"]
                    self.assertEqual(
                        set(conditions), {"StringEquals", "StringLike", "ForAllValues:StringEquals"}
                    )
                    exact = {"aws:RequestTag/Project": cs.FEATURE}
                    if statement["Action"] == "sts:AssumeRole":
                        exact["sts:RoleSessionName"] = "dg50-${aws:RequestTag/Attempt}"
                    self.assertEqual(conditions["StringEquals"], exact)
                    self.assertCountEqual(conditions["ForAllValues:StringEquals"]["aws:TagKeys"], tags)
                    patterns = conditions["StringLike"]
                    self.assertEqual(set(patterns), {"aws:RequestTag/" + k for k in tags if k != "Project"})
                    for key, pattern in patterns.items():
                        self.assertTrue(fnmatchcase(tags[key.split("/")[1]], pattern))
                        self.assertFalse(fnmatchcase("", pattern))
                    self.assertFalse(fnmatchcase("f" * 32, patterns["aws:RequestTag/Attempt"]))
                    self.assertFalse(fnmatchcase(TOKEN[:-1], patterns["aws:RequestTag/Attempt"]))
                    self.assertFalse(fnmatchcase(TOKEN + "1", patterns["aws:RequestTag/Attempt"]))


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

    def test_g2_result_is_read_back_before_shutdown_and_bound_to_the_final_receipt(self):
        vault = (CFG["VAULT"], JOB + "/result.json")
        expected = sha256(self.s3.data[self.key]).hexdigest()
        original = self.s3.get_object

        def disconnect(**args):
            if (args["Bucket"], args["Key"]) == vault:
                raise TimeoutError()
            return original(**args)

        with patch.object(self.s3, "get_object", disconnect), self.assertRaises(TimeoutError):
            self.files.protect_result(self.row)
        self.assertIn(self.key, self.s3.data)
        self.assertNotIn((CFG["VAULT"], JOB + "/receipt.json"), self.s3.data)
        self.assertEqual(self.files.protect_result(self.row), expected)
        self.row["terminate"] = dict(reason="result", evidence=expected, at=NOW)
        proof = self.files.preserve(self.row)
        self.assertEqual(self.s3.writes[vault], 1)
        self.assertEqual(proof["received"], expected)
        self.assertEqual(self.s3.deletes, [])

    def test_g2_a_missing_or_changed_result_never_replaces_the_protected_copy(self):
        expected = self.files.protect_result(self.row)
        self.row["terminate"] = dict(reason="result", evidence=expected, at=NOW)
        original = self.s3.data.pop(self.key)
        with self.assertRaisesRegex(Refused, "changed-result"):
            self.files.preserve(self.row)
        self.s3.data[self.key] = original + b" "
        with self.assertRaisesRegex(Refused, "changed-result"):
            self.files.preserve(self.row)
        self.assertEqual(self.s3.data[CFG["VAULT"], JOB + "/result.json"], original)
        self.assertEqual(self.s3.deletes, [])

    def test_g4_receipt_and_result_survive_each_delete_and_the_final_observation(self):
        vault = (CFG["VAULT"], JOB + "/result.json")
        self.row["proof"] = self.files.preserve(self.row)
        delete = self.s3.delete_object

        def lose_archive(**args):
            delete(**args)
            self.s3.data[vault] = b"changed"

        for count in (1, 2):
            self.s3.data[vault] = canonical(sample()).encode()
            with patch.object(self.s3, "delete_object", lose_archive), self.assertRaisesRegex(Refused, "archive-conflict"):
                self.files.empty(self.row)
            self.assertEqual(len(self.s3.deletes), count)
        self.s3.data[vault] = canonical(sample()).encode()
        self.files.empty(self.row)
        self.assertEqual(len(self.s3.deletes), 2)

    def test_g5_interrupted_drill_seals_the_loss_and_cancellation_without_a_wpf_result(self):
        del self.s3.data[self.key]
        evidence = dict(recoveryDrill=True, discarded=NOW + 1, bound=NOW + 2, verified=NOW + 3, cancelled=NOW + 4)
        self.row.update(evidence, terminate={"at": NOW + 5, "reason": "stopped"})
        proof = self.files.preserve(self.row)
        self.assertEqual(proof["result"], "unconfirmed")
        receipt = self.s3.data[CFG["VAULT"], JOB + "/receipt.json"]
        self.assertEqual(sha256(receipt).hexdigest(), proof["receipt"])
        saved = json.loads(receipt)
        self.assertEqual({k: saved[k] for k in evidence}, evidence)
        self.assertEqual(saved["terminate"]["reason"], "stopped")
        self.assertNotIn("received", proof)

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

    def test_g4_diagnostic_is_bound_and_sealed_once_without_success_images(self):
        detail = {"taskObserved": True, "checkpoint": "save-requested", "exitCode": "00445007"}
        failure = {
            "ok": False,
            "phase": "app-exception",
            "kit": SPEC["kit"],
            "instance": VM,
            "attempt": TOKEN,
            "diagnostic": detail,
        }
        for extra in ({"stderr": "sensitive"}, {"diagnostic": dict(detail, log="sensitive")},
                      {"diagnostic": dict(detail, exitCode="00000000")}, {"attempt": "other"}):
            self.s3.data[self.key] = canonical(dict(failure, **extra)).encode()
            with self.assertRaisesRegex(Refused, "invalid-result"):
                self.files.preserve(self.row)
        self.assertNotIn((CFG["VAULT"], JOB + "/result.json"), self.s3.data)
        self.s3.data[self.key] = canonical(failure).encode()
        proof = self.files.preserve(self.row)
        self.assertEqual((proof["stage"], proof["result"]), ("app-exception", "guest-failed"))
        receipt = json.loads(self.s3.data[CFG["VAULT"], JOB + "/receipt.json"])
        self.assertEqual(receipt["proof"]["diagnostic"], detail)
        summary = handlers.result(dict(self.row, mode="wpf", proof=proof))
        self.assertEqual(summary["diagnostic"], detail)
        self.assertNotIn("instance", summary)
        for bad in (dict(detail, log="sensitive"), dict(detail, exitCode="C0000135"), None):
            with self.assertRaisesRegex(Refused, "invalid-diagnostic"):
                handlers.result(dict(self.row, mode="wpf", proof=dict(proof, diagnostic=bad)))
        self.assertEqual(self.files.preserve(self.row), proof)
        self.assertEqual(self.s3.writes[CFG["VAULT"], JOB + "/receipt.json"], 1)
        self.assertEqual(json.loads(self.s3.data[CFG["VAULT"], JOB + "/result.json"]), failure)
        self.assertNotIn("steps", proof)
        with self.assertRaises(Refused):
            self.files.images(dict(self.row, proof=proof))

    def test_g4_launch_observation_is_required_before_preservation_and_bound_to_the_receipt(self):
        self.row["plan"].update(progressRequired=True, observationRequired=True)
        observed = operator_test.observation(
            process="seen", processExit="C0000135", session="different", reason="terminated"
        )
        detail = dict(taskObserved=True, checkpoint="unknown", exitCode="00041306")
        failure = dict(ok=False, phase="task-exit", kit=SPEC["kit"], instance=VM, attempt=TOKEN)
        for invalid in (detail, dict(detail, observation=dict(observed, commandLine="private"))):
            self.s3.data[self.key] = canonical(dict(failure, diagnostic=invalid)).encode()
            with self.assertRaisesRegex(Refused, "invalid-result"):
                self.files.preserve(self.row)
        self.assertNotIn((CFG["VAULT"], JOB + "/result.json"), self.s3.data)
        detail["observation"] = observed
        self.s3.data[self.key] = canonical(dict(failure, diagnostic=detail)).encode()
        proof = self.files.preserve(self.row)
        sealed = json.loads(self.s3.data[CFG["VAULT"], JOB + "/receipt.json"])
        self.assertEqual(sealed["proof"]["diagnostic"], detail)
        summary = handlers.result(dict(self.row, mode="wpf", proof=proof))
        self.assertEqual((summary["operation"], summary["stage"]), ("guest-failed", "task-exit"))
        self.assertEqual(summary["diagnostic"], detail)
        self.assertNotIn("frames", summary)
        self.assertEqual(self.files.preserve(self.row), proof)
        self.assertEqual(self.s3.writes[CFG["VAULT"], JOB + "/receipt.json"], 1)

    def test_g5_runtime_is_checked_before_sealing_and_failed_restoration_never_publishes_images(self):
        self.row["plan"].update(progressRequired=True, observationRequired=True, runtimeRequired=True)
        detail = dict(taskObserved=True, checkpoint="receipt", exitCode="00000000",
                      observation=operator_test.observation(process="seen", processExit="00000000"))
        failure = dict(ok=False, phase="task-history-restore", kit=SPEC["kit"], instance=VM, attempt=TOKEN)
        for bad in (detail, dict(detail, runtime=operator_test.runtime(history="failed", raw="private")),
                    dict(detail, runtime=operator_test.runtime(history="failed", modules={"private.dll": 50}))):
            self.s3.data[self.key] = canonical(dict(failure, diagnostic=bad)).encode()
            with self.assertRaisesRegex(Refused, "invalid-result"):
                self.files.preserve(self.row)
        self.assertNotIn((CFG["VAULT"], JOB + "/result.json"), self.s3.data)
        detail["runtime"] = operator_test.runtime(history="failed")
        self.s3.data[self.key] = canonical(dict(failure, diagnostic=detail)).encode()
        proof = self.files.preserve(self.row)
        self.assertEqual(proof["result"], "guest-failed")
        self.assertEqual(proof["diagnostic"], detail)
        self.assertEqual(self.files.preserve(self.row), proof)
        with self.assertRaisesRegex(Refused, "no-images"):
            self.files.images(dict(self.row, phase="closed", proof=proof))

    def test_g4_success_and_images_refer_to_the_same_complete_progress(self):
        detail = dict(taskObserved=True, checkpoint="receipt", exitCode="00000000")
        self.s3.data[self.key] = canonical(dict(sample(), diagnostic=detail)).encode()
        proof = self.files.preserve(self.row)
        row = dict(self.row, mode="wpf", phase="closed", proof=proof)
        self.assertEqual(handlers.result(row)["diagnostic"], detail)
        self.assertEqual(len(self.files.images(row)["frames"]), 4)
        row["proof"]["diagnostic"]["taskObserved"] = False
        with self.assertRaisesRegex(Refused, "archive-conflict"):
            self.files.images(row)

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
        decision = "allowed" if allow else "implicitDeny"
        target = args["ResourceArns"][0]
        return {
            "EvaluationResults": [
                {
                    "EvalActionName": args["ActionNames"][0].lower(),
                    "EvalResourceName": "*",
                    "EvalDecision": decision,
                    "ResourceSpecificResults": [
                        {"EvalResourceName": target, "EvalResourceDecision": decision}
                    ],
                }
            ],
            "IsTruncated": False,
        }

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
        self.validate("ec2", "run_instances", sdk_parameters(args))
        if args.get("DryRun"):
            code = "DryRunOperation" if args["InstanceType"] == "t3.medium" else "UnauthorizedOperation"
            raise error(code, "RunInstances")
        self.assertEqual((args["MinCount"], args["MaxCount"], args["ClientToken"]), (1, 1, TOKEN))
        self.assertFalse(args["NetworkInterfaces"][0]["AssociatePublicIpAddress"])
        script = unpack_user_data(args["UserData"])
        self.assertNotIn("X-Amz-", script)
        self.assertIn(SPEC["kit"], script)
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

    def ready_for_recovery_check(self, mode="rehearsal"):
        self.assertEqual(handlers.owner(dict(TERMS, mode=mode), CONTEXT)["grant"], APPROVAL)
        self.assertEqual(handlers.request(REQUEST, CONTEXT)["phase"], "booked")
        job = {"job": JOB}
        self.assertEqual(handlers.monitor(job, CONTEXT), "setup")
        self.assertEqual(handlers.provision(dict(job, step="setup"), CONTEXT), "observing")
        self.clock += 56
        return job

    def test_g2_g4_g5_access_denied_after_four_simulations_drains_once_and_keeps_the_reason(self):
        job = self.ready_for_recovery_check()
        self.sts.assume_role.side_effect = ClientError(
            {"Error": {"Code": "AccessDenied", "Message": "secret " + ACCOUNT}}, "AssumeRole"
        )
        self.assertEqual(handlers.monitor(job, CONTEXT), "wait")
        trial = Trial(self.store, JOB, PIN)
        self.assertEqual(self.iam.simulate_principal_policy.call_count, 4)
        self.assertEqual(trial.read()["phase"], "draining")
        self.assertEqual(trial.read()["fault"], "recovery-assume-denied")
        handlers.sender(dict(job, step="launch"), CONTEXT)
        for delay, result in [(12, "wait"), (29, "wait"), (9, "wait"), (14, "done")]:
            self.clock += delay
            self.assertEqual(handlers.monitor(job, CONTEXT), result)
        summary = handlers.request(dict(REQUEST, action="status"), CONTEXT)
        self.assertEqual(summary["phase"], "closed")
        self.assertEqual(summary["verdict"], "recovery-assume-denied")
        self.assertEqual(summary["zeros"][1] - summary["zeros"][0], 38)
        receipt = json.loads(self.s3.data[(CFG["VAULT"], JOB + "/receipt.json")])
        self.assertEqual(receipt["fault"], summary["fault"])
        self.assertEqual(summary["receipt"], digest(receipt))
        self.assertNotIn("secret", canonical(self.db.items))
        self.assertNotIn("secret", canonical(receipt))
        self.assertNotIn(ACCOUNT, canonical(summary))
        self.assertEqual(self.store.get("control")["busy"], "")
        self.assertEqual(self.store.get("control")["used"], 1)
        self.sts.assume_role.assert_called_once()
        self.ec.run_instances.assert_not_called()
        self.cf.delete_stack.assert_called_once()

    def test_g2_recovered_transport_error_can_finish_rehearsal_without_sending_a_vm_request(self):
        job = self.ready_for_recovery_check()
        self.sts.assume_role.side_effect = TimeoutError("private endpoint")
        self.assertEqual(handlers.monitor(job, CONTEXT), "wait")
        self.sts.assume_role.side_effect = None
        self.clock += 15
        self.assertEqual(handlers.monitor(job, CONTEXT), "launch")
        handlers.sender(dict(job, step="launch"), CONTEXT)
        for expected in ("wait", "wait", "done"):
            self.clock += 30
            self.assertEqual(handlers.monitor(job, CONTEXT), expected)
        status = handlers.request(dict(REQUEST, action="status"), CONTEXT)
        self.assertEqual(status["verdict"], "dry-run")
        self.assertTrue(status["dry"])
        self.assertNotIn("fault", status)
        self.assertNotIn("sent", status)
        self.assertEqual(status["lastCheck"], "recovery-assume-unavailable")
        self.assertNotIn("private endpoint", canonical(self.db.items))
        self.assertEqual(self.ec.run_instances.call_count, 2)
        self.assertTrue(all(c.kwargs["DryRun"] for c in self.ec.run_instances.call_args_list))
        self.assertEqual(
            [c.kwargs["RoleArn"] for c in self.sts.assume_role.call_args_list],
            [CFG["REAPER"], CFG["REAPER"], CFG["LAUNCH"]],
        )
        self.cf.create_stack.assert_called_once()
        self.cf.delete_stack.assert_called_once()

    def test_g2_simulation_denial_never_reaches_the_launch_worker(self):
        job = self.ready_for_recovery_check(mode="wpf")
        self.iam.simulate_principal_policy.side_effect = error("AccessDenied", "SimulatePrincipalPolicy")
        self.assertEqual(handlers.monitor(job, CONTEXT), "wait")
        row = Trial(self.store, JOB, PIN).read()
        self.assertEqual((row["phase"], row["fault"]), ("draining", "recovery-simulation-denied"))
        self.sts.assume_role.assert_not_called()
        self.ec.run_instances.assert_not_called()

    def test_g1_foreign_attempt_permitted_by_simulation_is_a_hard_failure(self):
        job = self.ready_for_recovery_check()

        def permit_all(**args):
            return {
                "EvaluationResults": [
                    {
                        "EvalActionName": args["ActionNames"][0],
                        "EvalResourceName": args["ResourceArns"][0],
                        "EvalDecision": "allowed",
                    }
                ]
            }

        self.iam.simulate_principal_policy.side_effect = permit_all
        self.assertEqual(handlers.monitor(job, CONTEXT), "wait")
        row = Trial(self.store, JOB, PIN).read()
        self.assertEqual((row["phase"], row["fault"]), ("draining", "recovery-policy"))
        self.assertEqual(self.iam.simulate_principal_policy.call_count, 2)
        self.sts.assume_role.assert_not_called()
        self.ec.run_instances.assert_not_called()

    def test_g1_incomplete_or_mismatched_simulation_is_not_proof_of_isolation(self):
        for problem in ("page", "action", "target", "extra", "missing", "decision", "unknown"):
            with self.subTest(problem=problem):

                def corrupt(problem=problem, **args):
                    reply = self.evaluate(**args)
                    verdict = reply["EvaluationResults"][0]
                    if verdict["EvalDecision"] == "allowed":
                        return reply
                    detail = verdict["ResourceSpecificResults"][0]
                    if problem == "page":
                        reply["IsTruncated"] = True
                    elif problem == "action":
                        verdict["EvalActionName"] = "ec2:DeleteVolume"
                    elif problem == "target":
                        detail["EvalResourceName"] = "arn:other"
                    elif problem == "extra":
                        verdict["ResourceSpecificResults"].append(detail)
                    elif problem == "missing":
                        detail["MissingContextValues"] = ["aws:ResourceTag/Attempt"]
                    elif problem == "decision":
                        detail["EvalResourceDecision"] = "allowed"
                    elif problem == "unknown":
                        verdict["EvalDecision"] = detail["EvalResourceDecision"] = "unavailable"
                    return reply

                self.iam.simulate_principal_policy.side_effect = corrupt
                with self.assertRaisesRegex(Refused, "^recovery-policy$"):
                    tc.check_reaper(ROW, CFG)
        self.sts.assume_role.assert_not_called()

    def test_g2_sender_denial_is_distinct_from_monitor_denial_and_is_not_retried(self):
        job = self.ready_for_recovery_check(mode="wpf")
        self.assertEqual(handlers.monitor(job, CONTEXT), "launch")
        self.sts.assume_role.side_effect = error("AccessDenied", "AssumeRole")
        for _ in range(2):
            self.assertEqual(handlers.sender(dict(job, step="launch"), CONTEXT), "observing")
        row = Trial(self.store, JOB, PIN).read()
        self.assertEqual(row["fault"], "launch-assume-denied")
        self.assertEqual(self.sts.assume_role.call_count, 2)
        self.assertNotIn("sent", row)
        self.ec.run_instances.assert_not_called()

    def test_g2_failed_inventory_is_recorded_but_cannot_be_counted_as_an_empty_scan(self):
        job = self.ready_for_recovery_check()
        self.ec.describe_snapshots.side_effect = error("UnauthorizedOperation", "DescribeSnapshots")
        self.assertEqual(handlers.monitor(job, CONTEXT), "wait")
        trial = Trial(self.store, JOB, PIN)
        self.assertEqual(trial.read()["fault"], "inventory-denied")
        self.clock += 40
        self.assertEqual(handlers.monitor(job, CONTEXT), "wait")
        self.assertNotIn("firstZero", trial.read())
        self.iam.simulate_principal_policy.assert_not_called()
        self.cf.delete_stack.assert_not_called()
        self.ec.run_instances.assert_not_called()

    def test_g2_throttled_recovery_check_can_recover_before_cutoff(self):
        job = self.ready_for_recovery_check()
        self.sts.assume_role.side_effect = error("Throttling", "AssumeRole")
        self.assertEqual(handlers.monitor(job, CONTEXT), "wait")
        row = Trial(self.store, JOB, PIN).read()
        self.assertEqual(row["phase"], "creating")
        self.assertEqual(row["lastCheck"], "recovery-assume-unavailable")
        self.assertNotIn("fault", row)
        self.assertEqual(
            handlers.request(dict(REQUEST, action="status"), CONTEXT)["lastCheck"], row["lastCheck"]
        )
        self.clock = NOW + 599
        self.sts.assume_role.side_effect = None
        self.assertEqual(handlers.monitor(job, CONTEXT), "launch")
        self.assertNotIn("fault", Trial(self.store, JOB, PIN).read())
        self.cf.create_stack.assert_called_once()
        self.ec.run_instances.assert_not_called()

    def test_g3_persistent_timeout_does_not_hide_a_failed_recovery_check(self):
        job = self.ready_for_recovery_check()
        self.sts.assume_role.side_effect = error("RequestTimeout", "AssumeRole")
        for second in (56, 599, 600, 601):
            self.clock = NOW + second
            self.assertEqual(handlers.monitor(job, CONTEXT), "wait")
        row = Trial(self.store, JOB, PIN).read()
        self.assertEqual((row["phase"], row["fault"]), ("draining", "recovery-assume-unavailable"))
        self.assertEqual(self.sts.assume_role.call_count, 2)
        self.ec.run_instances.assert_not_called()

    def test_g3_slow_successful_role_switch_at_cutoff_is_not_authority_to_launch(self):
        job = self.ready_for_recovery_check(mode="wpf")
        response = self.sts.assume_role.return_value

        def late(**args):
            self.clock = NOW + 600
            return response

        self.sts.assume_role.side_effect = late
        self.assertEqual(handlers.monitor(job, CONTEXT), "wait")
        self.sts.assume_role.assert_called_once()
        row = Trial(self.store, JOB, PIN).read()
        self.assertEqual((row["phase"], row["fault"]), ("draining", "preflight-timeout"))
        self.assertNotIn("armed", row)
        self.ec.run_instances.assert_not_called()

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

    def launch_recording(self):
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
        self.assertIs(Trial(self.store, JOB, PIN).read()["plan"]["progressRequired"], True)
        self.assertIs(Trial(self.store, JOB, PIN).read()["plan"]["observationRequired"], True)
        self.assertIs(Trial(self.store, JOB, PIN).read()["plan"]["runtimeRequired"], True)
        self.assertIs(Trial(self.store, JOB, PIN).read()["plan"]["movieRequired"], True)
        return job

    def put_recording(self):
        from wpf_movie_test import synthetic_video

        detail = dict(taskObserved=True, exitCode="00000000", checkpoint="receipt",
                      runtime=operator_test.runtime(),
                      observation=operator_test.observation(process="seen", processExit="00000000"))
        self.s3.data[NET["BUCKET"], RESULT] = canonical(dict(sample(), diagnostic=detail, video=synthetic_video())).encode()
        return detail

    def test_g1_to_g5_controller_and_wpf_receipt_without_client_or_live_services(self):
        job = self.launch_recording()
        detail = self.put_recording()
        for dt, expected in ((60, "wait"), (30, "wait"), (30, "wait"), (25, "done")):
            self.clock += dt
            self.assertEqual(handlers.monitor(job, CONTEXT), expected)
        ready = handlers.request(dict(REQUEST, action="sync"), CONTEXT)
        self.assertEqual((ready["verdict"], ready["phase"]), ("observed", "closed"))
        closed(ready)
        self.assertEqual(ready["diagnostic"], detail)
        self.assertEqual(ready["zeros"][1] - ready["zeros"][0], 30)
        self.assertEqual(self.cf.create_stack.call_count, 1)
        self.assertEqual(self.cf.delete_stack.call_count, 1)
        self.assertEqual(self.ec.run_instances.call_count, 3)
        self.assertEqual(self.ec.terminate_instances.call_count, 3)
        self.assertEqual(self.store.get("control")["busy"], "")
        self.assertEqual(handlers.request(REQUEST, CONTEXT), ready)
        saved = handlers.request(dict(REQUEST, action="images"), CONTEXT)
        self.assertEqual(saved["receipt"], ready["receipt"])
        self.assertEqual(saved["diagnostic"], detail)
        self.assertEqual(len(saved["images"]["frames"]), 4)
        self.assertEqual(saved["issue"], 54)
        self.assertEqual(saved["protectedAt"], ready["sent"] + 150)
        self.assertEqual(saved["movie"]["frames"], 8)
        self.assertEqual(saved["movie"]["stepMs"], sample()["steps"]["invoked"])
        self.assertIn("video", saved["images"])
        self.assertEqual(
            handlers.request(dict(REQUEST, action="images", grant="5" * 32), CONTEXT),
            {"error": "wrong-grant"},
        )
        self.sfn.start_execution.assert_called_once()
        for forbidden in ("X-Amz", "UserData", "return", "SecretAccessKey"):
            self.assertNotIn(forbidden, canonical(self.db.items))
        for value in (ACCOUNT, NET["BUCKET"], VM, VPC, "arn:aws:"):
            self.assertNotIn(value, canonical(ready))

    def deadline_recovery(self, late):
        job = self.launch_recording()
        trial = Trial(self.store, JOB, PIN)
        self.clock = NOW + 1469
        self.assertEqual(handlers.monitor(job, CONTEXT), "wait")
        self.assertNotIn("terminate", trial.read())
        self.clock += 1
        self.assertEqual(handlers.monitor(job, CONTEXT), "wait")
        self.assertEqual(trial.read()["terminate"], dict(reason="deadline", at=self.clock))
        if late:
            self.put_recording()
            original = self.s3.data[NET["BUCKET"], RESULT]
        for dt, expected in ((30, "wait"), (30, "wait"), (25, "done")):
            self.clock += dt
            self.assertEqual(handlers.monitor(job, CONTEXT), expected)
        sync = dict(REQUEST, action="sync")
        ready = handlers.request(sync, CONTEXT)
        self.assertEqual(handlers.request(sync, CONTEXT), ready)
        self.assertEqual((ready["issue"], ready["phase"], ready["verdict"]), (54, "closed", "unconfirmed"))
        self.assertEqual(ready["operation"], "observed" if late else "unconfirmed")
        self.assertNotIn("protectedAt", ready)
        self.assertNotIn("cancelled", ready)
        self.assertEqual("movie" in ready, late)
        self.assertEqual(ready["zeros"], [NOW + 1500, NOW + 1530])
        self.assertLessEqual(ready["deleted"], ready["finished"])
        self.assertLess(ready["finished"], NOW + 1800)
        self.assertEqual(self.store.get("control")["busy"], "")
        self.assertEqual(self.cf.delete_stack.call_count, 1)
        for action in (self.ec.run_instances, self.ec.terminate_instances):
            self.assertEqual(sum(not call.kwargs.get("DryRun") for call in action.call_args_list), 1)
        key = (CFG["VAULT"], JOB + "/result.json")
        if late:
            self.assertEqual(self.s3.data[key], original)
        else:
            self.assertNotIn(key, self.s3.data)
        self.assertEqual(handlers.request(dict(REQUEST, action="images"), CONTEXT),
                         {"error": "archive-conflict" if late else "no-images"})
        closed(ready)

    def test_g1_movie_recovery_when_recording_never_arrives(self):
        self.deadline_recovery(late=False)

    def test_g2_movie_recovery_when_recording_arrives_after_termination_request(self):
        self.deadline_recovery(late=True)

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
