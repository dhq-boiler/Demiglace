"""Exercise the Azure recovery contract with a disposable local ledger and the synthetic WPF guest."""
import argparse
from base64 import b64decode
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

import azure_wpf as wpf
from azure_wpf import encode, require
from cloud_quote_test import sample_launch_checks, sample_quote
import dispatch_restore_test as web
from handoff_supervisor import CLIENT, interrupt, private_store, recover

WINDOW = 1800
QUIET = 30
EXPECTED_YEN = 35
HOLD_YEN = 95
JST = timezone(timedelta(hours=9))
SCOPE = dict(id="Y", provider="azure", account="demiglace-trial", region="test", sku="vm",
             image="windows-test", purchase="onDemand")
IDS = ("project", "attempt", "quote", "refresh", "run")
TICKS = 10_000_000


def now():
    return datetime.now(timezone.utc).isoformat()


def offer(kit):
    current = datetime.now(timezone.utc)
    body = sample_quote(current, current.astimezone(JST).date().replace(day=1).isoformat())
    body["demand"].update(manual="Y", gpu=False, debugger=False, workloadDigest=sha256(encode(kit)).hexdigest())
    azure, = [o for o in body["offers"] if o["scope"]["provider"] == "azure"]
    azure.update(seconds=600, upperSeconds=WINDOW)
    azure["rate"].update(diskImage=1, ipTransfer=1, videoTransfer=2, videoStorage=1)
    body["offers"] = [azure]
    return body


def check_budget(body):
    def compare(expected=None, *, ledger=None, fit=None, rate=None, scope=None, seconds=WINDOW):
        candidate = deepcopy(body)
        candidate["ledger"].update(ledger or {})
        item, = candidate["offers"]
        item["upperSeconds"] = seconds
        item["fit"].update(fit or {})
        item["scope"].update(scope or {})
        item["rate"].update(rate or {})
        quote = web.api(web.root + "/cloud/quotes", candidate)
        row, = quote["rows"]
        require(quote["simulationOnly"] is True and row.get("excluded") == expected and
                quote.get("selected") == (None if expected else "Y"), "Unexpected quote decision")

    for key in ("connected", "approvedRegion", "exportAllowed", "licensed"):
        compare("scope", fit={key: False})
    compare("scope", scope={"account": "unrelated"})
    compare("capability", fit={"interactive": False})
    compare("price", rate={"videoStorage": None})
    compare("busy", ledger={"cleanupConfirmed": False})
    compare("ledger", ledger={"pending": None})
    compare("policy", scope={"purchase": "spot"})
    for delta in (-1, 0, 1):
        compare("monthlyCap" if delta > 0 else None, ledger={"pending": 3000 - HOLD_YEN + delta})
        compare("trialCap" if delta > 0 else None, rate={"software": 500 - HOLD_YEN + delta})
        compare("deadline" if delta > 0 else None, seconds=WINDOW + delta)


