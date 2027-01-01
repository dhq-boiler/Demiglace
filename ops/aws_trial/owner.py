"""Owner-only bootstrap and window administration. Run from a protected, verified release directory."""

import argparse
import base64
import json
import re
import sys
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

REGION = "ap-northeast-1"
STACK = "DG50-Control"
HERE = Path(__file__).resolve().parent
FILES = {"owner.py", "fixture.zip", "control.zip", "seed.json", "spec.json", "control.json"}
CONFIG = Config(
    retries={"total_max_attempts": 1},
    connect_timeout=5,
    read_timeout=90,
    ignore_configured_endpoint_urls=True,
)


def check(ok, cause):
    if not ok:
        raise ValueError(cause)


def client(service):
    return boto3.client(service, region_name=REGION, config=CONFIG)


def unique(pairs):
    # A second mode or budget must never override the terms a person reviewed.
    obj = dict(pairs)
    check(len(obj) == len(pairs), "duplicate-field")
    return obj


def read(name):
    return json.loads((HERE / name).read_text(encoding="ascii"), object_pairs_hook=unique)


def authorize(expected):
    manifest = (HERE / "checksums.json").read_bytes()
    check(sha256(manifest).hexdigest() == expected, "bundle")
    files = json.loads(manifest, object_pairs_hook=unique)
    check(set(files) == FILES, "files")
    for name in FILES:
        path = HERE / name
        check(not path.is_symlink() and sha256(path.read_bytes()).hexdigest() == files[name], "checksum")
    account = read("spec.json")["account"]
    identity = client("sts").get_caller_identity()
    check(
        identity["Account"] == account
        and identity["Arn"].startswith(f"arn:aws:sts::{account}:assumed-role/OwnerAdministrator/"),
        "owner",
    )
    return account


def install_stack(cf, account, name, source, parameters):
    body = (HERE / source).read_text(encoding="ascii")
    token = name + "-" + sha256(body.encode("ascii")).hexdigest()[:32]
    args = {
        "StackName": name,
        "TemplateBody": body,
        "OnFailure": "ROLLBACK",
        "TimeoutInMinutes": 15,
        "ClientRequestToken": token,
        "Parameters": [{"ParameterKey": k, "ParameterValue": v} for k, v in parameters.items()],
    }
    if parameters:
        args["Capabilities"] = ["CAPABILITY_NAMED_IAM"]
    try:
        (info,) = cf.describe_stacks(StackName=name)["Stacks"]
        arn = info["StackId"]
    except ClientError as exc:
        error = exc.response["Error"]
        if error["Code"] != "ValidationError" or "does not exist" not in error["Message"]:
            raise
        arn = cf.create_stack(**args)["StackId"]
    check(
        re.fullmatch(
            rf"arn:aws:cloudformation:{REGION}:{account}:stack/{re.escape(name)}/"
            r"[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}",
            arn,
        ),
        "stack-account",
    )
    current = cf.get_template(StackName=arn, TemplateStage="Original")["TemplateBody"]
    check(
        (json.loads(current) if isinstance(current, str) else current) == json.loads(body), "different-stack"
    )
    cf.get_waiter("stack_create_complete").wait(StackName=arn, WaiterConfig={"Delay": 10, "MaxAttempts": 95})
    (info,) = cf.describe_stacks(StackName=arn)["Stacks"]
    check(
        info["StackStatus"] == "CREATE_COMPLETE"
        and info["StackId"] == arn
        and info["StackName"] == name
        and not info.get("ParentId")
        and {p["ParameterKey"]: p["ParameterValue"] for p in info.get("Parameters", [])} == parameters,
        "stack",
    )
    return info


def upload(s3, account, name):
    raw = (HERE / name).read_bytes()
    checksum = base64.b64encode(sha256(raw).digest()).decode("ascii")
    args = {"Bucket": "dg50-artifacts-" + account, "Key": name, "ExpectedBucketOwner": account}
    try:
        s3.put_object(**args, IfNoneMatch="*", Body=raw, ChecksumSHA256=checksum)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "PreconditionFailed":
            raise
    head = s3.head_object(**args, ChecksumMode="ENABLED")
    check(
        head.get("ChecksumSHA256") == checksum
        and head["ContentLength"] == len(raw)
        and head.get("VersionId") not in (None, "", "null"),
        "artifact",
    )
    return head["VersionId"]


