"""The AWS guardian owns cleanup. Workers cannot advance a job from a recorded send intent."""

import re
from contextlib import contextmanager, nullcontext

from authority import SHA, Contended, Refused, require
from botocore import exceptions as sdk

PREPARE_UNTIL = 240
LAUNCH_UNTIL = 600
STOP_EARLY = 330
QUIET = 30


class DiscardedReply(TimeoutError):
    """Only the dedicated recovery trial discards a successful launch reply."""


def discard_success(http_response, model, **kwargs):
    # The SDK has finished its single request. Do not read or log the response body or IDs.
    if model.name == "RunInstances" and http_response.status_code == 200:
        raise DiscardedReply()


@contextmanager
def response_loss(spec):
    client, args = spec
    require(
        args["MinCount"] == args["MaxCount"] == 1 and not args.get("DryRun")
        and client.meta.config.retries.get("total_max_attempts") == 1,
        "single-send",
    )
    events = client.meta.events
    event = "after-call.ec2.RunInstances"
    events.register_last(event, discard_success)
    try:
        yield
    finally:
        events.unregister(event, discard_success)


def record_loss(trial):
    # The independent inventory can bind the instance while the sender is still returning.
    for _ in range(3):
        row = trial.read()
        if (row.get("recoveryDrill") is not True or row["phase"] != "watching" or not row.get("sent")
                or row.get("discarded") or row.get("terminate") or row.get("cancelled")):
            return
        try:
            trial.update(row, discarded=trial.now())
            return
        except Contended:
            continue


def allowed(trial, row):
    try:
        trial.permitted(row)
        return True
    except Refused:
        return False


def before_send(trial, row, phase, cutoff):
    current = trial.read()
    require(current["phase"] == phase and current["version"] == row["version"], "changed")
    trial.permitted(current)
    require(trial.now() < current["start"] + cutoff, "late-worker")


def setup(trial, cloud):
    row = trial.read()
    if row["phase"] != "planning":
        return
    before_send(trial, row, "planning", PREPARE_UNTIL)
    plan = cloud.plan(row)
    cloud.check_guard(row)
    before_send(trial, row, "planning", PREPARE_UNTIL)
    require(type(plan["yen"]) is int and 0 < plan["yen"] <= row["charge"], "price")
    require(row["start"] <= plan["priced"] <= trial.now(), "quote")
    row = trial.update(row, protect=True, phase="creating", create=trial.now(), plan=plan)
    before_send(trial, row, "creating", PREPARE_UNTIL)
    stack = cloud.create(row)
    trial.update(row, stack=stack)


def launch_once(trial, cloud):
    row = trial.read()
    if row["phase"] != "armed":
        return
    before_send(trial, row, "armed", LAUNCH_UNTIL)
    require(trial.now() - row["armed"] < 90, "stale-guard")
    row = trial.update(row, protect=True, phase="preflight")
    spec, fingerprint = cloud.stage(row)
    cloud.check_guard(row)
    before_send(trial, row, "preflight", LAUNCH_UNTIL)
    require(0 <= trial.now() - row["plan"]["priced"] < 900, "stale-quote")
    require(0 <= trial.now() - row["armed"] < 90, "stale-guard")
    if row["mode"] == "rehearsal":
        trial.update(row, phase="draining", dry=True, spec=fingerprint)
        return
    require(row["mode"] == "wpf", "mode")
    with response_loss(spec) if row.get("recoveryDrill") else nullcontext():
        row = trial.update(row, protect=True, phase="watching", sent=trial.now(), spec=fingerprint)
        before_send(trial, row, "watching", LAUNCH_UNTIL)
        try:
            cloud.send(spec)
        except DiscardedReply:
            record_loss(trial)


def hold(trial, row, reason):
    if row.get("hold") != reason:
        trial.update(row, hold=reason)
    return "hold"


def check_failure(step, exc):
    # Exception messages can contain account identifiers, request parameters and SDK responses.
    if isinstance(exc, Refused) and str(exc) in ("recovery-policy", "occupied", "foreign-interface"):
        return str(exc), False
    if isinstance(exc, (TimeoutError, ConnectionError, sdk.ConnectionError, sdk.HTTPClientError)):
        return step + "-unavailable", True
    if isinstance(exc, sdk.ClientError):
        code = exc.response.get("Error", {}).get("Code")
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if code in (
            "AccessDenied",
            "AccessDeniedException",
            "UnauthorizedOperation",
            "Client.UnauthorizedOperation",
        ):
            return step + "-denied", False
        if status in (408, 429, 500, 502, 503, 504) or code in (
            "Throttling",
            "ThrottlingException",
            "RequestLimitExceeded",
            "TooManyRequestsException",
            "RequestTimeout",
            "RequestTimeoutException",
            "InternalFailure",
            "InternalError",
            "ServiceUnavailable",
        ):
            return step + "-unavailable", True
    return step + "-error", False