def ready(hold, fresh, monitor, token, auditor):
    route = web.root + "/cloud/quotes/" + fresh + "?withTrial=true"
    details = web.api(route)
    approval = details["confirmation"]
    require(approval["action"] == "confirm" and approval["attempt"] == hold["attempt"] and
            approval["run"] == monitor["run"] and approval["issue"] == monitor["issue"] and
            approval["refresh"] == fresh, "Confirmation is for a different rehearsal")
    require("confirmation" not in web.api(route, actor=auditor), "Auditor was offered a confirmation")
    web.api(web.ledger + "/confirmation", approval, 403, auditor)
    web.api(web.ledger + "/confirmation", approval)
    probe = {k: monitor[k] for k in ("provider", "attempt", "run", "region")}
    probe["refresh"] = fresh
    for other in (dict(probe, run=str(uuid4())), dict(probe, attempt=str(uuid4()))):
        web.api("/recovery-ready", other, 403, token)
    for changes, expected in [({"canCreate": False}, "permission"), ({"canInspect": False}, "permission"),
                              ({"canDelete": False}, "permission"), ({"canDelete": None}, "unknown"),
                              ({"recoverySeconds": QUIET-1}, "recovery-window"),
                              ({"workSeconds": WINDOW-QUIET+1}, "recovery-window"),
                              ({"workSeconds": WINDOW-QUIET}, None)]:
        challenge = web.api("/recovery-ready", probe, 200, token)
        require(challenge["scope"] == hold["scope"], "Observer has the wrong scope")
        sample = dict(scope=hold["scope"], observed=challenge["issued"], availableVms=1, quotaVms=1,
                      checks=sample_launch_checks(**changes))
        if expected is None:
            issued = datetime.fromisoformat(challenge["issued"])
            for offset in (-1, 60):
                bad = dict(sample, observed=(issued + timedelta(seconds=offset)).isoformat())
                web.api("/recovery-ready", dict(probe, challenge=challenge["challenge"], observation=bad),
                        409, token)
        response = web.api("/recovery-ready", dict(probe, challenge=challenge["challenge"], observation=sample,
                                                  watchSilence=True), 200 if expected else 204, token)
        if expected:
            require(response == {"reason": expected}, "Invalid readiness accepted")
            web.client("azure", hold, fresh, "refused")
    require(web.api(web.ledger + "/" + hold["attempt"]) == hold, "Unexpected dispatch")


def binding_for(hold, fresh, monitor, kit):
    require(hold["simulationOnly"] is True and hold["state"] == "held" and hold["scope"] == SCOPE and
            hold["heldYen"] == HOLD_YEN and hold["monitorRun"] == monitor["run"] and
            hold["attempt"] == monitor["attempt"] and hold["project"] == monitor["project"] and
            hold["quote"] == monitor["rehearsalQuote"], "Unexpected reservation")
    for quote_id in (hold["quote"], fresh):
        quote = web.api(web.root + "/cloud/quotes/" + quote_id)
        row, = quote["rows"]
        require(quote["simulationOnly"] is True and quote["selected"] == row["id"] == SCOPE["id"] and
                quote["input"]["demand"]["workloadDigest"] == sha256(encode(kit)).hexdigest() and
                quote["input"]["offers"][0]["scope"] == SCOPE and row["trialYen"] == EXPECTED_YEN and
                row["requiredYen"] == HOLD_YEN and quote["id"] == quote_id, "Unpinned workload or price")
    return dict(project=hold["project"], run=monitor["run"], attempt=hold["attempt"], provider="azure",
                quote=hold["quote"], refresh=fresh, kit=kit)


def dispatch(store, hold, binding):
    request = dict(Port=web.port, Pin=web.pin, Token=web.owner, Project=binding["project"],
                   Attempt=binding["attempt"], Quote=binding["quote"], Refresh=binding["refresh"],
                   Provider="azure", Held=hold["heldYen"], Run=binding["run"], IssuedAt=hold["heldAt"],
                   Store=store, Kit=binding["kit"])
    interrupt(request, "accepted")
    web.client("azure", hold, binding["refresh"], "refused")
    submitted = web.api(web.ledger + "/" + binding["attempt"])
    require(submitted["state"] == "submitted" and submitted["revision"] == 2 and
            submitted["refresh"] == binding["refresh"] and submitted["monitorRun"] == binding["run"],
            "Missing acknowledged dispatch")
    return submitted


