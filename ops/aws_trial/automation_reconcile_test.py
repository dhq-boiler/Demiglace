"""Offline reconciliation of trial receipts, charges and diagnostic samples (#50, #51, #54, #55, #65)."""

import base64
import csv
import io
import json
import socket
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import machine
import reconcile as audit
import recovery_drill
from authority import JST, Refused
from automation_test import NOW, PIN
from operator_test import example, observation, runtime
from trial_evidence import closed, stamp

MONTH = "2027-01"
CLIP = b"synthetic MP4 fixture"


def write(path, item):
    path.write_text(json.dumps(item), encoding="utf-8")


def csv_file(path, header, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        csv.writer(stream).writerows([header, *rows])
    return path


def outcome(n=1, verdict="dry-run", *, start=NOW, issue=None):
    row = dict(job=f"{n:032x}", grant=f"{n+100:032x}", release=PIN, receipt=f"{n:064x}",
               start=start, deadline=start+1800, phase="closed", finished=start+160, deleted=start+150,
               zeros=[start+110, start+140], charge=100, monthTotal=n*100, number=1,
               mode="rehearsal", operation="unconfirmed", verdict=verdict, stage=None, estimate=60)
    if issue is not None:
        row["issue"] = issue
    if verdict == "dry-run":
        row["dry"] = True
    elif verdict != "not-started":
        row.update(mode="wpf", sent=start+5, operation=verdict)
        if verdict == "guest-failed":
            row["stage"] = "task-exit"
        if verdict == "unconfirmed" and issue is None:
            row.update(cancelled=start+40, drill=dict(discarded=start+8, bound=start+11, verified=start+13,
                       binding="f"*64, abnormal=False, at=start+51, reason="stopped"))
    return row


class LocalRecords(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.ledger = self.folder / "ledger.csv"
        self.reports = self.folder / "notes.txt"
        self.sheet = []
        self.manual = []
        for target in ((socket.socket, "connect"), (machine, "Agent"), (machine, "record")):
            guard = patch.object(*target, side_effect=AssertionError("offline"))
            guard.start()
            self.addCleanup(guard.stop)

    def artifact(self, n, suffix):
        return self.folder / f"{n:032x}.{suffix}"

    def add(self, kind, pilot=False, **changes):
        n = 1 + sum(bool(item[1]) for item in self.sheet)
        row = outcome(n, kind, start=changes.pop("start", NOW+(n-1)*300), issue=changes.pop("issue", None))
        row.update(changes)
        request = {k: row[k] for k in ("job", "grant", "release")}
        write(self.artifact(n, "json"), request)
        if pilot or "drill" in row:
            write(self.artifact(n, "submit-once"), request)
        if "drill" in row:
            for i, suffix in enumerate(("restart-at", "stop-once"), 1):
                snap = recovery_drill.snapshot(request, row)
                mark = dict(process=i, at=row["start"]+i+20, nonce=f"{i:032x}", snapshot=snap)
                if pilot:
                    mark.update(run=mark.pop("nonce"), snap=mark.pop("snapshot"))
                    snap["jobHash"] = snap.pop("request")
                    del snap["charge"], snap["monthTotal"]
                write(self.artifact(n, suffix), mark)
        if kind == "observed":
            proof = example()
            images = self.folder / row["job"]
            images.mkdir()
            frames = [base64.b64decode(frame) for frame in proof["frames"]]
            frame_hashes = [sha256(frame).hexdigest() for frame in frames]
            local = dict(job=row["job"], receipt=row["receipt"], steps=proof["steps"])
            if "diagnostic" in row:
                local["diagnostic"] = row["diagnostic"]
            if row.get("issue") == 54:
                row.update(protectedAt=row["sent"], movie=dict(
                    sha256=sha256(CLIP).hexdigest(), durationMs=proof["steps"]["end"],
                    frames=8, stepMs=proof["steps"]["invoked"],
                ))
                local.update(issue=54, protectedAt=row["protectedAt"], movie=row["movie"], frameSha256=frame_hashes)
                (images / "capture.mp4").write_bytes(CLIP)
            write(images / "proof.json", local)
            for i, data in enumerate(frames, 1):
                (images / f"{i}.png").write_bytes(data)
            if pilot:
                write(self.artifact(n, "frames.json"), dict(receipt=row["receipt"], steps=proof["steps"],
                      frames=frame_hashes))
        note = row.copy()
        if pilot:
            if kind == "not-started":
                note.pop("zeros")
            note.pop("drill", None)
            row["sendIntent"] = "sent" in row
            for key in request:
                del row[key]
        write(self.artifact(n, "outcome.json"), row)
        token = sha256(machine.note(note).encode("utf-8")).hexdigest()
        self.artifact(n, "reported").write_text("\n"+token+"\n", encoding="ascii")
        with self.reports.open("a", encoding="ascii") as stream:
            print(token, file=stream)
        self.sheet.append([f"run{n}", stamp(row["start"]), stamp(row["finished"]),
                           "あり" if "sent" in row else "なし", row["verdict"], "30", "60", "100",
                           str(row["monthTotal"]), "", ""])
        csv_file(self.ledger, audit.LEDGER, self.sheet)
        return row

    def check(self, **options):
        return audit.reconcile(MONTH, self.folder, self.reports, self.ledger, self.manual, **options)

    @staticmethod
    def diagnostic():
        return dict(taskObserved=True, checkpoint="receipt", exitCode="00000000", runtime=runtime(),
                    observation=observation(process="seen", processExit="00000000", reason="none"))

    def review_samples(self, **changes):
        self.add("dry-run", pilot=True)
        self.add("observed", pilot=True, diagnostic=self.diagnostic(), **changes)
        self.add("dry-run")
        self.add("unconfirmed", pilot=True)

    def debugger_samples(self, release="c"*64, issue=54):
        self.review_samples()
        self.add("guest-failed")
        self.add("observed", issue=issue, release=release, diagnostic=self.diagnostic())
        self.causes = [[MONTH, "run2", "secret", "観測で判断"], [MONTH, "run6", "SECRET", "観測で判断"]]
        return csv_file(self.folder / "cases.csv", audit.CASES, self.causes)

    def test_review_55_g1_g2_two_verified_captures_count_as_one_cause(self):
        cases = self.debugger_samples()
        with patch.object(machine, "playback") as playback:
            baseline = self.check()
            playback.reset_mock()
            data = self.cli(0, "--review-55", "--expected", baseline["basis"], "--cases", cases)
            playback.assert_called_once()
        self.assertEqual([50, 54], [row["issue"] for row in data["captures"]])
        self.assertEqual([0, 8], [row["videoFrames"] for row in data["captures"]])
        self.assertTrue(all(row["frames"] == 4 and row["stepsMs"] == [210, 470, 690, 760, 770]
                            for row in data["captures"]))
        self.assertEqual(dict(observedRuns=2, unclassifiedRuns=0, hostOrGuestFailures=1, interrupted=1,
                              distinctAssessedCauses=1, determined=1, needFurtherObservation=0,
                              conflictingCauses=0, incompleteCauses=0), data["observations"])
        self.assertNotIn("billing", data)
        self.assertNotIn("SECRET", json.dumps(data))
        self.assertEqual("pending", baseline["billing"]["status"])

    def test_review_55_g3_missing_conflicting_multiple_or_invalid_causes_cannot_justify_deferral(self):
        cases = self.debugger_samples()
        a, b = self.causes
        with patch.object(machine, "playback"):
            pin = self.check()["basis"]
            for rows in ([a], [a, a], [a, [*b[:2], "other", b[3]]],
                         [a, [*b[:3], "記録不足"]], [a, [*b[:3], "値が不足"]], [a, [*b[:3], "順序が不足"]],
                         [a, [MONTH, "run4", *b[2:]]], [a, [MONTH, "run5", *b[2:]]]):
                with self.subTest(rows=rows):
                    csv_file(cases, audit.CASES, rows)
                    self.cli(2, "--review-55", "--expected", pin, "--cases", cases)

    def test_review_55_g4_only_checked_inputs_and_the_reviewed_pair_are_accepted(self):
        cases = self.debugger_samples()
        with patch.object(machine, "playback"):
            pin = self.check()["basis"]
            for args in (["--expected", pin], ["--cases", cases], ["--expected", "0"*64, "--cases", cases],
                         ["--expected", pin, "--cases", cases, "--operations"],
                         ["--expected", pin, "--cases", cases, "--review-50"],
                         ["--expected", pin, "--cases", cases, "--bills", self.ledger]):
                self.cli(2, "--review-55", *args)
            (self.folder / f"{6:032x}/capture.mp4").write_bytes(b"changed")
            self.cli(2, "--review-55", "--expected", pin, "--cases", cases)

    def test_review_55_g4_same_release_is_not_the_two_distinct_fixtures(self):
        cases = self.debugger_samples(release=PIN)
        with patch.object(machine, "playback"):
            self.cli(2, "--review-55", "--expected", self.check()["basis"], "--cases", cases)

    def test_review_55_g4_two_still_image_trials_cannot_substitute_for_the_movie(self):
        cases = self.debugger_samples(issue=None)
        self.cli(2, "--review-55", "--expected", self.check()["basis"], "--cases", cases)

    def test_review_50_g1_g2_g5_numeric_projection_is_bound_to_save_and_interruption_only(self):
        self.review_samples()
        self.add("dry-run", issue=54)
        self.add("guest-failed", issue=54)
        baseline = self.cli(3)
        receipt = self.cli(0, "--expected", baseline["basis"], "--review-50")
        self.assertEqual(receipt, {
            "schema": 1, "issue": 50, "reports": 4, "rehearsals": 2, "failures": 0, "saves": 1, "drills": 1,
            "save": dict(sent=5, empty=[110, 140], deleted=150, closed=160, frames=4,
                         stepsMs=[210, 470, 690, 760, 770], taskExit=0, processExit=0, restored=1),
            "recovery": dict(sent=5, discarded=8, bound=11, verified=13, restart=[21, 22], stopped=40,
                             cleanupIntent=51, empty=[110, 140], deleted=150, closed=160, observedSaves=0),
        })
        self.assertEqual(baseline["billing"]["status"], "pending")
        self.assertEqual(self.cli(3), baseline)

    def test_review_50_g4_no_receipt_on_missing_pin_different_release_or_changed_restart(self):
        self.review_samples()
        pin = self.check()["basis"]
        self.cli(2, "--review-50")
        self.cli(2, "--review-50", "--expected", "f"*64)
        self.cli(2, "--review-50", "--expected", pin, "--operations")
        self.cli(2, "--review-50", "--expected", pin, "--bills", self.ledger)
        path = self.artifact(4, "stop-once")
        mark = json.loads(path.read_bytes())
        mark["snap"]["binding"] = "b"*64
        write(path, mark)
        self.cli(2, "--review-50", "--expected", pin)

    def test_review_50_g4_even_valid_legacy_images_without_runtime_are_insufficient(self):
        self.add("dry-run")
        self.add("observed")
        self.add("dry-run")
        self.add("unconfirmed")
        with self.assertRaisesRegex(Refused, "review-diagnostic"):
            self.check(expected=self.check()["basis"], review_50=True)

    def test_review_50_g3_g4_rehearsal_for_another_release_cannot_substitute(self):
        self.review_samples(release="7"*64)
        with self.assertRaisesRegex(Refused, "review-rehearsal"):
            self.check(expected=self.check()["basis"], review_50=True)

    def test_review_50_g4_no_selection_between_competing_observations(self):
        self.review_samples()
        self.add("dry-run")
        self.add("observed")
        with self.assertRaisesRegex(Refused, "review-coverage"):
            self.check(expected=self.check()["basis"], review_50=True)

    def late_movie(self, **changes):
        steps = example()["steps"]
        movie = dict(sha256=sha256(CLIP).hexdigest(), durationMs=steps["end"], frames=8, stepMs=steps["invoked"])
        return self.add("unconfirmed", issue=54, operation="observed", movie=movie, **changes)

    def test_g1_operations_separate_success_failure_drill_and_no_dispatch(self):
        self.sheet.append(["setup", "", "", "", "", "", "", "10", "10", "", ""])
        for i, kind in enumerate(("not-started", "dry-run", "unconfirmed", "guest-failed", "observed"), 1):
            self.add(kind, pilot=True, monthTotal=10+i*100)
        self.add("observed", cancelled=NOW+1509, monthTotal=610)
        base = self.cli(3)
        report = self.cli(3, "--expected", base["basis"], "--operations")
        rows = report["operations"]["trials"]
        self.assertEqual([3, 4, 5, 6, 7, 8], [r["ledgerRow"] for r in rows])
        self.assertEqual(["not-started", "dry-run", "drill", "guest-failed", "observed", "cancelled"],
                         [r["outcome"] for r in rows])
        self.assertEqual([None, None, 135, 135, 135, 135], [r["dispatchToClearSeconds"] for r in rows])
        self.assertEqual([7], report["operations"]["samples"][0]["ledgerRows"])
        self.assertEqual(4, report["operations"]["verifiedRecoveries"])
        self.assertEqual({"drill": 1, "guest-failed": 1, "observed": 1, "cancelled": 1},
                         report["operations"]["launchOutcomes"])
        self.assertEqual(1, report["observations"]["observedRuns"])
        self.assertNotIn("operations", base)
        self.assertEqual(dict(base, pinned=True), {k: v for k, v in report.items() if k != "operations"})

    def test_g2_operations_measure_to_second_scan_and_keep_window_margin_separate(self):
        self.add("observed", sent=NOW+599, zeros=[NOW+1006, NOW+1036], deleted=NOW+1060, finished=NOW+1799)
        row = self.cli(3, "--operations", "--expected", self.check()["basis"])["operations"]["trials"][0]
        self.assertEqual((599, 437, 30, 1799, 1), (row["beforeDispatchSeconds"], row["dispatchToClearSeconds"],
                                                row["scanGapSeconds"], row["totalSeconds"], row["marginSeconds"]))
        self.assertEqual((60, 100), (row["estimatedYen"], row["reservedYen"]))
        self.assertIsNone(row["confirmedYen"])
        self.assertIsNone(row["differenceFromEstimateYen"])

    def test_g1_operations_rehearsals_alone_supply_no_launch_or_duration_sample(self):
        self.add("not-started", pilot=True)
        self.add("dry-run")
        ops = self.cli(3, "--operations", "--expected", self.check()["basis"])["operations"]
        self.assertEqual({}, ops["launchOutcomes"])
        self.assertEqual(0, ops["verifiedRecoveries"])
        self.assertEqual([], ops["samples"])
        for trial in ops["trials"]:
            self.assertIsNone(trial["beforeDispatchSeconds"])
            self.assertIsNone(trial["dispatchToClearSeconds"])
            self.assertEqual(160, trial["totalSeconds"])
        self.assertIsNone(ops["cleanupFailureRate"])

    def test_g1_operations_cancelled_capture_stays_pending_even_with_complete_billing(self):
        self.add("unconfirmed", issue=54, cancelled=NOW + 40)
        bills = csv_file(self.folder / "bills.csv", audit.BILLS, [[MONTH, "run1", "試験", "secret", "0"]])
        report = self.cli(3, "--operations", "--expected", self.check()["basis"], "--bills", bills)
        self.assertEqual({"cancelled": 1}, report["operations"]["launchOutcomes"])
        self.assertEqual([], report["operations"]["samples"])
        self.assertEqual([{"ledgerRow": 2, "reason": "missing"}], report["billing"]["pendingMovies"])
        self.assertIsNone(report["billing"]["totalBilledYen"])

    def test_g3_operations_require_original_basis_and_isolate_versions_and_capture_modes(self):
        self.add("observed", pilot=True)
        second = self.add("observed", release="c"*64)
        self.add("observed", release="c"*64, issue=54)
        self.add("observed", release="c"*64, issue=54, sent=NOW+920)
        with patch.object(machine, "playback"):
            self.cli(2, "--operations")
            basis = self.check()["basis"]
            groups = self.cli(3, "--operations", "--expected", basis)["operations"]["samples"]
            self.assertEqual([(50, 2, [2]), (50, 3, [3]), (54, 4, [4, 5])],
                             [(s["issue"], s["releaseRow"], s["ledgerRows"]) for s in groups])
            self.assertEqual((120, 135), (groups[2]["minSeconds"], groups[2]["maxSeconds"]))
            write(self.artifact(2, "outcome.json"), dict(second, sent=second["sent"]+1))
            self.cli(2, "--operations", "--expected", basis)
            write(self.artifact(2, "outcome.json"), dict(second, release=PIN))
            self.cli(2, "--operations", "--expected", basis)

    def test_g4_operations_distinguish_invoice_zero_unknown_and_overrun_without_disclosing_references(self):
        self.add("unconfirmed", issue=54)
        self.late_movie()
        self.add("guest-failed", issue=54)
        bills = csv_file(self.folder / "bills.csv", audit.BILLS, [
            [MONTH, "run3", "試験", "secret-c", "100.00000001"], [MONTH, "", "対象外", "secret-x", "1"],
            [MONTH, "run1", "試験", "secret-a", "0"]])
        report = self.cli(1, "--operations", "--expected", self.check()["basis"], "--bills", bills)
        ops = report["operations"]
        self.assertFalse(ops["samples"])
        self.assertEqual(["missing", "unprotected", "guest-failed"], [r["outcome"] for r in ops["trials"]])
        self.assertEqual(["0", None, "100.00000001"], [r["confirmedYen"] for r in ops["trials"]])
        self.assertEqual(["-60", None, "40.00000001"], [r["differenceFromEstimateYen"] for r in ops["trials"]])
        for metric in ("bootSeconds", "spotInterruptionRate", "cleanupFailureRate"):
            self.assertIsNone(ops[metric])
        self.assertIsNone(report["billing"]["totalBilledYen"])
        self.assertEqual([4], report["billing"]["overLedgerRows"])

    def test_g4_operations_compare_only_invoiced_successes_within_the_same_release(self):
        for kind in ("dry-run", "guest-failed", "observed", "observed"):
            self.add(kind)
        self.add("observed", release="c"*64)
        pin = self.check()["basis"]
        lines = [[MONTH, f"run{i}", "試験", f"secret-{i}", value]
                 for i, value in enumerate(("100", "90", "0", "62.25", "59.99999999"), 1)]
        for count, compared, delta, other in [(2, 0, None, None), (3, 1, "-60", None),
                                              (5, 2, "-57.75", "-0.00000001")]:
            bills = csv_file(self.folder / "bills.csv", audit.BILLS, lines[:count])
            report = self.cli(0 if count == 5 else 3, "--operations", "--expected", pin, "--bills", bills)
            first, second = report["operations"]["samples"]
            self.assertEqual([4, 5], first["ledgerRows"])
            self.assertEqual(compared, first["comparedEstimates"])
            self.assertEqual(delta, first["differenceFromEstimateYen"])
            self.assertEqual(other, second["differenceFromEstimateYen"])
            self.assertEqual(count, report["billing"]["confirmedRows"])

    def test_g1_movie_recovery_distinguishes_missing_late_and_verified_in_one_month(self):
        self.sheet.append(["setup", "", "", "", "", "", "", "10", "10", "", ""])
        self.add("dry-run", issue=54, monthTotal=110)
        self.add("unconfirmed", issue=54, monthTotal=210)
        self.late_movie(monthTotal=310)
        self.add("observed", issue=54, monthTotal=410)
        with patch.object(machine, "playback") as playback:
            result = self.check()
            playback.assert_called_once()
            self.assertEqual({"dry-run": 1, "observed": 1, "unconfirmed": 2}, result["outcomes"])
            self.assertEqual((3, 0), (result["launchRequests"], result["observations"]["interrupted"]))
            self.assertEqual(410, result["billing"]["reservedYen"])
            self.assertEqual([{"ledgerRow": 4, "reason": "missing"}, {"ledgerRow": 5, "reason": "unprotected"}],
                             result["billing"]["pendingMovies"])
            self.assertEqual(1, result["observations"]["observedRuns"])
            cases = self.folder / "cases.csv"
            for name in ("run2", "run3"):
                csv_file(cases, audit.CASES, [[MONTH, name, "save", "観測で判断"]])
                with self.subTest(name=name), self.assertRaisesRegex(Refused, "case"):
                    self.check(expected=result["basis"], cases=cases)

    def test_g2_movie_recovery_requires_verified_cleanup_and_exact_outcome_pair(self):
        row = self.late_movie(zeros=[NOW+1769, NOW+1799], deleted=NOW+1799, finished=NOW+1799)
        closed(row)
        for invalid in (dict(zeros=[NOW+1770, NOW+1799]), dict(zeros=[NOW+1769]), dict(deleted=NOW+1798),
                        dict(finished=NOW+1800), dict(hold="missing"), dict(phase="sealed"), dict(stage="task-exit"),
                        dict(verdict="late"), dict(verdict="observed"), dict(operation="unconfirmed"),
                        dict(operation="guest-failed"), dict(movie=dict(row["movie"], frames=7)),
                        dict(protectedAt=row["sent"]), dict(issue="54"), dict(receipt="")):
            with self.subTest(change=invalid.keys()), self.assertRaises(Refused):
                closed(dict(row, **invalid))
        original = {k: v for k, v in row.items() if k not in ("issue", "movie")}
        for result in ("unconfirmed", "observed"):
            with self.subTest(legacy=result), self.assertRaises(Refused):
                closed(dict(original, operation=result))

    def test_g2_movie_recovery_protection_must_precede_forced_shutdown(self):
        row = self.add("observed", issue=54, zeros=[NOW+1500, NOW+1530], deleted=NOW+1540, finished=NOW+1545)
        closed(dict(row, protectedAt=NOW+1469))
        for at in (NOW+1470, NOW+1500):
            with self.subTest(at=at), self.assertRaisesRegex(Refused, "movie-protection"):
                closed(dict(row, protectedAt=at))

    def test_g3_movie_recovery_refuses_unbound_media_changed_notes_and_another_job(self):
        first = self.add("unconfirmed", issue=54)
        row = self.late_movie()
        basis = self.check()["basis"]
        outcome_path = self.artifact(2, "outcome.json")
        for invalid in (dict(job=first["job"]), dict(grant=first["grant"]), dict(release="c"*64),
                        dict(receipt=first["receipt"]), dict(movie=dict(row["movie"], sha256="e"*64))):
            write(outcome_path, dict(row, **invalid))
            with self.subTest(field=list(invalid)), self.assertRaises(Refused):
                self.check()
        write(outcome_path, row)
        for job in (first["job"], row["job"]):
            path = self.folder / job
            path.mkdir()
            for file in (path / "proof.json", path / "capture.mp4", path / "1.png", path / "4.png",
                         self.folder / (job + ".frames.json")):
                file.write_bytes(CLIP)
                with self.subTest(file=file.name), self.assertRaisesRegex(Refused, "unexpected-images"):
                    self.check()
                file.unlink()
        self.assertEqual(basis, self.check(expected=basis)["basis"])

    def test_g3_movie_recovery_duplicate_receipt_rejected_even_with_matching_reports(self):
        first = self.add("unconfirmed", issue=54)
        self.late_movie(receipt=first["receipt"])
        with self.assertRaisesRegex(Refused, "duplicate-trial"):
            self.check()

    def test_g4_movie_recovery_confirmed_amounts_cannot_settle_a_pending_recording(self):
        self.add("unconfirmed", issue=54)
        self.late_movie()
        basis = self.cli(3)["basis"]
        bills = self.folder / "bills.csv"
        for amount, code in (("0", 3), ("100", 3), ("101", 1)):
            csv_file(bills, audit.BILLS, [[MONTH, "run1", "試験", "a", "0"],
                                          [MONTH, "run2", "試験", "b", amount]])
            result = self.cli(code, "--expected", basis, "--bills", bills)["billing"]
            self.assertEqual("pending" if code == 3 else "over-reservation", result["status"])
            self.assertEqual((2, 0, amount), (result["confirmedRows"], result["unknownRows"], result["confirmedYen"]))
            self.assertIsNone(result["totalBilledYen"])
            self.assertIsNone(result["differenceFromReserveYen"])
            self.assertEqual(2, len(result["pendingMovies"]))

    def test_g1_pilot_and_current_dry_guest_failure_observation_and_restart_are_separate(self):
        for pilot in (True, False):
            for kind in ("not-started", "guest-failed", "observed", "dry-run", "unconfirmed"):
                self.add(kind, pilot)
        result = self.check()
        self.assertEqual((4, 6, 2), (result["rehearsal"], result["launchRequests"], result["verifiedDrills"]))
        self.assertEqual(2, result["observations"]["unclassifiedRuns"])
        self.assertEqual(2, result["observations"]["hostOrGuestFailures"])
        self.assertEqual(2, result["observations"]["interrupted"])
        self.assertEqual(1000, result["billing"]["reservedYen"])

    def test_g1_thirty_seconds_apart_launch_before_ten_minutes_finish_before_thirty(self):
        row = outcome(1, "guest-failed")
        row.update(zeros=[NOW+600, NOW+630], deleted=NOW+650, finished=NOW+1799, sent=NOW+599)
        closed(row)
        closed(dict(row, zeros=[NOW+600, NOW+631]))
        for invalid in (dict(zeros=[NOW+600, NOW+629]), dict(finished=NOW+1800),
                        dict(sent=NOW+600), dict(zeros=[NOW+600, NOW+651]), dict(deadline=NOW+1801)):
            with self.subTest(invalid=invalid), self.assertRaises(Refused):
                closed(dict(row, **invalid))

    def test_g1_japan_month_includes_midnight_and_excludes_previous_second(self):
        start = int(datetime(2027, 1, 1, tzinfo=JST).timestamp())
        self.add("dry-run", start=start)
        self.assertEqual(1, self.check()["rehearsal"])
        with self.assertRaises(Refused):
            audit.reconcile("2026-12", self.folder, self.reports, self.ledger, [])
        self.assertTrue(stamp(start-1).startswith("2026-12"))

    def test_g1_overlapping_windows_are_not_independent(self):
        self.add("dry-run")
        self.add("guest-failed", start=NOW+159)
        with self.assertRaisesRegex(Refused, "overlap"):
            self.check()

    def test_g1_current_preflight_refusal_is_not_a_successful_rehearsal(self):
        self.add("not-started", fault="recovery-assume-denied", verdict="recovery-assume-denied")
        self.assertEqual({"recovery-assume-denied": 1}, self.check()["outcomes"])

    def test_g1_earlier_manual_proof_and_overhead_are_not_automated_operations(self):
        manual = self.folder / "old.json"
        self.manual.append(manual)
        fields = dict(trial="fixture", stage="recorded", sentOnce=True, verified=True, terminated=True,
                      submitted="2027-01-01T15:00:00+00:00", started="2027-01-02T00:00:30+09:00",
                      ended="2027-01-02T00:02:00+09:00", elapsed=90, observations=[
                          "2027-01-02T00:01:00+09:00", "2027-01-02T00:01:30+09:00"],
                      actual="pending", workflowErrors=0, outcome="failed", template=PIN, reservedJPY=40)
        write(manual, fields)
        self.sheet.extend([["個別試行1回", "", "", "", "", "", "40", "40", "40", "", ""],
                           ["setup", "", "", "", "", "", "", "20", "60", "", ""]])
        self.add("dry-run", monthTotal=160)
        result = self.check()
        self.assertEqual((40, 20, 100), (result["manualReservedYen"], result["overheadReservedYen"],
                                       result["automatedReservedYen"]))
        for change in (dict(elapsed=91), dict(verified=False), dict(submitted="2027-01-01T15:00:00"),
                       dict(submissionCount=2), dict(reservedJPY=41), dict(terminated=False),
                       dict(priorPendingJPY=0, sumReservedJPY=40, remainingJPY=3000)):
            write(manual, dict(fields, **change))
            with self.subTest(change=change), self.assertRaises(Refused):
                self.check()

    def test_g2_original_sheet_must_be_complete_and_unsettled(self):
        self.add("dry-run")
        for column, fake in enumerate(("", "", "", "あり", "observed", "31", "59", "99", "99", "0")):
            item = self.sheet[0].copy()
            item[column] = fake
            csv_file(self.ledger, audit.LEDGER, [item])
            with self.subTest(column=column), self.assertRaises(Refused):
                self.check()
        for invalid in ([], self.sheet*2):
            csv_file(self.ledger, audit.LEDGER, invalid)
            with self.assertRaises(Refused):
                self.check()

    def test_g3_only_checked_observations_can_enter_the_assessment(self):
        self.add("guest-failed")
        self.add("observed")
        basis = self.check()["basis"]
        cases = csv_file(self.folder / "cases.csv", audit.CASES, [[MONTH, "run2", "save", "観測で判断"]])
        with self.assertRaisesRegex(Refused, "unverified-basis"):
            self.check(cases=cases)
        self.assertEqual(1, self.check(expected=basis, cases=cases)["observations"]["determined"])
        for invalid in (["2026-12", "run2", "save", "値が不足"], [MONTH, "run1", "save", "値が不足"],
                        [MONTH, "run2", "", "値が不足"], [MONTH, "run2", "save", "unsure"]):
            csv_file(cases, audit.CASES, [invalid])
            with self.assertRaises(Refused):
                self.check(expected=basis, cases=cases)

    def test_g4_independent_post_and_receipt_must_match_the_same_job(self):
        a = self.add("dry-run")
        b = self.add("guest-failed")
        self.check()
        for change in (dict(job=a["job"]), dict(release="c"*64), dict(receipt=a["receipt"]),
                       dict(grant=a["grant"]), dict(stage=None), dict(hold=True), dict(extra="secret"),
                       dict(dry=False), dict(charge=True), dict(zeros=[]), dict(phase="watching")):
            write(self.artifact(2, "outcome.json"), dict(b, **change))
            with self.subTest(field=list(change)), self.assertRaises(Refused):
                self.check()
        write(self.artifact(2, "outcome.json"), b)
        self.reports.write_bytes(self.artifact(1, "reported").read_bytes())
        with self.assertRaisesRegex(Refused, "ticket-report"):
            self.check()

    def test_g4_incomplete_journal_and_ambiguous_json_cannot_disappear(self):
        self.add("dry-run")
        extra = self.artifact(2, "submit-once")
        write(extra, {})
        with self.assertRaisesRegex(Refused, "orphan-journal"):
            self.check()
        extra.unlink()
        self.artifact(1, "json").write_text('{"job":"a","job":"b"}', encoding="ascii")
        with self.assertRaisesRegex(Refused, "duplicate-field"):
            self.check()

    def test_g4_pilot_image_sequence_and_inventory_must_agree(self):
        self.add("observed", pilot=True)
        self.check()
        file = self.artifact(1, "frames.json")
        original = file.read_bytes()
        inventory = json.loads(original)
        inventory["frames"].reverse()
        write(file, inventory)
        with self.assertRaisesRegex(Refused, "image-inventory"):
            self.check()
        file.write_bytes(original)
        proof = self.folder / f"{1:032x}" / "proof.json"
        write(proof, dict(json.loads(proof.read_bytes()), receipt="f"*64))
        with self.assertRaisesRegex(Refused, "image-proof"):
            self.check()

    def test_g4_unreadable_frame_is_not_a_diagnostic_sample(self):
        row = self.add("observed")
        (self.folder / row["job"] / "4.png").write_bytes(b"not a valid image")
        with self.assertRaisesRegex(Refused, "image-content"):
            self.check()

    def test_g2_and_g5_old_and_new_rehearsals_and_evidence_can_be_reconciled_together(self):
        self.add("observed", pilot=True)
        self.add("dry-run", issue=54)
        recorded = self.add("observed", issue=54)
        with patch.object(machine, "playback") as playback:
            result = self.check()
        self.assertEqual((1, 2), (result["rehearsal"], result["observations"]["observedRuns"]))
        playback.assert_called_once_with(CLIP, recorded["movie"]["durationMs"], frames=8)

    def test_g3_and_g4_recording_requires_protection_both_zero_checks_and_intact_playback(self):
        row = self.add("observed", issue=54)
        outcome_path = self.artifact(1, "outcome.json")
        directory = self.folder / row["job"]
        proof_path = directory / "proof.json"
        proof = json.loads(proof_path.read_text())
        clip_path = directory / "capture.mp4"
        with patch.object(machine, "playback") as playback:
            basis = self.check()["basis"]
            playback.reset_mock()
            for change in (dict(issue=54.0), dict(protectedAt=True), dict(protectedAt=row["sent"] - 1),
                           dict(protectedAt=row["zeros"][0] + 1), dict(zeros=row["zeros"][:1]),
                           dict(deleted=row["zeros"][1] - 1), dict(verdict="unconfirmed"),
                           dict(movie=dict(row["movie"], stepMs=0))):
                write(outcome_path, dict(row, **change))
                with self.subTest(fields=change.keys()), self.assertRaises(Refused):
                    self.check()
            write(outcome_path, {k: v for k, v in row.items() if k != "protectedAt"})
            with self.assertRaisesRegex(Refused, "movie-protection"):
                self.check()
            write(outcome_path, row)
            clip_path.unlink()
            with self.assertRaisesRegex(Refused, "file"):
                self.check()
            clip_path.write_bytes(b"edited clip")
            with self.assertRaisesRegex(Refused, "movie-proof"):
                self.check()
            clip_path.write_bytes(CLIP)
            write(proof_path, dict(proof, steps=dict(proof["steps"], invoked=proof["steps"]["invoked"] - 1)))
            with self.assertRaisesRegex(Refused, "movie-proof"):
                self.check()
            write(proof_path, dict(proof, protectedAt=row["protectedAt"] + 1))
            with self.assertRaisesRegex(Refused, "image-proof"):
                self.check()
            write(proof_path, proof)
            frame = directory / "4.png"
            original = frame.read_bytes()
            frame.write_bytes(frame.read_bytes() + b"edited")
            with self.assertRaisesRegex(Refused, "image-proof"):
                self.check()
            frame.write_bytes(original)
            playback.assert_not_called()
            playback.side_effect = ValueError("damaged recording")
            with self.assertRaisesRegex(Refused, "movie-playback"):
                self.check()
            playback.side_effect = None
            self.assertEqual(basis, self.check(expected=basis)["basis"])

    def test_g4_repeat_receipt_refused_even_with_matching_notes(self):
        self.add("dry-run")
        self.add("not-started", receipt=f"{1:064x}")
        with self.assertRaisesRegex(Refused, "duplicate-trial"):
            self.check()

    def test_g4_repeat_slot_refused_even_with_matching_notes(self):
        first = self.add("dry-run")
        self.add("not-started", grant=first["grant"])
        with self.assertRaisesRegex(Refused, "duplicate-trial"):
            self.check()

    def test_g4_cannot_strip_drill_or_inherit_rehearsal_from_another_release(self):
        self.add("dry-run")
        row = self.add("unconfirmed", pilot=True, release="a"*64)
        with self.assertRaisesRegex(Refused, "drill-rehearsal"):
            self.check()
        row.pop("drill")
        write(self.artifact(2, "outcome.json"), row)
        with self.assertRaisesRegex(Refused, "drill-markers"):
            self.check()

    def test_g4_restart_must_follow_verification_and_precede_stop(self):
        self.add("dry-run")
        self.add("unconfirmed")
        self.check()
        mark = self.artifact(2, "stop-once")
        before = json.loads(self.artifact(2, "restart-at").read_bytes())
        after = json.loads(mark.read_bytes())
        for invalid in (dict(process=before["process"]), dict(nonce=before["nonce"]),
                        dict(at=NOW+341), dict(snapshot=dict(after["snapshot"], binding="1"*64))):
            write(mark, dict(after, **invalid))
            with self.subTest(field=list(invalid)), self.assertRaises(Refused):
                self.check()

    def test_g4_pinned_basis_detects_changes_outside_the_reported_fields(self):
        row = self.add("dry-run")
        basis = self.check()["basis"]
        write(self.artifact(1, "outcome.json"), dict(row, deleted=row["deleted"]-1))
        with self.assertRaisesRegex(Refused, "basis-changed"):
            self.check(expected=basis)

    def cli(self, code, *options):
        args = ["reconcile", "--jobs", str(self.folder), "--month", MONTH,
                "--reports", str(self.reports), "--ledger", str(self.ledger), *map(str, options)]
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", args), redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(code, audit.main())
        text = out.getvalue() + err.getvalue()
        for private in ("secret", str(self.folder), PIN, f"{1:032x}"):
            self.assertNotIn(private, text)
        if code == 2:
            self.assertEqual("", out.getvalue())
            self.assertRegex(err.getvalue(), "^HOLD [a-z-]+\n$")
        else:
            return json.loads(out.getvalue())

    def test_g5_pending_matched_over_and_invalid_are_private_and_read_only(self):
        self.add("dry-run")
        original = {p: p.read_bytes() for p in self.folder.iterdir()}
        basis = self.cli(3)["basis"]
        bills = self.folder / "secret.csv"
        for amount, code in (("", 3), ("0", 0), ("100.00000001", 1), ("=secret", 2)):
            csv_file(bills, audit.BILLS, [[MONTH, "run1", "試験", "secret", amount]])
            snapshot = bills.read_bytes()
            self.cli(code, "--expected", basis, "--bills", bills)
            self.assertEqual(snapshot, bills.read_bytes())
        bills.unlink()
        self.cli(2, "--expected", basis, "--bills", bills)
        self.assertEqual(original, {p: p.read_bytes() for p in self.folder.iterdir()})


class AllocationAndCauses(unittest.TestCase):
    costs = {"setup": (10, None), "vm": (100, 80)}

    def test_g2_unknown_zero_excluded_and_unallocated_are_distinct(self):
        bills = [[MONTH, "setup", "試験", "", ""], [MONTH, "", "対象外", "other", "1000"]]
        result = audit.settle(MONTH, self.costs, bills)
        self.assertEqual((2, None, None), (result["unknownRows"], result["confirmedYen"], result["totalBilledYen"]))
        self.assertEqual([2, 3], result["unknownLedgerRows"])
        self.assertEqual((1, 80), (result["estimatedRows"], result["estimatedYen"]))
        self.assertEqual(1, result["excluded"])
        bills[0][-2:] = ["a", "0"]
        bills.append([MONTH, "vm", "試験", "b", "75.50"])
        result = audit.settle(MONTH, self.costs, bills)
        self.assertEqual(Decimal("75.5"), result["totalBilledYen"])
        self.assertEqual(Decimal("-4.5"), result["differenceFromEstimateYen"])
        self.assertEqual(Decimal("-34.5"), result["differenceFromReserveYen"])
        result = audit.settle(MONTH, self.costs, bills + [[MONTH, "", "帰属未確認", "c", ""]])
        self.assertEqual("pending", result["status"])
        self.assertIsNone(result["totalBilledYen"])

    def test_g2_excess_is_not_offset_by_another_allocation(self):
        result = audit.settle(MONTH, self.costs, [
            [MONTH, "setup", "試験", "ref1", "0"], [MONTH, "vm", "試験", "ref2", "101"]])
        self.assertEqual([3], result["overLedgerRows"])
        self.assertEqual("over-reservation", result["status"])

    def test_g2_negative_duplicate_foreign_and_unattributed_amounts_cannot_settle(self):
        entry = [MONTH, "setup", "試験", "a", "0"]
        invalid = [
            [MONTH, "vm", "試験", "A", "0"], [MONTH, "setup", "試験", "b", "1"],
            [MONTH, "vm", "対象外", "c", "8"], [MONTH, "", "帰属未確認", "d", "7"],
            ["2026-12", "vm", "試験", "e", "4"], [MONTH, "unknown", "試験", "f", "3"],
            [MONTH, "vm", "試験", "", "0"],
        ]
        for text in ("-1", "1.000000001", "1e3", "1000000001", "NaN", " ", "0円", "1,000"):
            invalid.append([MONTH, "vm", "試験", "g", text])
        for item in invalid:
            with self.subTest(item=item), self.assertRaises(Refused):
                audit.settle(MONTH, self.costs, [entry, item])
        self.assertEqual(1_000_000_000, audit.yen("1000000000"))

    def test_g3_cause_retries_missing_conflicting_and_actionable_gaps(self):
        runs = {i: dict(operation="observed", verdict="observed") for i in range(9)}
        cases = [["a", "観測で判断"], ["A", "観測で判断"], ["b", "記録不足"], ["c", "値が不足"],
                 ["c", "順序が不足"], ["d", "観測で判断"], ["d", "値が不足"], ["e", "順序が不足"]]
        rows = [[MONTH, i, *item] for i, item in enumerate(cases)]
        self.assertEqual(dict(observedRuns=9, unclassifiedRuns=1, hostOrGuestFailures=0, interrupted=0,
                              distinctAssessedCauses=3, determined=1, needFurtherObservation=2,
                              conflictingCauses=1, incompleteCauses=1), audit.observations(MONTH, runs, rows))
        with self.assertRaises(Refused):
            audit.observations(MONTH, runs, rows + [rows[0]])

    def test_g3_cancelled_after_an_observation_stays_out_of_the_sample(self):
        runs = {"late": dict(operation="observed", verdict="observed", cancelled=NOW)}
        self.assertEqual(0, audit.observations(MONTH, runs, [])["observedRuns"])
        with self.assertRaises(Refused):
            audit.observations(MONTH, runs, [[MONTH, "late", "save", "観測で判断"]])


if __name__ == "__main__":
    unittest.main()
