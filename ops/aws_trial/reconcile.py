"""Reconcile local AWS trial evidence and separately attributed JPY totals. No network or writes."""

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

from authority import SHA, Refused, digest, require
from trial_evidence import manual_trial, pending_movie, read, stamp, trials

LEDGER = (
    "区分", "受付（日本時間）", "完了（日本時間）", "実機起動要求", "台帳の結果",
    "残存ゼロ確認の間隔（秒）", "試算（円）", "引当（円）", "引当累計（円）",
    "実請求（円・未確認は空欄）", "照合メモ",
)
BILLS = ("対象月", "区分", "帰属", "明細参照", "確定額（円）")
CASES = ("対象月", "区分", "原因グループ", "観測結果")


def table(path, header):
    if path is None:
        return []
    data = read(path, 4_000_000).decode("utf-8-sig")
    reader = csv.reader(io.StringIO(data, newline=""), strict=True)
    require(tuple(next(reader, [])) == header, "header")
    rows = list(reader)
    require(len(rows) <= 10000 and all(len(r) == len(header) for r in rows), "columns")
    return rows


def yen(text):
    require(re.fullmatch(r"(0|[1-9][0-9]{0,9})(\.[0-9]{1,8})?", text), "yen")
    value = Decimal(text)
    require(value <= 1_000_000_000, "yen")
    return value


def plan(sheet, jobs, previous):
    require(len({p.template for p in previous}) == len(previous), "duplicate-manual")
    require(all(a.end <= b.submitted for a, b in zip(previous, previous[1:])), "manual-overlap")
    if previous:
        require(previous[-1].end.timestamp() <= jobs[0]["start"], "manual-overlap")
    costs, runs = {}, {}
    total = 0
    prior = False
    for name, start, end, sent, status, gap, estimate, reserve, cumulative, billed, _ in sheet:
        require(name and name == name.strip() and name not in costs and not billed
                and name[0] not in "=+-@" and name.isprintable(), "reservation")
        require(re.fullmatch(r"[1-9][0-9]{0,3}", reserve), "reserve")
        total += int(reserve)
        require(total <= 3000 and str(total) == cumulative, "cumulative")
        if start:
            require(len(runs) < len(jobs), "extra-trial")
            r = jobs[len(runs)]
            require((start, end, sent, status, gap, estimate, reserve, cumulative) == (
                stamp(r["start"]), stamp(r["finished"]), "あり" if "sent" in r else "なし",
                r["verdict"], str(r["zeros"][1] - r["zeros"][0]), str(r["estimate"]),
                str(r["charge"]), str(r["monthTotal"])), "ledger-mismatch")
            runs[name] = r
        else:
            require(not any((end, sent, status, gap)), "partial-trial")
            if name.startswith("個別試行"):
                require(previous and not prior and not runs and name == f"個別試行{len(previous)}回"
                        and reserve == str(sum(p.reserve for p in previous)) == estimate, "manual-reservation")
                prior = True
            else:
                require(not estimate, "overhead")
        costs[name] = (int(reserve), int(estimate) if estimate else None)
    require(prior == bool(previous) and len(runs) == len(jobs) and total == jobs[-1]["monthTotal"], "missing-trial")
    return costs, runs


def settle(period, costs, bills, *, pending_movies=()):
    summary, _ = reconcile_amounts(period, costs, bills, pending_movies=pending_movies)
    return summary