def restore_monitor(store, monitor, binding, token):
    expected = dict(monitor, lookupOnly=True, kit=binding["kit"])
    for changed in (dict(expected, run=str(uuid4())), dict(expected, lookupOnly=False),
                    dict(expected, kit=dict(binding["kit"], Symbols="0"*64))):
        require(recover(store, changed) is None, "Wrong recovery context")
    handoff = recover(store, expected)
    require(handoff and handoff["Refresh"] == binding["refresh"] and recover(store, expected) == handoff,
            "No stable lookup-only receipt")
    raw = b64decode(handoff["Packet"], validate=True)
    entry = json.loads(raw)
    plan = entry["request"]["plan"]
    require(entry["lookupOnly"] is True and entry["operation"] is None and entry["monitorRun"] == binding["run"]
            and all(secret.encode() not in raw for secret in (web.owner, token))
            and plan["artifactDigest"] == binding["kit"]["Artifact"] and plan["symbolDigest"] == binding["kit"]["Symbols"]
            and plan["recipeDigest"] == binding["kit"]["Recipe"], "Wrong kit or operation in handoff")
    return dict(Port=web.port, Pin=web.pin, Token=token, Project=binding["project"], Attempt=binding["attempt"],
                Quote=binding["quote"], Provider="azure", Held=HOLD_YEN, Run=binding["run"], Kit=binding["kit"],
                Monitor=True, WatchSilence=True, **handoff)


def reclaim(fixture):
    def report(data):
        result = subprocess.run(CLIENT + ["--dispatch-loopback"], input=encode(data) + b"\n",
                                capture_output=True, check=True, timeout=65)
        return result.stdout.decode().splitlines()

    for wrong in (dict(fixture, Attempt=str(uuid4())), dict(fixture, Digest="0"*64),
                  dict(fixture, Kit=dict(fixture["Kit"], Artifact="0"*64))):
        require(report(wrong) == ["rejected"], "Foreign handoff accepted")
    receipt, status = report(fixture)
    require(status == "confirmed", "Recovery unconfirmed")
    return json.loads(receipt)


def check_binding(binding):
    kit = binding["kit"]
    require(set(binding) == {*IDS, "kit", "provider"} and binding["provider"] == "azure" and
            len({binding[k] for k in IDS}) == len(IDS) and
            all(str(UUID(binding[k])) == binding[k] and UUID(binding[k]).int for k in IDS) and
            set(kit) == {"Artifact", "Symbols", "Recipe"} and
            all(re.fullmatch("[0-9a-f]{64}", digest) for digest in kit.values()), "Invalid trial binding")


def ticks(value):
    # datetime alone truncates the last .NET tick at the 30-second boundary.
    match = re.fullmatch(r"([0-9-]{10}T[0-9:]{8})(?:\.([0-9]{1,7}))?(?:Z|\+00:00)", value)
    require(match, "Expected UTC timestamp")
    whole = datetime.fromisoformat(match[1]) - datetime(1970, 1, 1)
    return (whole.days * 86400 + whole.seconds) * TICKS + int((match[2] or "").ljust(7, "0"))


def elapsed(submitted, protected, removed, first_empty, confirmed):
    start, deleted, first, end = map(ticks, (submitted, removed, first_empty, confirmed))
    require(start <= deleted <= first and (protected is None or start <= ticks(protected) <= deleted)
            and end-first >= QUIET*TICKS and end-start < WINDOW*TICKS, "Invalid cleanup timeline")
    return (end-start + TICKS-1) // TICKS


def check_recovery(recovery, pin, protected):
    require((pin is None and protected is None) or
            (protected is not None and isinstance(pin, str) and re.fullmatch("[a-f0-9]{64}", pin)),
            "Missing or inconsistent recording receipt")
    require(recovery == dict(activity="Succeeded", foreignResource="Alert",
                             evidence="Stored" if pin else "Failed",
                             residuals=["Address", "Disk", "NetworkInterface", "Snapshot"]),
            "Invalid mock recovery evidence")