def preflight(trial, cloud, row, network):
    def drain(reason):
        trial.update(row, phase="draining", network=network, fault=reason)
        return "wait"

    candidate = dict(row, network=network)
    cutoff = row["start"] + LAUNCH_UNTIL
    if trial.now() >= cutoff:
        return drain(row.get("lastCheck", "preflight-timeout"))
    for step, check in (
        ("inventory", cloud.inventory),
        ("recovery-simulation", cloud.check_reaper_policy),
        ("recovery-assume", cloud.check_reaper_session),
    ):
        try:
            result = check(candidate)
            if step == "inventory":
                require(result[0] == "absent", "occupied")
        except Contended:
            raise
        except Exception as exc:  # noqa: BLE001 - Only transient reads may be repeated before the cutoff.
            reason, temporary = check_failure(step, exc)
            if not temporary or trial.now() >= cutoff:
                return drain(reason)
            if row.get("lastCheck") != reason:
                trial.update(row, lastCheck=reason)
            return "wait"
        checked = trial.now()
        if checked >= cutoff:
            return drain("preflight-timeout")
    trial.update(row, protect=True, phase="armed", network=network, armed=checked)
    return "launch"


def preparing(trial, cloud, row, elapsed, authorized):
    if row["phase"] in ("booked", "planning"):
        if not authorized or elapsed >= PREPARE_UNTIL or row.get("fault"):
            trial.finish(row, row.get("fault", "not-started"))
            return "done"
        if row["phase"] == "booked":
            trial.update(row, phase="planning", protect=True)
            return "setup"
        return "wait"
    status, stack, network = cloud.identify(row)
    if not row.get("stack") and stack:
        row = trial.update(row, stack=stack)
    if status == "rolled-back":
        # The launcher never received a completed network. Verify the rollback events before deleting.
        require(not row.get("sent") and not row.get("network"), "unexpected-rollback")
        return request_delete(trial, cloud, row, rollback=True)
    if status != "ready":
        if status == "failed" or trial.now() >= row["deadline"]:
            return hold(trial, row, "stack-" + status)
        return "wait"
    if not authorized or row.get("fault") or row.get("hold"):
        trial.update(row, phase="draining", network=network)
        return "wait"
    return preflight(trial, cloud, row, network)


def request_delete(trial, cloud, row, rollback=False):
    cloud.before_delete(row, rollback)
    row = trial.update(row, phase="deleting", deleting=trial.now())
    cloud.delete_stack(row)
    return "wait"


def audit_delete(trial, cloud, row):
    state = cloud.deletion(row)
    if state == "complete":
        row = trial.update(row, phase="verified", deleted=trial.now())
        return close(trial, row)
    if state == "failed" or trial.now() >= max(row["deadline"], row["deleting"] + 180):
        return hold(trial, row, "delete-" + state)
    return "wait"


def close(trial, row):
    verdict = row.get("proof", {}).get("result", "unconfirmed")
    if verdict == "observed" and not row.get("terminate", {}).get("evidence"):
        # A receipt recovered after an emergency stop cannot establish when it was secured.
        verdict = "unconfirmed"
    if row.get("dry"):
        verdict = "dry-run"
    if not row.get("sent") and not row.get("dry"):
        verdict = row.get("fault", "not-started")
    if trial.now() >= row["deadline"]:
        verdict = "late"
    trial.finish(row, verdict)
    return "done"


def drained(trial, cloud, row, now):
    if not row.get("firstZero"):
        trial.update(row, firstZero=now, phase="draining")
        return "wait"
    if now - row["firstZero"] < QUIET:
        return "wait"
    if not row.get("zeros"):
        row = trial.update(row, zeros=[row["firstZero"], now], phase="preserving")
    proof = row.get("proof") or cloud.preserve(row)
    expected = row.get("terminate", {}).get("evidence")
    require(expected is None or expected == proof.get("received"), "changed-result")
    if not row.get("proof"):
        row = trial.update(row, proof=proof, phase="sealed")
    cloud.empty(row)
    return request_delete(trial, cloud, row)


