"""A single response-loss and controller-restart exercise. Only begin can request a trial."""

import argparse
import os
import re
import secrets
import sys
import time
from pathlib import Path

import machine
from authority import SHA, WINDOW, Refused, canonical, digest, fields, identifier, number, require

RESTART = 71


def save_once(path, data):
    with path.open("x", encoding="ascii") as stream:
        stream.write(canonical(data))
        stream.flush()
        os.fsync(stream.fileno())


def snapshot(request, row):
    report = machine.validate_drill(row)
    require(all(row[k] == value for k, value in request.items()), "different-job")
    number(row["estimate"], 1, number(row["charge"], 1, 500))
    number(row["monthTotal"], row["charge"], 3000)
    require(row["deadline"] == row["start"] + WINDOW, "deadline")
    return {
        "request": digest(request),
        "start": row["start"],
        "sent": row.get("sent"),
        "charge": row["charge"],
        "monthTotal": row["monthTotal"],
        **{k: report.get(k) for k in ("discarded", "bound", "verified", "binding")},
    }


def ready(request, row):
    mark = snapshot(request, row)
    require(
        row["phase"] == "watching" and not row["drill"]["abnormal"] and not row["drill"].get("at")
        and not any(row.get(k) for k in ("cancelled", "fault", "hold", "finished", "dry"))
        and all(mark.values()) and row["start"] <= row["sent"] < row["start"] + 600
        and row["sent"] <= mark["discarded"] and row["sent"] <= mark["bound"] <= mark["verified"],
        "not-ready",
    )
    return dict(process=os.getpid(), nonce=secrets.token_hex(16), at=int(time.time()), snapshot=mark)


def compare(before, after):
    require(
        before["snapshot"] == after["snapshot"] and before["process"] != after["process"]
        and before["nonce"] != after["nonce"] and before["at"] <= after["at"],
        "restart-mismatch",
    )


def verify(request, row, before, after):
    compare(before, after)
    mark = snapshot(request, row)
    report = row["drill"]
    require(all(mark.values()) and after["snapshot"] == mark, "binding-changed")
    # An interrupted WPF run cannot establish that the application's save action succeeded.
    require(
        row["phase"] == "closed" and row["operation"] == row["verdict"] == "unconfirmed"
        and not any(row.get(k) for k in ("hold", "fault", "dry", "stage", "diagnostic"))
        and not report["abnormal"] and report.get("reason") == "stopped" and row.get("cancelled")
        and re.fullmatch(SHA, row.get("receipt") or ""),
        "interruption",
    )
    a, b = row["zeros"]
    require(
        row["start"] <= row["sent"] < row["start"] + 600
        and row["sent"] <= mark["discarded"] <= row["cancelled"]
        and row["sent"] <= mark["bound"] <= mark["verified"] <= row["cancelled"] <= report["at"]
        and report["at"] <= a <= b - 30 and b <= row["deleted"] <= row["finished"] < row["deadline"],
        "cleanup",
    )


def run(agent, folder, request, action, wait=time.sleep):
    fields(request, "job", "grant", "release")
    job = identifier(request["job"])
    identifier(request["grant"])
    require(re.fullmatch(SHA, request["release"]), "release")
    require(action in ("check", "begin", "resume", "observe", "verify"), "action")
    if action != "verify":
        require(request["release"] == agent.info["Release"], "different-release")
    submit = folder / (job + ".submit-once")
    journal = folder / (job + ".json")
    first = folder / (job + ".restart-at")
    second = folder / (job + ".stop-once")
    outcome = folder / (job + ".outcome.json")
    if action in ("check", "begin"):
        require(not any(folder.glob(job + "*")), "already-started")
        window = agent.invoke({"action": "window", "release": request["release"]})
        require(window == dict(grant=request["grant"], release=request["release"], mode="wpf", drillJob=job),
                "drill-scope")
        if action == "check":
            print("Recovery window matched. No trial submitted.")
            return
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        save_once(submit, request)
        machine.journal(folder, job, request["grant"], request["release"])
    require(machine.load(submit) == machine.load(journal) == request, "different-job")
    if action == "resume":
        require(first.exists() and not second.exists() and not outcome.exists(), "restart-journal")

    def stop_when(row):
        if second.exists() or row.get("cancelled"):
            return False
        if action == "resume":
            current = ready(request, row)
            compare(machine.load(first), current)
            save_once(second, current)
            print("Restart verified. Requesting cancellation once.", flush=True)
            return True
        if action == "begin" and row["phase"] == "watching" and row.get("sent"):
            evidence = machine.validate_drill(row)
            if not evidence["abnormal"] and all(evidence.get(k) for k in ("discarded", "verified", "binding", "bound")):
                save_once(first, ready(request, row))
                print("Response discarded and resources verified. Resume with the same job and grant.", flush=True)
                os._exit(RESTART)
            if time.time() - row["sent"] >= 120:
                save_once(second, {"incomplete": True})
                print("Incomplete evidence. Requesting protective stop only.", flush=True)
                return True
        return False

    if action != "verify":
        row = machine.follow(
            agent, request, "submit-drill" if action == "begin" else "sync",
            report=lambda text: machine.deliver(folder, job, text), wait=wait, stop_when=stop_when,
        )
        require(row["phase"] == "closed", "check-closure")
        if not outcome.exists():
            save_once(outcome, row)
        require(machine.load(outcome) == row, "outcome-changed")
    require(first.exists() and second.exists() and "snapshot" in machine.load(second), "restart-incomplete")
    row = machine.load(outcome)
    verify(request, row, machine.load(first), machine.load(second))
    print("PASS recovery drill. WPF operation unconfirmed.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "begin", "resume", "observe", "verify"])
    parser.add_argument("job")
    parser.add_argument("--grant", required=True)
    parser.add_argument("--folder", type=Path, default=machine.ROOT)
    args = parser.parse_args()
    folder = args.folder / "jobs"
    job = identifier(args.job)
    if args.action == "verify":
        # Certificate rotation or a later deployment must not invalidate an archived exercise.
        agent = None
        release = machine.load(folder / (job + ".json"))["release"]
    else:
        info = machine.load(args.folder / "machine.json")
        agent = machine.Agent(info, machine.load(args.folder / "identity.json"))
        release = info["Release"]
    run(agent, folder, dict(job=job, grant=args.grant, release=release), args.action)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("HOLD", str(exc) if isinstance(exc, Refused) else type(exc).__name__, file=sys.stderr)
        sys.exit(2)
