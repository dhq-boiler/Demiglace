"""Synthetic Azure Windows startup and a create-only local recording channel. No OS configuration."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from time import monotonic
from uuid import UUID

import azure_blob_fixture as blob
from azure_isolation_policy import IMAGE, REGION, SIZE, valid_receipt_digest
import azure_wpf as wpf
from azure_wpf import encode, require

RIGHTS = ("Microsoft.Compute/virtualMachines/extensions/read",
          "Microsoft.Compute/virtualMachines/extensions/write")
LIMIT = 8192
NOTICE_TIMEOUT = 55
ACKNOWLEDGMENTS = {None: ["created", "created"], "movie": ["unknown", "created"],
                   "receipt": ["created", "unknown"]}


def now():
    return datetime.now(timezone.utc).isoformat()


def identity(binding):
    return sha256(encode(binding)).hexdigest()


def startup(binding, session=1):
    """Ordered expectations for a fictional VM. No subscription IDs, principal names or secrets."""
    scope = "dg-" + UUID(binding["attempt"]).hex + "/vm"
    return [
        dict(stage="target", trial=identity(binding), region=REGION, size=SIZE, image=IMAGE,
             publicIp=False, defaultOutbound=False, privateKitOnly=True, agent="ready", handler="available"),
        dict(stage="grant", actor="preparer", scope=scope, actions=list(RIGHTS),
             launcherCanWriteExtensions=False, otherGrants=[]),
        dict(stage="extension", actor="preparer", scope=scope, publisher="Microsoft.Compute",
             handler="CustomScriptExtension", state="Succeeded", calls=1, rebootInside=False,
             automaticUpgrade=False, package=identity(binding["kit"]), task="user-logon", armed=True),
        dict(stage="revoked", actor="preparer", scope=scope, effectiveActions=[], verified=True),
        dict(stage="restart", cause="post-extension", count=1),
        dict(stage="sign-in", user="disposable", token="standard", interactive=True, session=session),
        dict(stage="cleared", repeatLogon=False, credentialPresent=False, taskArmed=False),
        dict(stage="desktop", session=session, user="disposable", locked=False, profile="ready",
             shell="ready", token="standard", interactiveLogons=1),
    ]


def check_start(binding, events):
    require(type(events) is list and len(events) == 8 and type(events[5]) is dict, "Incomplete startup")
    session = events[5].get("session")
    require(type(session) is int and 0 < session < 2**32 - 1, "Invalid interactive session")
    for seen, expected in zip(events, startup(binding, session)):
        # Numeric truth values or an additional field are not evidence of an exact observation.
        require(encode(seen) == encode(expected), "Unverified startup stage " + expected["stage"])


def reserve(vm, binding, prefix):
    # A missing result after reservation is not permission to apply the extension again.
    wpf.write_once(vm / "extension.once", encode(dict(trial=identity(binding))))
    require(encode(prefix) == encode(startup(binding)[:4]), "Extension not released")
    wpf.write_once(vm / "revoked.json", encode(prefix))


def prepare(vm, binding, events):
    wpf.write_once(vm / "boot.once", encode(dict(trial=identity(binding))))
    check_start(binding, events)
    require(wpf.read_file(vm / "revoked.json", LIMIT) == encode(events[:4]),
            "Different extension release")
    require((vm / "out/Guest.exe").is_file(), "Expected self-contained guest")
    return wpf.protect(vm / "out", vm / "work", vm / "staged", binding)


def receive_json(channel, seconds, limit=LIMIT):
    require(channel.poll(seconds), "Local evidence missing")
    raw = channel.recv_bytes(limit)
    value = json.loads(raw, object_pairs_hook=wpf.unique)
    require(raw == encode(value), "Noncanonical local evidence")
    return value


def preparer(committed, vm, binding, abort, release):
    with release:
        deadline = monotonic() + 75
        while not committed.wait(.1):
            if abort.is_set() or monotonic() >= deadline:
                return
        if abort.is_set():
            return
        start = now()
        prefix = startup(binding)[:4]
        reserve(vm, binding, prefix)
        release.send_bytes(encode(dict(events=prefix, startAt=start, revokedAt=now())))


def guest(release, vm, binding, withhold, abort, channel, *, gate=None):
    with channel, release:
        if abort.is_set():
            return
        notice = receive_json(release, 85)
        require(type(notice) is dict and set(notice) == {"events", "startAt", "revokedAt"} and
                type(notice["events"]) is list and len(notice["events"]) == 4, "Missing preparation")
        if abort.is_set():
            return
        events = notice["events"] + startup(binding)[4:]
        capture = dict(notice, events=events, desktopAt=now())
        check_desktop(binding, capture)
        pin = prepare(vm, binding, events)
        capture["capturedAt"] = now()
        if gate is not None:
            staged, resume = gate
            staged.set()
            require(resume.wait(35) and not abort.is_set(), "Standby did not release transfer")
            capture["transferAt"] = now()
        channel.send_bytes(encode(capture))
        if not withhold:
            statuses = blob.upload(channel, vm / "staged", binding, pin)
            channel.send_bytes(encode(statuses))


def check_desktop(binding, capture):
    from azure_standby import ticks
    check_start(binding, capture["events"])
    require(ticks(capture["startAt"]) <= ticks(capture["revokedAt"]) <= ticks(capture["desktopAt"]),
            "Unexpected release clock")


def check_capture(binding, capture, *, before_delivery=False):
    from azure_standby import ticks
    fields = {"events", "startAt", "revokedAt", "desktopAt", "capturedAt"}
    if before_delivery:
        fields.add("transferAt")
    require(type(capture) is dict and set(capture) == fields, "Invalid capture")
    check_desktop(binding, capture)
    require(ticks(capture["desktopAt"]) < ticks(capture["capturedAt"]), "Invalid startup clock")
    if before_delivery:
        require(ticks(capture["capturedAt"]) <= ticks(capture["transferAt"]), "Unexpected transfer clock")


def check_duration(capture, duration_ms):
    from azure_standby import ticks, TICKS
    interval = ticks(capture["capturedAt"]) - ticks(capture["desktopAt"])
    require(type(duration_ms) is int and 0 < duration_ms * (TICKS // 1000) <= interval,
            "Recording extends beyond the guest lifetime")


def check_transfer(pin, statuses):
    require((pin is None and statuses == []) or
            (valid_receipt_digest(pin) and statuses in ACKNOWLEDGMENTS.values()),
            "Inconsistent create-only transfer")


def collector(channel, archive, binding, withhold, lose_ack, delivery, *, before_delivery=False):
    """The recorder has no archive path. Only a complete pair verified on this side can be reported."""
    with delivery, channel:
        capture = receive_json(channel, 130)
        check_capture(binding, capture, before_delivery=before_delivery)
        if withhold:
            require(lose_ack is None and not archive.exists(), "Unexpected archive")
            digest, statuses = None, []
        else:
            digest, statuses = blob.receive(channel, archive, binding, lose_ack=lose_ack)
            require(receive_json(channel, blob.TIMEOUT, 64) == statuses, "Unexpected create outcome")
        check_transfer(digest, statuses)
        proof = encode(dict(simulationOnly=True, liveAcceptance="unverified", capture=capture,
                            evidenceSha256=digest, responses=statuses, checkedAt=now()))
        require(len(proof) <= LIMIT, "Oversized startup record")
        wpf.write_once(archive.parent / "windows.json", proof)
        delivery.send_bytes(encode(dict(trial=identity(binding), recording=digest,
                                        windowsSha256=sha256(proof).hexdigest())))


def notice(delivery, binding):
    try:
        message = receive_json(delivery, NOTICE_TIMEOUT, 384)
        require(type(message) is dict and set(message) == {"trial", "recording", "windowsSha256"} and
                message["trial"] == identity(binding) and valid_receipt_digest(message["windowsSha256"]),
                "Unexpected collector notice")
        pin = message["recording"]
        require(pin is None or valid_receipt_digest(pin), "Invalid receipt pin")
        return pin, now() if pin else None, "stored" if pin else "withheld", message["windowsSha256"]
    except (EOFError, OSError, RecursionError, TypeError, ValueError):
        return None, None, "failed", None


def verify(output, summary):
    from azure_standby import ticks, BEFORE_DELIVERY
    raw = wpf.read_file(output / "windows.json", LIMIT)
    require(sha256(raw).hexdigest() == summary.get("windowsSha256"), "Missing or changed startup proof")
    proof = json.loads(raw, object_pairs_hook=wpf.unique)
    require(type(proof) is dict and set(proof) == {"simulationOnly", "liveAcceptance", "capture",
                                                   "evidenceSha256", "responses", "checkedAt"} and
            raw == encode(proof) and proof["simulationOnly"] is True and proof["liveAcceptance"] == "unverified"
            and proof["evidenceSha256"] == summary["evidenceSha256"], "Unbound startup proof")
    capture = proof["capture"]
    takeover = summary["supervision"].get("takeover", {})
    staged = takeover.get("method") == BEFORE_DELIVERY
    check_capture(summary["binding"], capture, before_delivery=staged)
    if staged:
        require(ticks(capture["capturedAt"]) <= ticks(takeover["blockedAt"]) and
                ticks(takeover["claimedAt"]) <= ticks(capture["transferAt"]) <= ticks(proof["checkedAt"]),
                "Transfer outside standby control")
    check_transfer(proof["evidenceSha256"], proof["responses"])
    if proof["evidenceSha256"]:
        blob.check_pair(output / "recording")
    latest = summary["protectedAt"] if proof["evidenceSha256"] else summary["removedAt"]
    require(ticks(summary["supervision"]["lookupAt"]) <= ticks(capture["startAt"]) and
            ticks(capture["capturedAt"]) <= ticks(proof["checkedAt"]) <= ticks(latest),
            "Unexpected transfer timeline")
    return proof
