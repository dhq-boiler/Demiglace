"""A healthy inventory stream must not extend a simulated reservation's recovery deadline."""
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

from aws_watch_test import webhook
from cloud_quote_test import sample_launch_checks, sample_quote
import dispatch_restore_test as stack
from rehearsal_alerts import SCOPE, alert_relay, transaction
from rehearsal_alerts_test import wait_for, wait_for_schedule
from rehearsal_monitor import monitored_rehearsal


def now():
    return datetime.now(timezone.utc)


def exercise(mode, folder, hook, dest):
    outage = mode == "--outage"
    delayed = mode == "--delayed"
    api = stack.api
    stack.connect(stack.source)
    stack.owner = stack.compose(stack.source, "exec", "-T", "web", "dotnet", "Demiglace.dll",
                                "user", "create-admin", "deadline_operator")
    project = api("", dict(name="C06"))["id"]
    root = "/" + project
    prices = root + "/cloud/quotes"
    ledger = root + "/cloud/rehearsals"
    recipient = next(iter(api(root+"/members")["members"]))
    def add_member(name, role, revision):
        key = stack.compose(stack.source, "exec", "-T", "web", "dotnet", "Demiglace.dll", "user", "create", name)
        api(root+"/members/"+name, dict(revision=revision, roles=[role], sensitive=[]), 204, stack.owner, "PUT")
        api(root+"/accept?revision="+str(revision+1), {}, 204, key)
        return key

    auditor = add_member("deadline_audit", "audit", 1)
    reader = add_member("deadline_reader", "read", 3)
    history = ledger+"/history?withRecovery=true"
    api(history, expect=403, actor=reader)
    issue = api(root+"/issues", dict(fields=dict(title="deadline")))["id"]
    start = now()
    month = start.astimezone(timezone(timedelta(hours=9))).date().replace(day=1).isoformat()
    sample = sample_quote(start, month)
    sample["demand"].update(gpu=False, manual="Z")
    quote = api(prices, sample)
    assert quote["selected"] == "Z"
    token = secrets.token_hex(32)
    scope = dict(attempt=str(uuid4()), run=str(uuid4()), region="test", provider="gcp")
    stack.bind(stack.source, dict(scope, project=project, issue=issue, recipient=recipient,
                                 tokenHash=sha256(token.encode()).hexdigest(),
                                 until=(start+timedelta(hours=1)).isoformat(), rehearsalQuote=quote["id"]))
    held = api(ledger, dict(quote=quote["id"], attempt=scope["attempt"], monitorRun=scope["run"]))
    sample["offers"][2].update(seconds=32, upperSeconds=34)
    refresh = api(prices, dict(sample, previous=quote["id"]))["id"]
    consent = api(prices+"/"+refresh+"?withTrial=true")["confirmation"]
    path = ledger + "/" + scope["attempt"]
    config = dict(scope, refresh=refresh, port=stack.port, pin=stack.pin, token=token)
    probe = dict(scope, refresh=refresh)
    endpoint = "/recovery-deadline"
    api(endpoint, probe, 409, token)
    before = api(root+"/notifications")["total"]
    empty = dict(scope, complete=True, creationSettled=True, remaining=[])

    def warnings(expected):
        snapshot = api(history, actor=auditor)
        assert datetime.fromisoformat(snapshot["asOf"]).tzinfo
        item, = snapshot["items"]
        assert item["trial"]["attempt"] == scope["attempt"]
        records = item["recoveryWarnings"]
        current = api(history)["items"][0]
        assert records == current["recoveryWarnings"]
        trial = item["trial"]
        if trial.get("confirmedAt"):
            # The 60-second reservation predates the revised 32-second estimate.
            delta = datetime.fromisoformat(trial["confirmedAt"]) - datetime.fromisoformat(trial["submittedAt"])
            seconds = math.ceil(delta.total_seconds())
            assert seconds > 34
            assert item["recoveryTiming"] == current["recoveryTiming"] == dict(
                expectedSeconds=32, upperSeconds=34, elapsedSeconds=seconds)
            assert "recoveryTiming" not in api(ledger+"/history")["items"][0]
        else:
            assert item.get("recoveryTiming") is current.get("recoveryTiming") is None
        assert [w["reason"] for w in records] == expected
        assert all(set(w) == {"at", "reason", "label"} and w["label"] for w in records)
        assert records == sorted(records, key=lambda w:datetime.fromisoformat(w["at"]))
        assert token not in json.dumps(snapshot) and sha256(token.encode()).hexdigest() not in json.dumps(snapshot)
        return records

    def screen(phase):
        if os.getenv("DG_WORK_UI") == "1":
            subprocess.run(["node", "ops/recovery_status_ux.cjs"], check=True, timeout=40, text=True,
                env=dict(os.environ, NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
                input=json.dumps(dict(port=stack.port, owner=stack.owner, auditor=auditor,
                                      attempt=scope["attempt"], phase=phase, delayed=delayed)))

    warnings([])
    screen("held")
    api(ledger+"/confirmation", consent)
    def submit():
        sent = api(path, dict(action="dispatch", revision=1, run=scope["run"], refresh=refresh))
        assert sent["state"] == "submitted"
        raise TimeoutError("lost after commit")

    def available(identity):
        return dict(scope=identity, observed=now().isoformat(), availableVms=1, quotaVms=1,
                    checks=sample_launch_checks(workSeconds=1))

    with ExitStack() as relays:
        initial = dict(config, refresh=quote["id"]) if delayed else config
        routed = relays.enter_context(alert_relay(initial, folder, dest))
        def delivered(reason="deadline"):
            with transaction(routed["outbox"]) as db:
                return db.execute("SELECT admin,hook FROM alarm WHERE reason=?", (reason,)).fetchone()

        with monitored_rehearsal(dict(routed, refresh=refresh), submit, available) as (scan, state):
            assert state == "unknown" and scan(empty) == "observing"
            sent = api(path)
            deadline = datetime.fromisoformat(sent["deadline"])
            assert (deadline-datetime.fromisoformat(sent["submittedAt"])).total_seconds() == 34
            api(endpoint, probe, 403, stack.owner)
            api(endpoint, dict(probe, run=str(uuid4())), 403, token)
            api(endpoint, dict(probe, refresh=quote["id"]), 409, token)
            assert api(endpoint, probe, 200, token) == {k:sent[k] for k in ("submittedAt","deadline")}
            api("/recovery-alerts", dict(scope, at=now().isoformat(), elapsedSeconds=1,
                reason="deadline", remaining=["Unknown"]), 409, token)
            if delayed:
                hook.status = 204
                wait_for(lambda: delivered("deadline-unavailable") == (1, 1), 23)
                assert len(hook.events) == 1 and hook.events[0][1]["reason"] == "deadline-unavailable"
                assert api(path)["state"] == "blocked" and api(ledger)["busy"]
                assert api(root+"/notifications")["total"] == before+1
                warnings(["deadline-unavailable"])
                before += 1
                relays.close()
                hook.events.clear()
                hook.status = 503
                routed = relays.enter_context(alert_relay(config, folder, dest))
                assert delivered("deadline-unavailable") == (1, 1)
                print("PASS missing deadline warned once, no invented date, resumed after relay restart", flush=True)
            wait_for_schedule(routed)
            if outage:
                stack.compose(stack.source, "stop")
                assert not stack.compose(stack.source, "ps", "--status", "running", "-q")
            elif not delayed:
                time.sleep(18)
                assert scan(empty) == "observing" and api(path)["state"] == "submitted"
                warnings([])
            assert now() < deadline and not hook.events
            if not (outage or delayed):
                screen("watching")
            time.sleep(max(0, (deadline-now()).total_seconds()) + .3)
            if not outage:
                wait_for(lambda: api(path)["state"] == "blocked", 9)
            wait_for(lambda: hook.events)
            key, alarm = hook.events[0]
            assert key == scope["attempt"].replace("-", "")+"-deadline"
            assert set(alarm) == set(SCOPE) | {"reason", "remaining", "at", "elapsedSeconds"}
            assert all(alarm[k] == v for k, v in scope.items())
            assert alarm["remaining"] == ["Unknown"] and alarm["reason"] == "deadline"
            assert datetime.fromisoformat(alarm["at"]) >= deadline and alarm["elapsedSeconds"] >= 34
            hook.status = 204
            wait_for(lambda: delivered() == (int(not outage), 1))
            assert len(hook.events) >= 2 and all(pair == (key, alarm) for pair in hook.events)
            attempts = len(hook.events)
            if outage:
                stack.compose(stack.source, "up", "--wait", "--no-build", "--wait-timeout", "75")
                wait_for(lambda: delivered() == (1, 1))
            assert api(path)["state"] == "blocked"
            current = api(ledger)
            assert current["busy"] and current["balance"]["reserved"] == held["heldYen"]
            inbox = api(root+"/notifications")
            assert inbox["total"] == before+1 and "回収期限を超過" in json.dumps(inbox, ensure_ascii=False)
            expected = ["deadline-unavailable", "deadline"] if delayed else ["deadline"]
            saved = warnings(expected)
            assert not api(ledger+"/history")["items"][0].get("recoveryWarnings")
            screen("blocked")
            print("PASS refreshed deadline, stable webhook retry, one administrator notice, slot held", flush=True)
            assert scan(empty) == "closed"
        assert api(path)["state"] == "pending" and not api(ledger)["busy"]
        api(endpoint, probe, 409, token)
        assert len(hook.events) == attempts and api(root+"/notifications")["total"] == before+2
        print("PASS only verified cleanup released the slot", mode or "online", flush=True)
        assert warnings(expected) == saved
        screen("pending")
        settle = dict(revision=api(path)["revision"], action="settle", actualYen=2)
        api(path, settle, 403, auditor)
        assert api(path, settle)["state"] == "settled"
        stack.compose(stack.source, "restart", "web")
        stack.compose(stack.source, "up", "--wait", "--no-recreate", "web")
        assert warnings(expected) == saved
        screen("settled")
        another = api("", dict(name="other trial project"))["id"]
        assert not api("/"+another+"/cloud/rehearsals/history?withRecovery=true")["items"]
        print("PASS scoped warning history, read-only audit, settlement and Web restart", flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["--outage"], ["--delayed"]):
        raise RuntimeError("Use assertions and optional --outage or --delayed")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        os.environ["DEMIGLACE_PORT"] = str(sock.getsockname()[1])
    try:
        stack.compose(stack.source, "up", "--build", "--wait", "--wait-timeout", "90")
        with TemporaryDirectory() as folder:
            secret = secrets.token_hex(32)
            hook, pin = webhook(Path(folder), secret)
            try:
                exercise(next(iter(sys.argv[1:]), ""), folder, hook, dict(port=hook.server_port, pin=pin, token=secret))
            finally:
                hook.shutdown()
                hook.server_close()
    finally:
        stack.compose(stack.source, "down", "-v", "--rmi", "local")