def reconcile_amounts(period, costs, bills, *, pending_movies):
    # Each reference represents one complete allocation. Splitting an aggregate by time is unsafe.
    references, seen = set(), set()
    actual = {}
    outside = unattributed = 0
    for month, name, scope, ref, text in bills:
        require(month == period, "bill-month")
        if ref or text or scope != "試験":
            ref = ref.lower()
            require(re.fullmatch(r"[a-z0-9_-]{1,80}", ref) and ref not in references, "bill-ref")
            references.add(ref)
        if scope == "対象外":
            require(not name, "other-use")
            if text:
                yen(text)
            outside += 1
            continue
        if scope == "帰属未確認":
            require(not name and not text, "unassigned")
            unattributed += 1
            continue
        require(scope == "試験" and name in costs and name not in seen, "allocation")
        seen.add(name)
        if text:
            actual[name] = yen(text)
    matched = [name for name in actual if costs[name][1] is not None]
    missing = [i for i, k in enumerate(costs, 2) if k not in actual]
    estimated = [v[1] for v in costs.values() if v[1] is not None]
    paid = sum(actual.values(), Decimal(0)) if actual else None
    delta = sum(actual[k] - costs[k][1] for k in matched) if matched else None
    excess = [i for i, k in enumerate(costs, 2) if k in actual and actual[k] > costs[k][0]]
    reserved = sum(v[0] for v in costs.values())
    complete = not missing and not unattributed and not pending_movies
    result = dict(
        status="over-reservation" if excess else "matched" if complete else "pending",
        reservedYen=reserved, estimatedRows=len(estimated), estimatedYen=sum(estimated),
        confirmedRows=len(actual), unknownRows=len(missing), unknownLedgerRows=missing, confirmedYen=paid,
        excluded=outside, unattributed=unattributed, overLedgerRows=excess, comparedEstimates=len(matched),
        differenceFromEstimateYen=delta, totalBilledYen=paid if complete else None,
        differenceFromReserveYen=paid - reserved if complete else None,
    )
    if pending_movies:
        result["pendingMovies"] = pending_movies
    return result, actual


def observed(row):
    return row["operation"] == row["verdict"] == "observed" and "cancelled" not in row


def outcome(row):
    if "drill" in row:
        return "drill"
    if "cancelled" in row:
        return "cancelled"
    if pending_movie(row):
        return "unprotected" if "movie" in row else "missing"
    return row["verdict"]


def operations_report(costs, runs, actual):
    trials, versions, groups = [], {}, {}
    for index, name in enumerate(costs, 2):
        if name not in runs:
            continue
        row = runs[name]
        issue = row.get("issue", 50)
        # Use the first ledger line as a local reference. Never print a release hash or a billing label.
        version = versions.setdefault((issue, row["release"]), index)
        sent = row.get("sent")
        a, b = row["zeros"]
        paid = actual.get(name)
        trial = dict(
            ledgerRow=index, issue=issue, releaseRow=version, mode=row["mode"], outcome=outcome(row),
            beforeDispatchSeconds=sent - row["start"] if sent is not None else None,
            dispatchToClearSeconds=b - sent if sent is not None else None, scanGapSeconds=b - a,
            totalSeconds=row["finished"] - row["start"], marginSeconds=row["deadline"] - row["finished"],
            estimatedYen=row["estimate"], reservedYen=row["charge"], confirmedYen=paid,
            differenceFromEstimateYen=paid - row["estimate"] if paid is not None else None,
        )
        trials.append(trial)
        if observed(row):
            groups.setdefault(version, []).append(trial)
    samples = []
    for version, group in groups.items():
        seconds = [t["dispatchToClearSeconds"] for t in group]
        differences = [t["differenceFromEstimateYen"] for t in group if t["confirmedYen"] is not None]
        samples.append(dict(
            issue=group[0]["issue"], releaseRow=version, ledgerRows=[t["ledgerRow"] for t in group],
            minSeconds=min(seconds), maxSeconds=max(seconds), comparedEstimates=len(differences),
            differenceFromEstimateYen=sum(differences) if differences else None,
        ))
    launches = Counter(t["outcome"] for t in trials if t["mode"] == "wpf")
    # Closed receipts have no guest readiness timestamp, Spot population or record of unresolved cleanups.
    return dict(provider="aws", trials=trials, samples=samples, launchOutcomes=dict(launches),
                verifiedRecoveries=sum(launches.values()),
                bootSeconds=None, spotInterruptionRate=None, cleanupFailureRate=None)