def reclaim(trial, cloud, row):
    try:
        state, ids = cloud.inventory(row)
    except Exception:
        # A gap in observation cannot count toward two consecutive empty inventories.
        if row.get("firstZero") and not row.get("zeros"):
            trial.update(row, firstZero=0)
        raise
    now = trial.now()
    if state == ("empty" if row.get("sent") else "absent"):
        require(not row.get("sent") or row.get("ids") == ids and ids, "missing-identity")
        return drained(trial, cloud, row, now)
    if row.get("firstZero"):
        row = trial.update(row, firstZero=0, zeros=[])
    require(row.get("sent"), "unexpected-resource")
    if state == "live" and not row.get("ids"):
        row = trial.update(row, ids=ids, bound=now)
    if state == "live" and not row.get("verified") and not row.get("halt"):
        try:
            cloud.check_reclaim(row, "terminate")
            row = trial.update(row, verified=trial.now())
        except Contended:
            raise
        except Exception:  # noqa: BLE001 - Failure of any recovery dependency must stop the trial.
            trial.update(row, halt="reclaim-check")
            return "wait"
    if state in ("live", "orphan"):
        require(ids and row.get("ids") == ids, "identity")
        orphan = state == "orphan"
        action = "removeDisk" if orphan else "terminate"
        if not row.get(action):
            evidence = None
            if orphan:
                reason = "orphan"
            elif trial.now() >= row["deadline"] - STOP_EARLY:
                reason = "deadline"
            elif not allowed(trial, row):
                reason = "stopped"
            elif row.get("halt"):
                reason = "safety"
            else:
                # Presence in the guest bucket does not prove a durable, readable copy exists.
                evidence = cloud.protect_result(row)
                if evidence is None:
                    return "wait"
                require(isinstance(evidence, str) and re.fullmatch(SHA, evidence), "invalid-evidence")
                reason = "result"
            execute = cloud.check_reclaim(row, action)
            at = trial.now()
            require(at - now < 25, "stale-inventory")
            if reason == "result" and at >= row["deadline"] - STOP_EARLY:
                reason = "deadline"
            intent = {"reason": reason, "at": at}
            if reason == "result":
                intent["evidence"] = evidence
            trial.update(row, protect=reason == "result", **{action: intent})
            execute()
            return "wait"
    # An empty lookup after RunInstances is not proof that the VM never existed.
    if now >= row["deadline"]:
        return hold(trial, row, "resources-" + state)
    return "wait"


def inspect(trial, cloud):
    row = trial.read()
    stage = row["phase"]
    if stage == "closed":
        return "done"
    if stage == "deleting":
        return audit_delete(trial, cloud, row)
    if stage == "verified":
        return close(trial, row)
    elapsed = trial.now() - row["start"]
    if stage in ("booked", "planning", "creating"):
        return preparing(trial, cloud, row, elapsed, allowed(trial, row))
    if stage in ("armed", "preflight"):
        # Wait for any in-flight kit write before cleaning the staging bucket.
        if trial.now() - row["armed"] < 100 and not row.get("fault"):
            return "wait"
        row = trial.update(row, phase="draining")
    return reclaim(trial, cloud, row)


def tick(trial, cloud):
    try:
        return inspect(trial, cloud)
    except Contended:
        return "wait"
    except Exception as exc:  # noqa: BLE001 - An unexpected response must not kill the independent guard.
        row = trial.read()
        if row["phase"] == "closed":
            return "done"
        reason = str(exc) if isinstance(exc, Refused) else "observation"
        if row["phase"] == "deleting" and trial.now() < max(row["deadline"], row["deleting"] + 180):
            # DeleteStack can succeed without an acknowledgement. Continue observing its immutable ID.
            return "wait"
        if trial.now() >= row["deadline"] or (row.get("zeros") and isinstance(exc, Refused)):
            return hold(trial, row, reason)
        # A lost control signal must not keep a live VM running until the end of the window.
        if row.get("sent") and not row.get("halt") and trial.now() - row["sent"] >= 60:
            trial.update(row, halt=reason)
        return "wait"


def work(trial, cloud, step):
    require(step in ("setup", "launch"), "step")
    try:
        (setup if step == "setup" else launch_once)(trial, cloud)
    except Contended:
        return
    except Exception as exc:  # noqa: BLE001 - Do not send SDK details to workflow history.
        row = trial.read()
        # After a send intent, only the observer can resolve the outcome.
        if row["phase"] in ("planning", "preflight", "armed"):
            reason = str(exc) if isinstance(exc, Refused) else "preflight-error"
            if step == "launch" and isinstance(exc, sdk.ClientError) and exc.operation_name == "AssumeRole":
                reason, _ = check_failure("launch-assume", exc)
            trial.update(row, fault=reason)
