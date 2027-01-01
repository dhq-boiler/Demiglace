"""Read-only checks for completed AWS trials. Never authenticate or query AWS."""

import base64
import json
import re
from datetime import datetime
from hashlib import sha256
from typing import NamedTuple

import machine
import recovery_drill
from authority import ID, JST, SHA, WINDOW, Refused, digest, fields, identifier, number, require
from automation import LAUNCH_UNTIL, QUIET
from guest_stages import valid_projection
from operator_trial import Halt, check_frames

RESULT_KEYS = {
    "job", "grant", "release", "mode", "phase", "charge", "number", "monthTotal", "start",
    "deadline", "finished", "verdict", "deleted", "zeros", "hold", "cancelled", "fault",
    "lastCheck", "sent", "dry", "estimate", "operation", "stage", "receipt", "diagnostic",
    "drill", "sendIntent", "issue", "movie", "protectedAt",
}


def read(path, limit=16384):
    require(path.is_file() and path.resolve() == path.absolute(), "file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(0 < len(data) <= limit, "file-size")
    return data


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate-field")
    return result


def record(path):
    result = json.loads(read(path).decode("utf-8-sig"), object_pairs_hook=unique)
    require(type(result) is dict, "record")
    return result


def hashes(path):
    values = read(path, 250000).decode("utf-8-sig").splitlines()
    values = [line for line in values if line]
    require(values and all(re.fullmatch(SHA, v) for v in values) and len(set(values)) == len(values), "reports")
    return set(values)


def check_images(folder, row):
    path = folder / row["job"]
    proof = record(path / "proof.json")
    expected = {k: row[k] for k in ("job", "receipt", "diagnostic") if k in row}
    filmed = machine.trial_issue(row) == 54
    if filmed:
        expected.update({k: row[k] for k in ("issue", "movie", "protectedAt")})
    steps = proof.get("steps")
    expected["steps"] = steps
    images = [read(path / f"{n}.png", 65536) for n in range(1, 5)]
    frame_hashes = [sha256(data).hexdigest() for data in images]
    if filmed:
        expected["frameSha256"] = frame_hashes
    require(digest(proof) == digest(expected), "image-proof")
    try:
        check_frames(steps, [base64.b64encode(data).decode("ascii") for data in images])
    except Halt:
        raise Refused("image-content") from None
    clip_path = path / "capture.mp4"
    if filmed:
        machine.verify_playback(read(clip_path, 128 * 1024**2), steps, row["movie"])
    else:
        require(not clip_path.exists() and not clip_path.is_symlink(), "unexpected-images")
    inventory = folder / (row["job"] + ".frames.json")
    if "sendIntent" in row or inventory.exists():
        expected = dict(frames=frame_hashes, steps=proof["steps"], receipt=row["receipt"])
        require(digest(record(inventory)) == digest(expected), "image-inventory")
    return digest([proof, frame_hashes]), (steps, len(frame_hashes))


def check_restart(folder, request, row):
    marks = [record(folder / (row["job"] + ext)) for ext in (".restart-at", ".stop-once")]
    for mark in marks:
        # The pilot recorded the same binding under older names, without the two budget fields.
        if "sendIntent" in row:
            fields(mark, "process", "at", "run", "snap")
            snap = mark.pop("snap")
            fields(snap, "jobHash", "start", "sent", "discarded", "bound", "verified", "binding")
            mark["nonce"] = mark.pop("run")
            mark["snapshot"] = dict(snap, charge=row["charge"], monthTotal=row["monthTotal"])
            mark["snapshot"]["request"] = mark["snapshot"].pop("jobHash")
        fields(mark, "process", "at", "nonce", "snapshot")
        identifier(mark["nonce"])
        number(mark["process"], 1, 2**32 - 1)
        number(mark["at"], row["start"], row["deadline"])
    recovery_drill.verify(request, row, *marks)
    require(max(row["drill"]["verified"], row["drill"]["discarded"]) <= marks[0]["at"]
            and marks[1]["at"] <= row["cancelled"], "restart-time")
    return digest(marks), [m["at"] - row["start"] for m in marks]


def check_post(folder, row, posted):
    local = hashes(folder / (row["job"] + ".reported"))
    version = row.copy()
    if "sendIntent" in row:
        # The two pilot variants predate the empty-inventory line and the recovery annotations.
        if row["verdict"] == "not-started" and row["mode"] == "rehearsal" and not row.get("sent"):
            version.pop("zeros")
        version.pop("drill", None)
    expected = sha256(machine.note(version).encode("utf-8")).hexdigest()
    require(expected in local and expected in posted, "ticket-report")
    return expected


def pending_movie(row):
    return row.get("issue") == 54 and row["mode"] == "wpf" and row["verdict"] == "unconfirmed"


def closed(row):
    require(row.keys() <= RESULT_KEYS and "stage" in row, "result-fields")
    start = number(row["start"], 1, 2**34)
    require(row["phase"] == "closed" and "hold" not in row, "phase")
    number(row["deadline"], start + WINDOW, start + WINDOW)
    finished = number(row["finished"], start, start + WINDOW - 1)
    deleted = number(row["deleted"], start, finished)
    require(type(row["zeros"]) is list and len(row["zeros"]) == 2, "observations")
    a, b = row["zeros"]
    number(a, start, deleted - QUIET)
    number(b, a + QUIET, deleted)
    number(row["estimate"], 1, number(row["charge"], 1, 500))
    number(row["monthTotal"], row["charge"], 3000)
    number(row["number"], 1, 3000)
    require(re.fullmatch(SHA, row["receipt"]) and valid_projection(row), "proof")
    if "sendIntent" in row:
        require(row["sendIntent"] is ("sent" in row), "intent")
    if "lastCheck" in row:
        require(row["lastCheck"] in machine.PREFLIGHT_FAILURES, "preflight")
    machine.validate_movie(row)
    if row["mode"] == "rehearsal":
        require("dry" not in row or row["dry"] is True, "dry")
        result = "dry-run" if row.get("dry") else row.get("fault", "not-started")
        require("fault" not in row or ("dry" not in row and result in machine.PREFLIGHT_FAILURES), "fault")
        require(row["verdict"] == result and row["operation"] == "unconfirmed"
                and not any(k in row for k in ("sent", "drill", "cancelled")), "rehearsal")
    else:
        require(row["mode"] == "wpf" and "dry" not in row and "fault" not in row, "wpf")
        number(row["sent"], start, min(start + LAUNCH_UNTIL - 1, a))
        if "cancelled" in row:
            number(row["cancelled"], row["sent"], a)
        if not pending_movie(row):
            require(row["operation"] == row["verdict"] in ("observed", "guest-failed", "unconfirmed"), "wpf")
            require(row["verdict"] != "unconfirmed" or "cancelled" in row, "interruption")


def automatic(folder, path, row, posted, timings=None):
    job = identifier(path.name.removesuffix(".outcome.json"))
    request = record(folder / (job + ".json"))
    fields(request, "job", "grant", "release")
    identifier(request["grant"])
    require(request["job"] == job and re.fullmatch(SHA, request["release"]), "journal")
    submit = folder / (job + ".submit-once")
    if "sendIntent" in row or "drill" in row or submit.exists():
        require(record(submit) == request, "submit")
    if "sendIntent" in row:
        require(not request.keys() & row.keys(), "pilot-format")
        row.update(request)
    require(all(row[k] == v for k, v in request.items()), "different-job")
    closed(row)
    for suffix in (".restart-at", ".stop-once"):
        require((folder / (job + suffix)).exists() == ("drill" in row), "drill-markers")
    marker = restart = capture = None
    if "drill" in row:
        marker, restart = check_restart(folder, request, row)
    if row["verdict"] == "observed":
        frames, capture = check_images(folder, row)
    else:
        images = folder / job
        require(images.resolve() == images.absolute(), "unexpected-images")
        media_files = [folder / (job + ".frames.json"), images / "proof.json", images / "capture.mp4"]
        media_files.extend(images / f"{i}.png" for i in range(1, 5))
        for media in media_files:
            require(not media.exists() and not media.is_symlink(), "unexpected-images")
        frames = None
    posted_hash = check_post(folder, row, posted)
    if timings is not None:
        # Reopening the files after verifying the basis could mix in a different run.
        timings[job] = (capture, restart)
    return digest([row, marker, frames, posted_hash])


def stamp(epoch):
    return datetime.fromtimestamp(epoch, JST).strftime("%Y-%m-%d %H:%M:%S")


def trials(folder, period, reports, *, timings=None):
    posted = hashes(reports)
    rows = []
    pins = []
    receipts = set()
    slots = set()
    # A pending journal cannot be assigned to any month from the request alone.
    for path in folder.iterdir():
        if re.fullmatch(ID + r"\.(json|submit-once|restart-at|stop-once|reported|frames\.json)", path.name):
            require((folder / (path.name.split(".")[0] + ".outcome.json")).is_file(), "orphan-journal")
    for path in sorted(folder.glob("*.outcome.json")):
        row = record(path)
        if stamp(row["start"])[:7] != period:
            continue
        pins.append(automatic(folder, path, row, posted, timings))
        slot = (row["grant"], row["number"])
        require(slot not in slots and row["receipt"] not in receipts, "duplicate-trial")
        slots.add(slot)
        receipts.add(row["receipt"])
        rows.append(row)
    rows.sort(key=lambda r: r["start"])
    require(rows and len(rows) == len(posted), "coverage")
    for prev, current in zip(rows, rows[1:]):
        require(prev["finished"] <= current["start"], "overlap")
        if "drill" in current:
            require(prev["release"] == current["release"] and prev["verdict"] == "dry-run"
                    and prev["grant"] != current["grant"], "drill-rehearsal")
    require("drill" not in rows[0], "drill-rehearsal")
    return rows, pins


class ManualTrial(NamedTuple):
    submitted: datetime
    end: datetime
    reserve: int
    pin: str
    template: str


def manual_trial(path, period):
    """Check the older one-shot recovery summaries separately from the automation ledger."""
    row = record(path)
    require(row.keys() <= {
        "trial", "stage", "submitted", "started", "ended", "elapsed", "observations", "verified",
        "terminated", "orphanDeleted", "workflowErrors", "sentOnce", "reservedJPY", "actual",
        "guests", "template", "outcome", "failurePhase", "priorPendingJPY", "sumReservedJPY",
        "remainingJPY", "submissionCount", "returnBytes", "resultAt", "ledgerTimes",
    }, "manual-fields")

    def instant(text):
        when = datetime.fromisoformat(text)
        require(when.tzinfo is not None, "timezone")
        return when.astimezone(JST)

    submitted, start, end = (instant(row[k]) for k in ("submitted", "started", "ended"))
    a, b = map(instant, row["observations"])
    require(submitted.strftime("%Y-%m") == period and submitted <= start <= a <= b <= end
            and (b - a).total_seconds() >= QUIET and (end - submitted).total_seconds() < WINDOW
            and (end - start).total_seconds() == row["elapsed"], "manual-time")
    number(row["workflowErrors"], 0, 0)
    number(row.get("submissionCount", 1), 1, 1)
    require(row["stage"] == "recorded" and row["sentOnce"] is True and row["verified"] is True
            and row["terminated"] is True and row["actual"] == "pending"
            and row["outcome"] in ("failed", "no_result") and re.fullmatch(SHA, row["template"]), "manual-proof")
    reserve = number(row["reservedJPY"], 1, 500)
    if "priorPendingJPY" in row or "sumReservedJPY" in row or "remainingJPY" in row:
        total = number(row["priorPendingJPY"], 0, 3000 - reserve) + reserve
        number(row["sumReservedJPY"], total, total)
        number(row["remainingJPY"], 3000 - total, 3000 - total)
    return ManualTrial(submitted, end, reserve, digest(row), row["template"])