def observations(period, runs, cases):
    # A task exit code describes the host. It does not establish a cause in the program.
    samples = {k for k, r in runs.items() if observed(r)}
    seen, groups = set(), {}
    for month, name, cause, outcome in cases:
        require(month == period and name in samples and name not in seen
                and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", cause), "case")
        require(outcome in ("観測で判断", "値が不足", "順序が不足", "記録不足"), "assessment")
        seen.add(name)
        groups.setdefault(cause.lower(), set()).add(outcome)
    judged = gaps = conflicts = missing = 0
    for results in groups.values():
        sufficient = "観測で判断" in results
        gap = bool({"値が不足", "順序が不足"} & results)
        if sufficient and gap:
            conflicts += 1
        elif sufficient:
            judged += 1
        elif gap:
            gaps += 1
        else:
            missing += 1
    return dict(
        observedRuns=len(samples), unclassifiedRuns=len(samples - seen),
        hostOrGuestFailures=sum(row["operation"] == "guest-failed" for row in runs.values()),
        interrupted=sum("cancelled" in row for row in runs.values()),
        distinctAssessedCauses=judged + gaps, determined=judged, needFurtherObservation=gaps,
        conflictingCauses=conflicts, incompleteCauses=missing,
    )


def reconcile(period, folder, reports, ledger, manual, *, expected=None, bills=None, cases=None, operations=False):
    require(re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period), "month")
    jobs, pins = trials(folder, period, reports)
    previous = sorted(manual_trial(f, period) for f in manual)
    sheet = table(ledger, LEDGER)
    costs, runs = plan(sheet, jobs, previous)
    basis = digest([period, sheet, pins, [p.pin for p in previous]])
    if expected is None:
        require(bills is None and cases is None and not operations, "unverified-basis")
    else:
        require(re.fullmatch(SHA, expected) and expected == basis, "basis-changed")
    manual_reserve = sum(p.reserve for p in previous)
    automatic_reserve = sum(r["charge"] for r in jobs)
    pending = [
        dict(ledgerRow=i, reason="unprotected" if "movie" in runs[name] else "missing")
        for i, name in enumerate(costs, 2) if name in runs and pending_movie(runs[name])
    ]
    billing, actual = reconcile_amounts(period, costs, table(bills, BILLS), pending_movies=pending)
    result = dict(
        month=period, basis=basis, pinned=expected is not None,
        manualTrials=len(previous), automatedTrials=len(runs),
        rehearsal=sum(r["mode"] == "rehearsal" for r in jobs),
        launchRequests=sum("sent" in r for r in jobs), verifiedDrills=sum("drill" in r for r in jobs),
        manualReservedYen=manual_reserve, automatedReservedYen=automatic_reserve,
        overheadReservedYen=billing["reservedYen"] - manual_reserve - automatic_reserve,
        outcomes=dict(Counter(r["verdict"] for r in jobs)), billing=billing,
        observations=observations(period, runs, table(cases, CASES)),
    )
    if operations:
        result["operations"] = operations_report(costs, runs, actual)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="YYYY-MM, Japan time")
    parser.add_argument("--jobs", required=True, type=Path)
    parser.add_argument("--reports", required=True, type=Path, help="one SHA-256 per independent issue note")
    parser.add_argument("--ledger", required=True, type=Path, help="original reservation sheet")
    parser.add_argument("--manual", action="append", type=Path, default=[], help="one earlier recovery summary")
    parser.add_argument("--expected", help="previously checked basis SHA-256")
    parser.add_argument("--bills", type=Path, help="separate final amounts per reservation")
    parser.add_argument("--cases", type=Path, help="reviewed cause groups for the synthetic WPF sample")
    parser.add_argument("--operations", action="store_true",
                        help="compare verified time and cost by trial and release (requires --expected)")
    args = parser.parse_args()
    try:
        result = reconcile(args.month, args.jobs, args.reports, args.ledger, args.manual,
                           expected=args.expected, bills=args.bills, cases=args.cases, operations=args.operations)
    except Exception as exc:  # Filenames, billing rows and raw SDK diagnostics stay local.
        print("HOLD", str(exc) if isinstance(exc, Refused) else "invalid-input", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True, indent=2, default=lambda v: format(v, "f")))
    return {"matched": 0, "over-reservation": 1, "pending": 3}[result["billing"]["status"]]


if __name__ == "__main__":
    sys.exit(main())
