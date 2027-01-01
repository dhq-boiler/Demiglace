"""Five entrypoints, five roles. Only request() is available to the machine certificate."""

import os
import time

from authority import (
    HOME,
    Dynamo,
    Refused,
    Trial,
    active,
    canonical,
    digest,
    fields,
    grant,
    identifier,
    require,
    revoke,
)
from automation import tick, work
from botocore.exceptions import ClientError
from build_stack import REGION
from guest_stages import valid_projection
from trial_cloud import Cloud, api
from trial_storage import Storage


def ledger():
    require(os.environ["AWS_REGION"] == REGION, "region")
    return Dynamo(api("dynamodb"), os.environ["TABLE"])


def drill_report(row):
    # The terminal can compare a binding across restarts without receiving AWS resource IDs.
    report = {k: row[k] for k in ("discarded", "bound", "verified") if type(row.get(k)) is int}
    ids = row.get("ids")
    if ids and set(ids) == {"vm", "disk", "nic"} and all(ids.values()):
        report["binding"] = digest([row["job"], ids])
    term = row.get("terminate")
    if term and type(term.get("at")) is int:
        report["at"] = term["at"]
        reason = term.get("reason")
        report["reason"] = reason if reason in ("result", "stopped", "safety", "deadline") else "other"
    report["abnormal"] = any(row.get(k) for k in ("halt", "hold", "resolvedHold", "recovery", "fault"))
    return report


def result(row):
    proof = row.get("proof", {})
    info = {
        k: row[k]
        for k in (
            "job",
            "grant",
            "release",
            "mode",
            "phase",
            "charge",
            "number",
            "monthTotal",
            "start",
            "deadline",
            "finished",
            "verdict",
            "deleted",
            "zeros",
            "hold",
            "cancelled",
            "fault",
            "lastCheck",
            "sent",
            "dry",
        )
        if k in row
    }
    info.update(
        estimate=row.get("plan", {}).get("yen"),
        operation=proof.get("result", "unconfirmed"),
        stage=proof.get("stage"),
        receipt=proof.get("receipt"),
    )
    if row.get("plan", {}).get("movieRequired") is True:
        info["issue"] = 54
        if "movie" in proof:
            info["movie"] = proof["movie"]
            term = row.get("terminate", {})
            if term.get("evidence") and term["evidence"] == proof.get("received"):
                info["protectedAt"] = term["at"]
    if "diagnostic" in proof:
        info["diagnostic"] = proof["diagnostic"]
    if row.get("recoveryDrill") is True:
        info["drill"] = drill_report(row)
    require(valid_projection(info), "invalid-diagnostic")
    return info


def start_guardian(row, recovery=False):
    # The input and name are identical on reconnect. No worker has permission to start a new guard.
    name = ("recover-" + str(row["recovery"]) + "-" if recovery else "guard-") + row["job"]
    machine = os.environ["GUARD"]
    data = canonical({"job": row["job"]})
    client = api("stepfunctions")
    try:
        client.start_execution(stateMachineArn=machine, name=name, input=data)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ExecutionAlreadyExists":
            raise
        if recovery:
            # A prolonged ledger outage may end the recovery without ever persisting a hold.
            arn = machine.replace(":stateMachine:", ":execution:") + ":" + name
            status = client.describe_execution(executionArn=arn)
            require(
                status["executionArn"] == arn
                and status["stateMachineArn"] == machine
                and status["name"] == name
                and status["input"] == data,
                "recovery-identity",
            )
            return status["status"] not in ("ABORTED", "TIMED_OUT", "FAILED")
    return True


def dispatch(store, pin, event):
    require(type(event) is dict, "fields")
    action = event.get("action")
    if action == "window":
        fields(event, "action", "release")
        auth = active(store, store.get(HOME), int(time.time()))
        require(event["release"] == pin == auth["release"], "release")
        window = {"grant": auth["id"], "release": pin, "mode": auth["mode"]}
        if "recoveryDrill" in auth:
            window["drillJob"] = auth["recoveryDrill"]["job"]
        return window
    fields(event, "action", "job", "grant", "release")
    require(event["release"] == pin and action in ("submit", "submit-drill", "status", "sync", "stop", "images"), "request")
    trial = Trial(store, event["job"], pin)
    grant_id = identifier(event["grant"])
    if action in ("submit", "submit-drill"):
        row = trial.book(grant_id, drill=action == "submit-drill")
        if row["phase"] == "booked":
            start_guardian(row)
    else:
        row = trial.read()
        require(row["grant"] == grant_id, "wrong-grant")
        if action == "images":
            return dict(result(row), images=Storage(api("s3"), os.environ).images(row))
        if action == "stop":
            row = trial.stop()
        if action in ("stop", "sync") and row["phase"] == "booked":
            start_guardian(row)
    return result(row)


def admin(store, pin, event):
    require(type(event) is dict, "fields")
    now = int(time.time())
    if event.get("action") == "grant":
        return grant(store, pin, event, now)
    if event.get("action") == "revoke":
        fields(event, "action", "id")
        return revoke(store, event["id"], now)
    if event.get("action") == "ledger":
        fields(event, "action")
        return store.get("control")
    fields(event, "action", "job")
    require(event["action"] == "recover", "owner-action")
    trial = Trial(store, event["job"], pin)
    row = trial.stop()
    if not row.get("finished"):
        if row.get("hold") or not row.get("recovery"):
            # A failed Standard execution keeps its name. A later hold needs a fresh recovery generation.
            row = trial.update(row, recovery=row["version"] + 1, previousHold=row.get("hold"), hold=None)
        if not start_guardian(row, recovery=True):
            row = trial.update(row, recovery=row["version"] + 1)
            require(start_guardian(row, recovery=True), "recovery-stopped")
    return result(row)


def run(fn, event):
    try:
        return fn(ledger(), os.environ["RELEASE"], event)
    except Refused as exc:
        return {"error": str(exc)}
    except Exception:  # noqa: BLE001 - Invokers must not see unfiltered SDK failures.
        # No exception arguments, service replies or bearer URLs in the workflow history.
        return {"error": "check-status"}


def owner(event, context):
    return run(admin, event)


def request(event, context):
    return run(dispatch, event)


def monitor(event, context):
    try:
        fields(event, "job")
        trial = Trial(ledger(), event["job"], os.environ["RELEASE"])
        return tick(trial, Cloud(os.environ, context))
    except Exception:  # noqa: BLE001 - The monitor has to survive a failed ledger read.
        return "wait"


def worker(event, context, expected):
    try:
        fields(event, "job", "step")
        require(event["step"] == expected, "step")
        work(Trial(ledger(), event["job"], os.environ["RELEASE"]), Cloud(os.environ, context), expected)
        return "observing"
    except Exception:  # noqa: BLE001 - An ambiguous worker exit must not trigger another send.
        return "interrupted"


def provision(event, context):
    return worker(event, context, "setup")


def sender(event, context):
    return worker(event, context, "launch")
