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
import stat
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

import azure_observer as observer
from azure_isolation import local_info
import azure_standby as standby
from azure_standby import ticks, TICKS, WINDOW
import azure_wpf as wpf
import azure_windows as windows_fixture
from azure_wpf import encode, require
from cloud_quote_test import sample_launch_checks, sample_quote
import dispatch_restore_test as web
from handoff_supervisor import interrupt, private_store

QUIET = 30
EXPECTED_YEN = 35
HOLD_YEN = 95
JST = timezone(timedelta(hours=9))
SCOPE = dict(id="Y", provider="azure", account="demiglace-trial", region="test", sku="vm",
             image="windows-test", purchase="onDemand")
IDS = ("project", "attempt", "quote", "refresh", "run")


def now():
    return datetime.now(timezone.utc).isoformat()


def output_path(value, *, verify):
    # Resolving a user-supplied path first could contact a network share through a junction.
    path, info = local_info(value if verify else value.parent)
    require(stat.S_ISDIR(info.st_mode), "Expected local folder")
    if verify:
        return path
    require(value.name not in ("", ".", "..") and ":" not in value.name, "Expected new folder")
    result = path / value.name
    require(not os.path.lexists(result), "Output already exists")
    return result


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
    stopped = now()
    web.client("azure", hold, binding["refresh"], "refused")
    submitted = web.api(web.ledger + "/" + binding["attempt"])
    require(submitted["state"] == "submitted" and submitted["revision"] == 2 and
            submitted["refresh"] == binding["refresh"] and submitted["monitorRun"] == binding["run"],
            "Missing acknowledged dispatch")
    return submitted, stopped


def check_supervision(watch, submitted, removed, protected, *, network=None, failover=False, direct=False,
                      before_delivery=False, windows=False):
    takeover = isinstance(watch, dict) and watch.get("mode") == "primary-to-standby"
    fields = {"armedAt", "lookupAt", "controllerStoppedAt", "runtime", "mode", "reclaimed", "foreignPreserved"}
    if takeover:
        fields.add("takeover")
    require(not (failover or direct or before_delivery) or takeover, "Standby handoff missing")
    require(isinstance(watch, dict) and
            set(watch) == fields and
            watch["reclaimed"] == ["Address", "Disk", "NetworkInterface", "Snapshot", "Vm"] and
            watch["foreignPreserved"] is True and
            watch["runtime"] == "win-x64-self-contained" and (takeover or watch["mode"] == "independent-primary"),
            "Invalid observer or guest")
    start, end = ticks(submitted), ticks(removed)
    require(ticks(watch["armedAt"]) <= start <= ticks(watch["controllerStoppedAt"]) <=
            ticks(watch["lookupAt"]) < end and
            (protected is None or ticks(watch["lookupAt"]) <= ticks(protected) < end),
            "Unexpected controller lifetime")
    if takeover:
        handoff = watch["takeover"]
        require(isinstance(network, dict) and isinstance(handoff, dict), "Invalid standby handoff")
        if before_delivery or handoff.get("method") == standby.BEFORE_DELIVERY:
            require(windows and not direct and set(handoff) == {"method", "armedAt", "blockedAt",
                    "blockedWhileActive", "primaryStoppedAt", "claimedAt", "deadline"} and
                    handoff["method"] == standby.BEFORE_DELIVERY and handoff["blockedWhileActive"] is True and
                    ticks(watch["armedAt"]) <= ticks(handoff["armedAt"]) <= start and
                    ticks(watch["lookupAt"]) <= ticks(handoff["blockedAt"]) <= ticks(handoff["primaryStoppedAt"]) <=
                    ticks(handoff["claimedAt"]) <= (ticks(protected) if protected else end) and
                    end <= ticks(network["releasedAt"]) < ticks(handoff["deadline"]) == start + WINDOW*TICKS,
                    "Missing pre-delivery standby proof")
            return
        required = {"armedAt", "vmReleasedAt", "primaryStoppedAt", "claimedAt", "deadline",
                    "pending", "blockedWhileActive"}
        if direct or "method" in handoff or "blockedAt" in handoff:
            required.update(("method", "blockedAt"))
            require(set(handoff) == required and handoff["method"] == standby.METHOD and
                    ticks(handoff["vmReleasedAt"]) <= ticks(handoff["blockedAt"]) <= ticks(handoff["primaryStoppedAt"]),
                    "Missing direct standby proof")
        require(set(handoff) == required and
                handoff["blockedWhileActive"] is True and handoff["pending"] == standby.PENDING and
                ticks(watch["armedAt"]) <= ticks(handoff["armedAt"]) <= start and
                end <= ticks(handoff["vmReleasedAt"]) <= ticks(handoff["primaryStoppedAt"]) <=
                ticks(handoff["claimedAt"]) <= ticks(network["releasedAt"]) < ticks(handoff["deadline"]) ==
                start + WINDOW*TICKS, "Invalid standby handoff")