def validate_closure(binding, submitted, observation, history, protected, removed, pin):
    check_binding(binding)
    require(observation["recordingSha256"] == pin, "Wrong recording handed to monitor")
    check_recovery(observation["recovery"], pin, protected)
    row, = history["items"]
    trial = row["trial"]
    balance = history["summary"]["balance"]
    require(history["total"] == 1 and history["summary"]["simulationOnly"] is True and
            row["synthetic"] is True and observation["simulationOnly"] is True and
            submitted["simulationOnly"] is True and trial["simulationOnly"] is True, "Not an isolated simulation")
    for key in IDS:
        field = "monitorRun" if key == "run" else key
        require(submitted[field] == trial[field] == binding[key] == observation[key], "Mixed trial")
    require(trial["scope"] == submitted["scope"] == SCOPE
            and all(observation[k.lower()] == v for k, v in binding["kit"].items()), "Mixed scope or kit")
    require(submitted["state"] == "submitted" and submitted["revision"] == 2 and
            trial["state"] == "pending" and trial.get("actualYen") is None and history["summary"]["busy"] is False
            and row["estimate"] == EXPECTED_YEN and trial["heldYen"] == submitted["heldYen"] == HOLD_YEN
            and balance == dict(reserved=0, pending=HOLD_YEN, settled=0, remaining=3000-HOLD_YEN),
            "Recovery must leave the estimate unbilled")
    warnings = row["recoveryWarnings"]
    require([w["reason"] for w in warnings] == ["resources-present"] and
            ticks(removed) <= ticks(warnings[0]["at"]) < ticks(observation["firstEmpty"]),
            "The empty scan was not restarted after the residual alert")
    start = ticks(submitted["submittedAt"])
    require(start == ticks(trial["submittedAt"]) and
            start + WINDOW*TICKS == ticks(trial["deadline"]) == ticks(submitted["deadline"]), "Wrong deadline")
    seconds = elapsed(submitted["submittedAt"], protected, removed, observation["firstEmpty"], trial["confirmedAt"])
    require(row["recoveryTiming"] == dict(expectedSeconds=600, upperSeconds=WINDOW,
                                          elapsedSeconds=seconds), "Wrong elapsed time")
    return dict(recovery=observation["recovery"], residualAt=warnings[0]["at"],
                firstEmpty=observation["firstEmpty"], confirmedAt=trial["confirmedAt"],
                elapsedSeconds=seconds, estimateYen=EXPECTED_YEN, pendingYen=HOLD_YEN, actualYen=None)


def reprice(binding, seconds):
    path = web.root + "/cloud/quotes"
    body = offer(binding["kit"])
    body["ledger"]["pending"] = HOLD_YEN
    item, = body["offers"]
    item.update(timingSource="measured", timingAttempt=binding["attempt"], seconds=1)
    web.api(path, dict(body, offers=[dict(item, timingAttempt=str(uuid4()))]), 404)
    web.api(path, dict(body, demand=dict(body["demand"], workloadDigest="0"*64)), 409)
    quote = web.api(path, body)
    offer_used, = quote["input"]["offers"]
    row, = quote["rows"]
    minutes = (seconds + 59) // 60
    require(quote["simulationOnly"] is True and quote["selected"] == row["id"] == SCOPE["id"] and
            offer_used["timingSource"] == "measured" and offer_used["timingAttempt"] == binding["attempt"] and
            offer_used["seconds"] == seconds and row["billedSeconds"] == 60*minutes and
            row["trialYen"] == 3*minutes + 5 and row["requiredYen"] == HOLD_YEN, "Wrong simulated re-estimate")
    return row["trialYen"]


