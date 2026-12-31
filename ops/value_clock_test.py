import contextlib
import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import value_clock as clock
import value_time as scoring

SYNTHETIC_EVIDENCE = "synthetic-evidence-by-Sample-Name"
REPRODUCED = dict(status="reproduced", active_seconds="100", evidence=SYNTHETIC_EVIDENCE)


class Timing(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.docs = self.folder / "docs"
        self.docs.mkdir()
        self.records = self.folder / "records"
        self.sheet = self.folder / "time.csv"
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.manifest = [
            dict(case=case, repo="synthetic-repo", versions=["a" * 40, "b" * 40])
            for case in clock.REPORTS
        ]
        self.manifest_path = self.docs / "acceptance-value.jsonl"
        self.manifest_path.write_text(
            "".join(json.dumps(item) + "\n" for item in self.manifest), encoding="utf-8"
        )
        self.template = []
        for index, item in enumerate(self.manifest):
            arms = scoring.ARMS if index % 2 == 0 else scoring.ARMS[::-1]
            for arm in arms:
                self.template.append(dict(case=item["case"], arm=arm, status="pending",
                                          active_seconds="", evidence=""))
        self.template_path = self.docs / "acceptance-time.csv"
        self.write_csv(self.template_path, self.template)

    def write_csv(self, path, rows, fields=scoring.CSV_FIELDS):
        with path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    def session(self, operator):
        return clock.session(self.records, operator, self.docs)

    def csv_score(self):
        with patch.object(scoring, "DOCS", self.docs), patch.object(
                sys, "argv", ["value_time.py", str(self.sheet)]):
            return scoring.main()

    def write_records(self, rows):
        self.records.mkdir(exist_ok=True)
        assignments, _ = clock.load_assignments(self.docs)
        for (filename, expected, _, _), row in zip(assignments, rows, strict=True):
            data = {field: row[field] for field in scoring.RESULT_FIELDS}
            if data["status"] != "pending":
                (self.records / filename).write_text(json.dumps(dict(expected, **data)), encoding="utf-8")

    def test_pause_and_evidence_entry_are_excluded(self):
        answers = iter(["", "p", "", "y", "", "log"])
        ticks = iter([0, 3, 100, 104])
        record = clock.measure("report", lambda prompt: next(answers), lambda: next(ticks))
        self.assertEqual(record, dict(active_seconds="7.000", status="reproduced", evidence="log"))

    def test_interruption_and_separate_operator_resume(self):
        with patch.object(clock, "measure", side_effect=KeyboardInterrupt):
            self.assertEqual(self.session("A"), 2)
        self.assertFalse(self.records.exists())
        with patch.object(clock, "measure", return_value=REPRODUCED) as timer:
            self.assertEqual(self.session("A"), 0)
            first = (self.records / "A-01.json").read_bytes()
            with patch.object(clock, "measure", side_effect=EOFError):
                self.assertEqual(self.session("A"), 2)
            self.assertEqual(self.session("B"), 0)
            self.assertEqual(self.session("A"), 0)
            self.assertEqual(timer.call_count, 3)
        self.assertEqual((self.records / "A-01.json").read_bytes(), first)
        self.assertEqual({p.name for p in self.records.iterdir()}, {"A-01.json", "A-02.json", "B-01.json"})
        self.assertEqual(self.session("score"), 2)

    def test_failed_publish_leaves_no_partial_record_and_never_replaces_existing_record(self):
        with patch.object(clock, "measure", return_value=REPRODUCED), patch.object(
                clock.json, "dump", side_effect=OSError):
            self.assertEqual(self.session("A"), 2)
        self.assertEqual(list(self.records.iterdir()), [])
        path = self.records / "A-01.json"
        existing = b"another session already saved this"

        def finish_after_another_session(_):
            path.write_bytes(existing)
            return REPRODUCED

        with patch.object(clock, "measure", side_effect=finish_after_another_session):
            self.assertEqual(self.session("A"), 2)
        self.assertEqual(path.read_bytes(), existing)
        self.assertEqual(list(self.records.iterdir()), [path])

    def test_corrupt_record_blocks_only_its_operator_until_quarantined(self):
        self.records.mkdir()
        path = self.records / "A-01.json"
        corrupted = ('{"evidence": "' + SYNTHETIC_EVIDENCE).encode()
        path.write_bytes(corrupted)
        with patch.object(clock, "measure", return_value=REPRODUCED) as timer:
            self.assertEqual(self.session("A"), 2)
            self.assertEqual(self.session("score"), 2)
            timer.assert_not_called()
            self.assertEqual(self.session("B"), 0)
            quarantine = self.records / "quarantine"
            quarantine.mkdir()
            path.rename(quarantine / path.name)
            self.assertEqual(self.session("A"), 0)
        self.assertEqual((quarantine / path.name).read_bytes(), corrupted)
        self.assertIn("A-01.json", self.output.getvalue())
        self.assertNotIn(SYNTHETIC_EVIDENCE, self.output.getvalue())

    def test_invalid_record_identity_and_duplicate_keys_are_rejected_without_echo(self):
        self.write_records([dict(row, **REPRODUCED) for row in self.template])
        path = self.records / "A-01.json"
        valid = path.read_text(encoding="utf-8")
        for key in ("operator", "case", "arm", "version"):
            with self.subTest(field=key):
                path.write_text(json.dumps(dict(json.loads(valid), **{key: SYNTHETIC_EVIDENCE})),
                                encoding="utf-8")
                self.assertEqual(self.session("score"), 2)
        for modified in (valid[:-1] + ', "status": "reproduced"}',
                         json.dumps(dict(json.loads(valid), evidence=None)),
                         json.dumps(dict(json.loads(valid), evidence=" ")),
                         json.dumps(dict(json.loads(valid), active_seconds="0")),
                         json.dumps(dict(json.loads(valid), status="pending"))):
            path.write_text(modified, encoding="utf-8")
            self.assertEqual(self.session("score"), 2)
        path.write_text(valid, encoding="utf-8")
        (self.records / f"{SYNTHETIC_EVIDENCE}.json").write_text(valid, encoding="utf-8")
        self.assertEqual(self.session("score"), 2)
        self.assertNotIn(SYNTHETIC_EVIDENCE, self.output.getvalue())

    def test_incomplete_or_unsuccessful_pair_cannot_score(self):
        rows = [dict(row, **REPRODUCED) for row in self.template]
        for status in ("pending", "notReproduced", "inconclusive"):
            with self.subTest(status=status):
                partial = rows[:-1] + [dict(self.template[-1], status=status,
                                            active_seconds="" if status == "pending" else "3")]
                self.write_records(partial)
                self.write_csv(self.sheet, partial)
                self.assertEqual(self.session("score"), 2)
                self.assertEqual(self.csv_score(), 2)
                self.assertIn("比較可能な事例 12/13組", self.output.getvalue())

    def test_only_the_same_cases_count_as_paired_across_arms(self):
        rows = [dict(row, **REPRODUCED) for row in self.template]
        for index in (0, 2):
            rows[index] = self.template[index]
        self.write_records(rows)
        self.write_csv(self.sheet, rows)
        self.assertEqual(self.session("score"), 2)
        self.assertEqual(self.csv_score(), 2)
        self.assertEqual(self.output.getvalue().count("比較可能な事例 11/13組"), 2)
        self.assertNotIn("30%目標", self.output.getvalue())

    def test_completion_and_median_threshold_through_both_score_commands(self):
        for current, exit_code, label in (("69.99999", 0, "30%超"), ("70", 0, "30%"),
                                          ("70.00000000000000000000000001", 1, "30%未満")):
            with self.subTest(current=current):
                rows = []
                for index, row in enumerate(self.template):
                    numbers = ("10" if index // 2 < 6 else "100",
                               current if index // 2 < 7 else "1000")
                    elapsed = numbers[scoring.ARMS.index(row["arm"])]
                    rows.append(dict(row, **(REPRODUCED | {"active_seconds": elapsed})))
                self.write_records(rows)
                self.write_csv(self.sheet, reversed(rows))
                offset = self.output.tell()
                self.assertEqual(self.session("score"), exit_code)
                self.assertEqual(self.csv_score(), exit_code)
                self.assertEqual(self.output.getvalue()[offset:].count(f"（概算）{label} /"), 2)
                with patch.object(clock, "measure") as timer:
                    self.assertEqual(self.session("A"), 0)
                    self.assertEqual(self.session("B"), 0)
                    timer.assert_not_called()

    def test_csv_rejects_wrong_rows_and_columns_without_echo(self):
        rows = [dict(row, **REPRODUCED) for row in self.template]
        invalid = [rows[:-1], rows + rows[:1], rows[:-1] + rows[:1]]
        for field, value in (("case", SYNTHETIC_EVIDENCE), ("arm", SYNTHETIC_EVIDENCE),
                             ("status", SYNTHETIC_EVIDENCE), ("active_seconds", "NaN"),
                             ("active_seconds", "-1"), ("active_seconds", "0"),
                             ("active_seconds", "1_2"), ("evidence", " ")):
            invalid.append(rows[:-1] + [rows[-1] | {field: value}])
        for index, bad_rows in enumerate(invalid):
            with self.subTest(index=index):
                self.write_csv(self.sheet, bad_rows)
                self.assertEqual(self.csv_score(), 2)
        self.write_csv(self.sheet, rows, (*scoring.CSV_FIELDS, "evidence"))
        self.assertEqual(self.csv_score(), 2)
        for bad_line in ('"unfinished', 'a,b,c', 'a,b,c,d,e,f'):
            self.sheet.write_text(",".join(scoring.CSV_FIELDS) + "\n" + bad_line, encoding="utf-8")
            self.assertEqual(self.csv_score(), 2)
        self.assertNotIn(SYNTHETIC_EVIDENCE, self.output.getvalue())

    def test_fixed_manifest_count_and_operator_order(self):
        self.write_csv(self.sheet, [dict(row, **REPRODUCED) for row in self.template])
        self.template[0], self.template[1] = self.template[1], self.template[0]
        self.write_csv(self.template_path, self.template)
        with patch.object(clock, "measure") as timer:
            self.assertEqual(self.session("A"), 2)
            timer.assert_not_called()
        for invalid_manifest in (self.manifest[:-1], self.manifest[:-1] + self.manifest[:1],
                                 self.manifest[:-1] + [self.manifest[-1] | {"versions": ["invalid"]}]):
            self.manifest_path.write_text(
                "\n".join(json.dumps(item) for item in invalid_manifest), encoding="utf-8"
            )
            self.assertEqual(self.csv_score(), 2)
            self.assertEqual(self.session("score"), 2)


if __name__ == "__main__":
    unittest.main()