def check_infrastructure(info, removed, residual):
    require(isinstance(info, dict) and set(info) == {"releasedAt", "removed", "preserved"} and
            info["removed"] == ["Subnet", "VirtualNetwork", "NetworkSecurityGroup",
                                "ServiceEndpointPolicy", "WorkloadGroup", "NetworkGroup"] and
            info["preserved"] == ["Evidence", "Monitor"] and
            ticks(removed) <= ticks(info["releasedAt"]) <= ticks(residual),
            "Unverified network or temporary groups")


def check_binding(binding):
    kit = binding["kit"]
    require(set(binding) == {*IDS, "kit", "provider"} and binding["provider"] == "azure" and
            len({binding[k] for k in IDS}) == len(IDS) and
            all(str(UUID(binding[k])) == binding[k] and UUID(binding[k]).int for k in IDS) and
            set(kit) == {"Artifact", "Symbols", "Recipe"} and
            all(re.fullmatch("[0-9a-f]{64}", digest) for digest in kit.values()), "Invalid trial binding")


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
    check_infrastructure(observation.get("infrastructure"), removed, warnings[0]["at"])
    start = ticks(submitted["submittedAt"])
    require(start == ticks(trial["submittedAt"]) and
            start + WINDOW*TICKS == ticks(trial["deadline"]) == ticks(submitted["deadline"]), "Wrong deadline")
    seconds = elapsed(submitted["submittedAt"], protected, removed, observation["firstEmpty"], trial["confirmedAt"])
    require(row["recoveryTiming"] == dict(expectedSeconds=600, upperSeconds=WINDOW,
                                          elapsedSeconds=seconds), "Wrong elapsed time")
    return dict(recovery=observation["recovery"], infrastructure=observation["infrastructure"],
                residualAt=warnings[0]["at"],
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


def verify(output, digest, *, independent=False, infrastructure=False, failover=False, windows=False, direct=False,
           before_delivery=False):
    """Check the pinned synthetic summary and any recording without the disposable ledger."""
    raw = wpf.read_file(output / "rehearsal.json", 4096)
    require(sha256(raw).hexdigest() == digest, "Changed rehearsal summary")
    summary = json.loads(raw, object_pairs_hook=wpf.unique)
    check_binding(summary["binding"])
    windows = before_delivery or windows or "windowsSha256" in summary or (output / "windows.json").exists()
    if windows:
        infrastructure = True
        require("windowsSha256" in summary, "Missing startup proof")
        require(encode(summary) == raw and set(summary) == {
            "binding", "supervision", "infrastructure", "evidenceSha256", "recording", "recovery",
            "submittedAt", "protectedAt", "removedAt", "residualAt", "firstEmpty", "confirmedAt",
            "elapsedSeconds", "estimateYen", "pendingYen", "reestimatedYen", "actualYen",
            "simulationOnly", "liveAcceptance", "windowsSha256"
        }, "Unexpected startup summary")
    if direct or failover or infrastructure or "infrastructure" in summary:
        check_infrastructure(summary.get("infrastructure"), summary["removedAt"], summary["residualAt"])
        independent = True
    if independent or "supervision" in summary:
        check_supervision(summary.get("supervision"), summary["submittedAt"], summary["removedAt"],
                          summary["protectedAt"], network=summary.get("infrastructure"), failover=failover,
                          direct=direct, before_delivery=before_delivery, windows=windows)
    check_recovery(summary["recovery"], summary["evidenceSha256"], summary["protectedAt"])
    if windows:
        proof = windows_fixture.verify(output, summary)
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
        receipt = wpf.read_archive(archive, summary["binding"], summary["evidenceSha256"], decode=True)
        if windows:
            windows_fixture.check_duration(proof["capture"], receipt["movie"]["durationMs"])
    return summary


def rehearse(output, *, withhold=False, failover=False, windows=False, lose_ack=None, before_delivery=False):
    require(not before_delivery or (failover and windows), "Early failover requires a Windows transfer")
    require(lose_ack is None or (windows and not withhold and lose_ack in ("movie", "receipt")),
            "Unexpected acknowledgment mode")
    output.mkdir()
    archive = output / "recording"
    with private_store() as store, TemporaryDirectory(prefix="dg52-build-") as build:
        out, kit = wpf.build(Path(build), self_contained=True)
        auditor = web.start_rehearsal()
        body = offer(kit)
        check_budget(body)
        monitor, token = web.new_monitor("azure")
        hold, fresh, _ = web.reserve("azure", monitor, token, quote_body=body)
        binding = binding_for(hold, fresh, monitor, kit)
        check_binding(binding)
        ready(hold, fresh, monitor, token, auditor)
        print("PASS G1 isolated simulation, self-contained win-x64 guest, approval and budget", flush=True)
        submitted, stopped, record = observer.exercise(
            store, monitor, binding, token, web.port, web.pin, HOLD_YEN, out, archive, withhold,
            lambda: dispatch(store, hold, binding), failover=failover, windows=windows, lose_ack=lose_ack,
            before_delivery=before_delivery)
        require(web.owner.encode() not in b64decode(record.pop("packet"), validate=True),
                "Owner session in lookup-only handoff")
    pin, protected, removed = record["recording"], record["protected"], record["removed"]
    observation = record["observation"]
    watch = dict(armedAt=record["armed"], lookupAt=record["lookup"], controllerStoppedAt=stopped,
                 reclaimed=observation["reclaimed"], foreignPreserved=observation["foreignPreserved"],
                 mode="independent-primary", runtime="win-x64-self-contained")
    if failover:
        watch.update(mode="primary-to-standby", takeover=record["takeover"])
    check_supervision(watch, submitted["submittedAt"], removed, protected,
                      network=observation["infrastructure"], direct=failover and not before_delivery,
                      before_delivery=before_delivery, windows=windows)
    print(f"PASS G2 SaveDraft exception, recording {record['delivery']}", flush=True)
    print("PASS G3 pre-armed independent observer, stopped controller, no second dispatch", flush=True)
    if before_delivery:
        print("PASS G3 primary stopped with guest staged, standby released transfer and recovered", flush=True)
    elif failover:
        print("PASS G3 direct standby, commands closed before primary stop, four residuals, original deadline",
              flush=True)
    history = web.api(web.ledger + "/history?withRecovery=true")
    result = validate_closure(binding, submitted, observation, history, protected, removed, pin)
    print("PASS G4 workload and network recovered, protected storage retained, two fresh empty scans", flush=True)
    revised = None
    if pin:
        receipt = wpf.read_archive(archive, binding, pin, decode=True)
        revised = reprice(binding, result["elapsedSeconds"])
        again = web.api(web.ledger + "/history?withRecovery=true")
        require(result == validate_closure(binding, submitted, observation, again, protected, removed, pin),
                "Repricing changed the reservation")
    report = dict(simulationOnly=True, liveAcceptance="unverified", binding=binding, evidenceSha256=pin,
                  supervision=watch,
                  recording="replayed" if pin else "missing", submittedAt=submitted["submittedAt"],
                  protectedAt=protected, removedAt=removed, reestimatedYen=revised, **result)
    if windows:
        report["windowsSha256"] = record["windowsSha256"]
        proof = windows_fixture.verify(output, report)
        if pin:
            windows_fixture.check_duration(proof["capture"], receipt["movie"]["durationMs"])
        expected = [] if withhold else windows_fixture.ACKNOWLEDGMENTS[lose_ack]
        require(proof["responses"] == expected, "Wrong transfer simulation")
        print("PASS synthetic Windows startup, one sign-in, create-only transfer:",
              ",".join(expected) or "withheld", flush=True)
    data = encode(report)
    wpf.write_once(output / "rehearsal.json", data)
    return sha256(data).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--output", type=Path, required=True, help="New evidence folder, or existing one for --verify")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--withhold", action="store_true", help="Run the guest but withhold recording delivery")
    mode.add_argument("--verify", metavar="SHA256", help="Check saved evidence offline with the original digest")
    parser.add_argument("--require-independent", action="store_true",
                        help="Exclude earlier recordings without a pre-armed observer")
    parser.add_argument("--require-infrastructure", action="store_true",
                        help="Require the independent observer, network and both temporary groups")
    parser.add_argument("--failover", action="store_true",
                        help="Interrupt the primary after VM release and continue with the pre-armed standby")
    parser.add_argument("--require-failover", action="store_true",
                        help="Require evidence of the stopped primary and a successful standby takeover")
    parser.add_argument("--require-direct", action="store_true",
                        help="Require direct continuation after the VM has been released")
    parser.add_argument("--before-delivery", action="store_true",
                        help="In --windows --failover, interrupt after WPF capture but before delivery")
    parser.add_argument("--require-before-delivery", action="store_true",
                        help="Require a standby takeover while the guest still has the recording")
    parser.add_argument("--windows", action="store_true",
                        help="Simulate Windows provisioning, one sign-in and a separate local storage process")
    mode.add_argument("--lose-ack", choices=("movie", "receipt"),
                      help="Simulate an unknown create response for one object in --windows mode")
    parser.add_argument("--require-windows", action="store_true",
                        help="Require a matching synthetic Windows startup record during verification")
    args = parser.parse_args()
    if args.before_delivery and not (args.windows and args.failover):
        parser.error("--before-delivery requires --windows --failover")
    if args.require_before_delivery and not (args.verify or args.before_delivery):
        parser.error("--require-before-delivery requires --verify or --before-delivery")
    if args.require_direct and (args.before_delivery or args.require_before_delivery):
        parser.error("Choose one handoff point")
    if args.lose_ack and not args.windows:
        parser.error("--lose-ack requires --windows")
    if args.verify is not None and args.windows or args.require_windows and not (args.verify or args.windows):
        parser.error("Use --windows for a new trial or --require-windows for verification")
    if args.require_direct and not (args.verify or args.failover):
        parser.error("--require-direct needs --verify or --failover")
    if args.verify is not None and args.failover or args.require_failover and not (args.verify or args.failover):
        parser.error("Use --failover for a new trial or --require-failover for verification")
    if os.name != "nt" or not __debug__ or Path.cwd() != wpf.ROOT:
        parser.error("Run on Windows at the repository root with normal Python checks enabled")
    digest = args.verify
    try:
        output = output_path(args.output, verify=digest is not None)
    except (OSError, ValueError):
        parser.exit(2, "HOLD DG52 REHEARSAL | local folder required | NO LAUNCH\n")
    if digest is None:
        try:
            digest = rehearse(output, withhold=args.withhold, failover=args.failover, windows=args.windows,
                              lose_ack=args.lose_ack, before_delivery=args.before_delivery)
        finally:
            web.compose(web.source, "down", "-v", "--rmi", "local")
    try:
        result = verify(output, digest, independent=args.require_independent,
                        infrastructure=args.verify is None or args.require_infrastructure,
                        failover=args.require_failover, direct=args.require_direct or args.failover and not args.before_delivery,
                        windows=args.require_windows or args.windows,
                        before_delivery=args.require_before_delivery or args.before_delivery)
    except Exception:
        # Local paths and untrusted receipt fields are not part of a shareable verification result.
        parser.exit(2, "HOLD DG52 REHEARSAL | saved evidence unverified | NO LAUNCH\n")
    print(f"PASS G5 simulation only, recording={result['recording']}, billing pending, live acceptance unverified")
    print("Observer", result.get("supervision", {}).get("mode", "legacy"))
    print("Infrastructure", "simulated" if "infrastructure" in result else "unverified")
    if "windowsSha256" in result:
        print("Windows startup simulated, live sign-in unverified")
    print("Report SHA256", digest)