def verify(output, digest):
    """Check the pinned synthetic summary and any recording without the disposable ledger."""
    raw = wpf.read_file(output / "rehearsal.json", 4096)
    require(sha256(raw).hexdigest() == digest, "Changed rehearsal summary")
    summary = json.loads(raw, object_pairs_hook=wpf.unique)
    check_binding(summary["binding"])
    check_recovery(summary["recovery"], summary["evidenceSha256"], summary["protectedAt"])
    seconds = elapsed(summary["submittedAt"], summary["protectedAt"], summary["removedAt"],
                      summary["firstEmpty"], summary["confirmedAt"])
    require(ticks(summary["removedAt"]) <= ticks(summary["residualAt"]) < ticks(summary["firstEmpty"]),
            "Invalid empty scan reset")
    require(summary["simulationOnly"] is True and summary["liveAcceptance"] == "unverified" and
            summary["actualYen"] is None and summary["pendingYen"] == HOLD_YEN and
            summary["estimateYen"] == EXPECTED_YEN and summary["elapsedSeconds"] == seconds,
            "Invalid simulated ledger")
    archive = output / "recording"
    if summary["recording"] == "missing":
        require(summary["evidenceSha256"] is None and summary["protectedAt"] is None and
                summary["reestimatedYen"] is None and not archive.exists(), "Inconsistent missing recording")
    else:
        require(summary["recording"] == "replayed" and summary["protectedAt"] is not None and
                summary["reestimatedYen"] == 3 * ((seconds + 59) // 60) + 5, "Invalid replay summary")
        wpf.read_archive(archive, summary["binding"], summary["evidenceSha256"], decode=True)
    return summary


def rehearse(output, *, withhold=False):
    output.mkdir()
    archive = output / "recording"
    pin = protected = failure = None
    with private_store() as store:
        with TemporaryDirectory(prefix="dg52-guest-") as vm:
            out, kit = wpf.build(Path(vm))
            auditor = web.start_rehearsal()
            body = offer(kit)
            check_budget(body)
            monitor, token = web.new_monitor("azure")
            hold, fresh, _ = web.reserve("azure", monitor, token, quote_body=body)
            binding = binding_for(hold, fresh, monitor, kit)
            check_binding(binding)
            ready(hold, fresh, monitor, token, auditor)
            print("PASS G1 Azure-only simulated scope, release, permissions, capacity, approval and budget", flush=True)
            submitted = dispatch(store, hold, binding)
            try:
                pin = wpf.protect(out, Path(vm)/"work", archive, binding, withhold=withhold)
                if withhold:
                    require(pin is None and not archive.exists(), "Unexpected recording delivery")
                    print("PASS G2 SaveDraft exception observed, recording delivery withheld", flush=True)
                else:
                    require(pin, "Missing recording receipt")
                    protected = now()
                    print("PASS G2 SaveDraft exception and recording secured before guest removal", flush=True)
            except Exception as error:
                # A failed recording must not strand the reservation or start another guest.
                failure = error
        removed = now()
        require(not Path(vm).exists(), "Guest output survived cleanup")
        fixture = restore_monitor(store, monitor, binding, token)
    print("PASS G3 interrupted supervisor, sealed handoff, no second dispatch", flush=True)
    observation = reclaim(dict(fixture, RecordingSha256=pin))
    history = web.api(web.ledger + "/history?withRecovery=true")
    result = validate_closure(binding, submitted, observation, history, protected, removed, pin)
    print("PASS G4 recovered after delayed history and residuals, two fresh empty scans", flush=True)
    if failure is not None:
        raise failure
    revised = None
    if pin:
        wpf.read_archive(archive, binding, pin, decode=True)
        revised = reprice(binding, result["elapsedSeconds"])
        again = web.api(web.ledger + "/history?withRecovery=true")
        require(result == validate_closure(binding, submitted, observation, again, protected, removed, pin),
                "Repricing changed the reservation")
    report = dict(simulationOnly=True, liveAcceptance="unverified", binding=binding, evidenceSha256=pin,
                  recording="replayed" if pin else "missing", submittedAt=submitted["submittedAt"],
                  protectedAt=protected, removedAt=removed, reestimatedYen=revised, **result)
    data = encode(report)
    wpf.write_once(output / "rehearsal.json", data)
    return sha256(data).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New evidence folder, or existing one for --verify")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--withhold", action="store_true", help="Run the guest but withhold recording delivery")
    mode.add_argument("--verify", metavar="SHA256", help="Check saved evidence offline with the original digest")
    args = parser.parse_args()
    if os.name != "nt" or not __debug__ or Path.cwd() != wpf.ROOT:
        parser.error("Run on Windows at the repository root with normal Python checks enabled")
    output = args.output.resolve()
    digest = args.verify
    if digest is None:
        try:
            digest = rehearse(output, withhold=args.withhold)
        finally:
            web.compose(web.source, "down", "-v", "--rmi", "local")
    result = verify(output, digest)
    print(f"PASS G5 simulation only, recording={result['recording']}, billing pending, live acceptance unverified")
    print("Report SHA256", digest)