def install(account):
    cf = client("cloudformation")
    for name in ("seed.json", "control.json"):
        cf.validate_template(TemplateBody=(HERE / name).read_text(encoding="ascii"))
    install_stack(cf, account, STACK + "-Files", "seed.json", {})
    s3 = client("s3")
    versions = {
        key: upload(s3, account, file)
        for key, file in (("CodeVersion", "control.zip"), ("KitVersion", "fixture.zip"))
    }
    info = install_stack(cf, account, STACK, "control.json", versions)
    outputs = {o["OutputKey"]: o["OutputValue"] for o in info["Outputs"]}
    check(
        set(outputs) == {"Request", "Machine", "Profile", "Anchor", "Release"}
        and outputs["Request"] == f"arn:aws:lambda:{REGION}:{account}:function:{STACK}-Request"
        and outputs["Machine"] == f"arn:aws:iam::{account}:role/{STACK}-Machine"
        and outputs["Anchor"] == read("spec.json")["anchor"]
        and outputs["Release"] == read("control.json")["Outputs"]["Release"]["Value"]
        and re.fullmatch(
            rf"arn:aws:rolesanywhere:{REGION}:{account}:profile/"
            r"[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}",
            outputs["Profile"],
        ),
        "machine",
    )
    dest = HERE / "machine.json"
    if dest.exists():
        check(read("machine.json") == outputs, "machine-file")
    else:
        with dest.open("x", encoding="ascii") as f:
            json.dump(outputs, f, indent=2)
    print("Controller installed. Check machine.json locally. No new grant or trial.")


def epoch(text):
    value = datetime.fromisoformat(text)
    check(value.tzinfo is not None and value.microsecond == 0, "timestamp")
    return int(value.timestamp())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha256", required=True, help="reviewed checksums.json digest")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("install")
    sub.add_parser("ledger")
    sub.add_parser("grant").add_argument("window", type=Path)
    sub.add_parser("revoke").add_argument("id")
    sub.add_parser("recover").add_argument("job")
    args = parser.parse_args()
    account = authorize(args.sha256)
    if args.action == "install":
        return install(account)
    event = {"action": args.action}
    if args.action == "grant":
        terms = json.loads(args.window.read_text(encoding="utf8"), object_pairs_hook=unique)
        check("action" not in terms and terms.get("release") == read("machine.json")["Release"], "grant")
        for key in ("start", "end", "asOf", "through"):
            terms[key] = epoch(terms[key])
        event.update(terms)
    elif args.action == "revoke":
        event["id"] = args.id
    elif args.action == "recover":
        event["job"] = args.job
    api = client("lambda")
    arn = f"arn:aws:lambda:{REGION}:{account}:function:{STACK}-Owner"
    function = api.get_function_configuration(FunctionName=arn)
    check(
        function["FunctionArn"] == arn
        and function["Environment"]["Variables"]["RELEASE"]
        == read("control.json")["Outputs"]["Release"]["Value"]
        and function["CodeSha256"]
        == base64.b64encode(sha256((HERE / "control.zip").read_bytes()).digest()).decode("ascii"),
        "release",
    )
    reply = api.invoke(FunctionName=arn, InvocationType="RequestResponse", Payload=json.dumps(event).encode())
    check(reply["StatusCode"] == 200 and "FunctionError" not in reply, "owner-function")
    data = json.loads(reply["Payload"].read())
    print(json.dumps(data, ensure_ascii=False))
    if "error" in data:
        sys.exit(2)


if __name__ == "__main__":
    try:
        main()
    except Exception as err:  # noqa: BLE001 - A CLI traceback can include material from an owner session.
        print(
            "HOLD",
            err if type(err) is ValueError and re.fullmatch(r"[a-z-]+", str(err)) else type(err).__name__,
            file=sys.stderr,
        )
        sys.exit(2)
