"""Implementation regressions, separate from the independent DG-001 acceptance suite."""
from dataclasses import replace
import unittest

from experiments.governance.gate import decide
from experiments.governance.test_independent import make_full_evidence, make_mandate


class GateBoundary(unittest.TestCase):
    def test_string_cannot_hide_a_shared_identity(self):
        for role in ("builders", "supervisors", "judges"):
            with self.subTest(role=role):
                member = "supervisors" if role == "supervisors" else "builders"
                mandate = make_mandate(judges=frozenset({"ab"}), **{member: frozenset({"ab"})})
                malformed = replace(mandate, **{role: "ab"})
                self.assertEqual(decide(malformed, *make_full_evidence(malformed, judge="ab")).status, "判定不能")

    def test_seats_require_sets_of_identifiers(self):
        for role in ("builders", "supervisors", "judges"):
            for value in (None, ["judge-1"], ("agent",), {"agent"}, frozenset({1})):
                with self.subTest(role=role, value=value):
                    mandate = make_mandate(**{role: value})
                    self.assertEqual(decide(mandate, *make_full_evidence(mandate)).status, "判定不能")

    def test_malformed_scope_or_check_is_not_accepted(self):
        mandate = make_mandate()
        rows, blobs = make_full_evidence(mandate)
        for update in (dict(scope=None), dict(required="ab"), dict(required=([],)),
                       dict(required=(" check",)), dict(required=list(mandate.required))):
            self.assertEqual(decide(replace(mandate, **update), rows, blobs).status, "判定不能")
        for field in ("project", "requirement", "artifact"):
            for value in (None, " x"):
                invalid = replace(mandate, scope=replace(mandate.scope, **{field:value}))
                self.assertEqual(decide(invalid, *make_full_evidence(invalid)).status, "判定不能")
        for revision in (None, " rev-1", 1):
            invalid = replace(mandate, scope=replace(mandate.scope, revision=revision), approved_revision=revision)
            self.assertEqual(decide(invalid, *make_full_evidence(invalid)).status, "再審議")

    def test_bad_evidence_shape_never_passes_or_raises(self):
        mandate = make_mandate()
        rows, blobs = make_full_evidence(mandate)
        for invalid in (None, tuple(rows), [None], [{"check":"x"}]):
            self.assertEqual(decide(mandate, invalid, blobs).status, "判定不能")
        for field in ("scope", "check", "judge", "outcome", "digest"):
            altered = [replace(rows[0], **{field:[]}), rows[1]]
            self.assertEqual(decide(mandate, altered, blobs).status, "判定不能")
        for invalid in (None, [], {key: bytearray(value) for key, value in blobs.items()}):
            self.assertEqual(decide(mandate, rows, invalid).status, "判定不能")
