"""Offline receipt for a single split-registrar lab replay. Does not launch the controller."""
from hashlib import file_digest
import json
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile

from aws_session_test import LIMITS, complete, verify_entries


def require_true(record, *fields):
    if any(record.get(field) is not True for field in fields):
        raise ValueError("Unconfirmed replay condition")


def check_controller(report, trial):
    require_true(report, "Pass", "Registered", "Deleted", "Absent", "Idle")
    if (report["Name"] != "Demiglace-Replay-" + trial.hex
            or report["Stage"] != "finished" or report["Error"] != "none"
            or report["Stopped"] is not False or report["Result"] != "0x00000000"
            or type(report["Runs"]) is not int or report["Runs"] != 1
            or report["Receipt"]["Trial"] != trial.hex or report["Receipt"]["Valid"] is not True):
        raise ValueError("Invalid controller receipt")

    initial, registered = report["Before"], report["RegisteredRights"]
    manual = initial == registered == "none"
    automatic = (initial, registered) in (("none", "direct"), ("group", "both"))
    at_start = "direct" if manual else registered
    if (initial not in ("none", "group", "direct", "both")
            or (initial != registered and not automatic)
            or report["GrantRequested"] is not manual or report["GrantAdded"] is not manual
            or report["AtStart"] != at_start or report["After"] not in (initial, at_start)
            or report["Restored"] is not (report["After"] != initial) or report["Final"] != initial):
        raise ValueError("Unverified batch logon rights")


def check_records(root: Path, trial: UUID, checksum: str):
    def read(name):
        return json.loads((root / name).read_bytes())

    scope, cleanup, postflight = (read(n) for n in ("scope.json", "cleanup.json", "postflight.json"))
    if not trial.int or any(row["trial"] != trial.hex for row in (scope, cleanup, postflight)):
        raise ValueError("Evidence belongs to a different trial")
    check_controller(read("controller.json"), trial)
    require_true(cleanup, "kitAbsent", "stageAbsent", "taskAbsent", "rightsMatch")
    require_true(postflight, "verifiedAbsent")
    require_true(scope["host"], "DesktopOwner", "StandardUser")
    if cleanup["archiveSha256"] != checksum:
        raise ValueError("Unexpected archive receipt")
    return scope["host"]["Session"]


def collect(root: Path, trial: UUID, checksum: str):
    desktop = check_records(root, trial, checksum)
    archive = root / (trial.hex + ".zip")
    with archive.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != checksum:
            raise ValueError("Evidence archive mismatch")
        stream.seek(0)
        info = verify_entries(stream, trial)
        if type(desktop) is not int or desktop != info["sessions"]["desktop"]:
            raise ValueError("Desktop changed during replay")
        # A retry of local verification cannot be allowed to overwrite a different recording.
        with ZipFile(stream) as bundle:
            for name in LIMITS:
                path = root / name
                data = bundle.read(name)
                if not path.exists():
                    with path.open("xb") as target:
                        target.write(data)
                if path.read_bytes() != data:
                    raise ValueError("Conflicting local replay file")
    complete(archive, trial, checksum)
    return info
