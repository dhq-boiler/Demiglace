"""Independent judicial verification suite for experiments/governance/gate.py (DG-001)."""
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
import unittest

import experiments.governance.gate as gate
from experiments.governance.gate import (
    Decision,
    Evidence,
    Mandate,
    Scope,
    decide,
    evidence_digest,
)

VALID_STATUSES = frozenset({"合格", "不合格", "判定不能", "再審議"})
ARTIFACT_A = sha256(b"artifact-alpha").hexdigest()
ARTIFACT_B = sha256(b"artifact-beta").hexdigest()


def make_scope(
    project: str = "demiglace",
    requirement: str = "DG-001",
    revision: str = "rev-1",
    artifact: str = ARTIFACT_A,
) -> Scope:
    return Scope(
        project=project,
        requirement=requirement,
        revision=revision,
        artifact=artifact,
    )


def make_mandate(scope: Scope | None = None, **overrides: object) -> Mandate:
    target = scope if scope is not None else make_scope()
    base = Mandate(
        scope=target,
        humans=frozenset({"human-1", "human-2"}),
        quorum=1,
        approvals=frozenset({"human-1"}),
        approved_revision=target.revision,
        builders=frozenset({"builder-1"}),
        supervisors=frozenset({"supervisor-1"}),
        judges=frozenset({"judge-1", "judge-2"}),
        required=("check-unit", "check-policy"),
    )
    return replace(base, **overrides)


def make_evidence(
    scope: Scope,
    check: str,
    judge: str = "judge-1",
    outcome: str = "pass",
    content: bytes = b"verified-log-payload",
) -> tuple[Evidence, dict[str, bytes]]:
    digest = evidence_digest(scope, check, judge, outcome, content)
    return Evidence(scope, check, judge, outcome, digest), {digest: content}


def make_full_evidence(
    mandate: Mandate,
    outcomes: dict[str, str] | None = None,
    judge: str = "judge-1",
) -> tuple[list[Evidence], dict[str, bytes]]:
    outcomes = outcomes or {}
    rows: list[Evidence] = []
    blobs: dict[str, bytes] = {}
    for idx, check in enumerate(mandate.required):
        outcome = outcomes.get(check, "pass")
        payload = f"evidence:{check}:{idx}:{outcome}".encode()
        ev, blob = make_evidence(mandate.scope, check, judge, outcome, payload)
        rows.append(ev)
        blobs.update(blob)
    return rows, blobs


class TestGateIndependentVerification(unittest.TestCase):
    def assertValidDecision(self, decision: Decision, expected_status: str) -> None:
        self.assertIsInstance(decision, Decision)
        self.assertIn(decision.status, VALID_STATUSES)
        self.assertEqual(len({decision.status} & VALID_STATUSES), 1)
        self.assertEqual(decision.status, expected_status)
        self.assertIsInstance(decision.reason, str)
        self.assertTrue(decision.reason.strip())

    # ① 人間承認・同一版・同一成果物の必須全証拠で合格
    def test_c1_pass_with_human_approval_same_revision_same_artifact_all_evidence(self) -> None:
        mandate = make_mandate()
        rows, blobs = make_full_evidence(mandate)
        self.assertValidDecision(decide(mandate, rows, blobs), "合格")

    def test_c1_pass_with_multi_human_quorum_multiple_judges_and_reverse_row_order(self) -> None:
        scope = make_scope()
        mandate = make_mandate(
            scope,
            humans=frozenset({"h-1", "h-2", "h-3"}),
            quorum=2,
            approvals=frozenset({"h-1", "h-3"}),
            judges=frozenset({"j-1", "j-2"}),
            required=("c-1", "c-2", "c-3"),
        )
        e1, b1 = make_evidence(scope, "c-1", "j-1", "pass", b"log-1")
        e2, b2 = make_evidence(scope, "c-2", "j-2", "pass", b"log-2")
        e3, b3 = make_evidence(scope, "c-3", "j-1", "pass", b"log-3")
        blobs = {**b1, **b2, **b3, "unused-cas-entry": b"unrelated-blob"}
        self.assertValidDecision(decide(mandate, [e3, e1, e2], blobs), "合格")

    # ② 未承認は再審議
    def test_c2_reconsider_when_no_approvals(self) -> None:
        mandate = make_mandate(approvals=frozenset())
        rows, blobs = make_full_evidence(mandate)
        self.assertValidDecision(decide(mandate, rows, blobs), "再審議")

    def test_c2_reconsider_when_approvals_below_quorum(self) -> None:
        mandate = make_mandate(quorum=2, approvals=frozenset({"human-1"}))
        rows, blobs = make_full_evidence(mandate)
        self.assertValidDecision(decide(mandate, rows, blobs), "再審議")

    def test_c2_reconsider_when_non_human_in_approvals(self) -> None:
        for bad_approvals in (
            frozenset({"builder-1"}),
            frozenset({"supervisor-1"}),
            frozenset({"judge-1"}),
            frozenset({"outsider"}),
            frozenset({"human-1", "builder-1"}),
        ):
            with self.subTest(approvals=bad_approvals):
                mandate = make_mandate(quorum=1, approvals=bad_approvals)
                rows, blobs = make_full_evidence(mandate)
                self.assertValidDecision(decide(mandate, rows, blobs), "再審議")

    def test_c2_reconsider_when_quorum_invalid_or_bool(self) -> None:
        for bad_quorum in (0, -1, True, False, 1.0):
            with self.subTest(quorum=bad_quorum):
                mandate = make_mandate(quorum=bad_quorum)  # type: ignore[arg-type]
                rows, blobs = make_full_evidence(mandate)
                self.assertValidDecision(decide(mandate, rows, blobs), "再審議")

    def test_c2_reconsider_when_revision_blank_even_if_matching_approved_revision(self) -> None:
        for blank_rev in ("", "   ", "\t\n"):
            with self.subTest(revision=blank_rev):
                scope = make_scope(revision=blank_rev)
                mandate = make_mandate(scope, approved_revision=blank_rev)
                rows, blobs = make_full_evidence(mandate)
                self.assertValidDecision(decide(mandate, rows, blobs), "再審議")

    # ③ 実装者・監督の司法兼任拒否
    def test_c3_reject_builder_also_serving_as_judge(self) -> None:
        mandate = make_mandate(
            builders=frozenset({"shared-agent"}),
            judges=frozenset({"shared-agent", "judge-2"}),
        )
        rows, blobs = make_full_evidence(mandate, judge="judge-2")
        self.assertValidDecision(decide(mandate, rows, blobs), "判定不能")

    def test_c3_reject_supervisor_also_serving_as_judge(self) -> None:
        mandate = make_mandate(
            supervisors=frozenset({"shared-agent"}),
            judges=frozenset({"shared-agent", "judge-2"}),
        )
        rows, blobs = make_full_evidence(mandate, judge="judge-2")
        self.assertValidDecision(decide(mandate, rows, blobs), "判定不能")

    def test_c3_reject_any_other_role_overlap_or_missing_role_group(self) -> None:
        cases = [
            {"builders": frozenset({"agent-x"}), "supervisors": frozenset({"agent-x"})},
            {"humans": frozenset({"human-1"}), "approvals": frozenset({"human-1"}), "judges": frozenset({"human-1"})},
            {"humans": frozenset({"human-1"}), "approvals": frozenset({"human-1"}), "supervisors": frozenset({"human-1"})},
            {"humans": frozenset({"human-1"}), "approvals": frozenset({"human-1"}), "builders": frozenset({"human-1"})},
            {"builders": frozenset()},
            {"supervisors": frozenset()},
            {"judges": frozenset()},
        ]
        for overrides in cases:
            with self.subTest(overrides=overrides):
                mandate = make_mandate(**overrides)
                rows, blobs = make_full_evidence(mandate, judge="judge-1")
                self.assertValidDecision(decide(mandate, rows, blobs), "判定不能")

    def test_c3_reject_unnormalized_or_empty_principal_names(self) -> None:
        for bad_name in ("", "  ", " judge-1", "judge-1 ", "\tjudge-1"):
            with self.subTest(bad_name=repr(bad_name)):
                mandate = make_mandate(judges=frozenset({bad_name, "judge-2"}))
                rows, blobs = make_full_evidence(mandate, judge="judge-2")
                self.assertValidDecision(decide(mandate, rows, blobs), "判定不能")

    def test_c3_reject_evidence_signed_by_builder_supervisor_human_or_outsider(self) -> None:
        mandate = make_mandate()
        for unauthorized in ("builder-1", "supervisor-1", "human-1", "unknown-judge"):
            with self.subTest(signer=unauthorized):
                rows, blobs = make_full_evidence(mandate, judge=unauthorized)
                self.assertValidDecision(decide(mandate, rows, blobs), "判定不能")

    # ④ 証拠欠落は判定不能
    def test_c4_indeterminate_when_all_evidence_missing(self) -> None:
        mandate = make_mandate()
        self.assertValidDecision(decide(mandate, [], {}), "判定不能")

    def test_c4_indeterminate_when_one_required_check_missing(self) -> None:
        mandate = make_mandate()
        rows, blobs = make_full_evidence(mandate)
        self.assertValidDecision(decide(mandate, rows[:1], blobs), "判定不能")

    def test_c4_missing_evidence_takes_precedence_over_failing_check(self) -> None:
        mandate = make_mandate(required=("c-fail", "c-missing"))
        ev_fail, blobs = make_evidence(mandate.scope, "c-fail", "judge-1", "fail", b"failed-output")
        self.assertValidDecision(decide(mandate, [ev_fail], blobs), "判定不能")

    def test_c4_indeterminate_when_blob_missing_empty_or_corrupted(self) -> None:
        mandate = make_mandate(required=("c-1",))
        ev, blobs = make_evidence(mandate.scope, "c-1", "judge-1", "pass", b"intact-bytes")
        with self.subTest(case="blob_missing"):
            self.assertValidDecision(decide(mandate, [ev], {}), "判定不能")
        with self.subTest(case="blob_corrupted"):
            self.assertValidDecision(decide(mandate, [ev], {ev.digest: b"tampered-bytes"}), "判定不能")
        with self.subTest(case="blob_empty_bytes"):
            empty_ev, empty_blobs = make_evidence(mandate.scope, "c-1", "judge-1", "pass", b"")
            self.assertValidDecision(decide(mandate, [empty_ev], empty_blobs), "判定不能")

    def test_c4_indeterminate_when_evidence_fields_tampered_or_outcome_unrecognized(self) -> None:
        mandate = make_mandate(required=("c-1", "c-2"))
        e1, b1 = make_evidence(mandate.scope, "c-1", "judge-1", "fail", b"log-1")
        e2, b2 = make_evidence(mandate.scope, "c-2", "judge-2", "pass", b"log-2")
        blobs = {**b1, **b2}

        with self.subTest(case="outcome_flipped_fail_to_pass"):
            forged = replace(e1, outcome="pass")
            self.assertValidDecision(decide(mandate, [forged, e2], blobs), "判定不能")

        with self.subTest(case="judge_swapped"):
            forged = replace(e2, judge="judge-1")
            self.assertValidDecision(decide(mandate, [e1, forged], blobs), "判定不能")

        with self.subTest(case="check_swapped"):
            single_m = make_mandate(required=("c-2",))
            forged = replace(e1, check="c-2", outcome="fail")
            self.assertValidDecision(decide(single_m, [forged], blobs), "判定不能")

        for bad_outcome in ("pending", "skip", "PASS", "FAIL", ""):
            with self.subTest(bad_outcome=bad_outcome):
                single_m = make_mandate(required=("c-1",))
                ev_bad, blob_bad = make_evidence(single_m.scope, "c-1", "judge-1", bad_outcome, b"raw")
                self.assertValidDecision(decide(single_m, [ev_bad], blob_bad), "判定不能")

    def test_c4_indeterminate_on_duplicate_or_unexpected_checks_or_invalid_scope_fields(self) -> None:
        mandate = make_mandate(required=("c-1",))
        e1, b1 = make_evidence(mandate.scope, "c-1", "judge-1", "pass", b"run-1")
        e1_dup, b2 = make_evidence(mandate.scope, "c-1", "judge-2", "pass", b"run-2")
        e_extra, b3 = make_evidence(mandate.scope, "c-extra", "judge-1", "pass", b"extra")
        self.assertValidDecision(decide(mandate, [e1, e1_dup], {**b1, **b2}), "判定不能")
        self.assertValidDecision(decide(mandate, [e1, e_extra], {**b1, **b3}), "判定不能")

        invalid_scopes = [
            make_scope(project=""),
            make_scope(project="   "),
            make_scope(requirement=""),
            make_scope(requirement="  "),
            make_scope(artifact="a" * 63),
            make_scope(artifact="a" * 65),
            make_scope(artifact="A" * 64),
            make_scope(artifact="g" * 64),
            make_scope(artifact=ARTIFACT_A + "\n"),
        ]
        for bad_scope in invalid_scopes:
            with self.subTest(bad_scope=bad_scope):
                bad_m = make_mandate(bad_scope)
                rows, blobs = make_full_evidence(bad_m)
                self.assertValidDecision(decide(bad_m, rows, blobs), "判定不能")

        for bad_required in ((), ("c-1", "c-1"), ("c-1", "   ")):
            with self.subTest(bad_required=bad_required):
                bad_m = make_mandate(required=bad_required)
                self.assertValidDecision(decide(bad_m, [], {}), "判定不能")

    # ⑤ 全証拠があり未達なら不合格
    def test_c5_fail_when_all_required_evidence_present_and_any_check_fails(self) -> None:
        mandate = make_mandate(required=("c-1", "c-2", "c-3"))
        rows, blobs = make_full_evidence(mandate, outcomes={"c-2": "fail"})
        self.assertValidDecision(decide(mandate, rows, blobs), "不合格")

    def test_c5_fail_when_all_required_checks_fail_with_valid_evidence(self) -> None:
        mandate = make_mandate(required=("c-1", "c-2"))
        rows, blobs = make_full_evidence(mandate, outcomes={"c-1": "fail", "c-2": "fail"})
        self.assertValidDecision(decide(mandate, rows, blobs), "不合格")

    # ⑥ 改版で再審議
    def test_c6_reconsider_when_requirement_revised_after_approval(self) -> None:
        revised_scope = make_scope(revision="rev-2")
        mandate = make_mandate(revised_scope, approved_revision="rev-1")
        rows, blobs = make_full_evidence(mandate)
        self.assertValidDecision(decide(mandate, rows, blobs), "再審議")

    # ⑦ 別版・別成果物の混在は合格禁止
    def test_c7_prohibit_pass_when_mixing_different_revisions_or_artifacts(self) -> None:
        current_scope = make_scope(revision="rev-2", artifact=ARTIFACT_A)
        old_rev_scope = make_scope(revision="rev-1", artifact=ARTIFACT_A)
        other_art_scope = make_scope(revision="rev-2", artifact=ARTIFACT_B)
        other_req_scope = make_scope(requirement="DG-999", revision="rev-2", artifact=ARTIFACT_A)

        mandate = make_mandate(current_scope, required=("c-1", "c-2"))
        e_cur_1, b_cur_1 = make_evidence(current_scope, "c-1", "judge-1", "pass", b"cur-1")
        e_cur_2, b_cur_2 = make_evidence(current_scope, "c-2", "judge-1", "pass", b"cur-2")

        for foreign_scope in (old_rev_scope, other_art_scope, other_req_scope):
            with self.subTest(mode="replace_second_check", foreign_scope=foreign_scope):
                e_foreign, b_foreign = make_evidence(foreign_scope, "c-2", "judge-1", "pass", b"foreign")
                decision = decide(mandate, [e_cur_1, e_foreign], {**b_cur_1, **b_foreign})
                self.assertNotEqual(decision.status, "合格")
                self.assertValidDecision(decision, "判定不能")

            with self.subTest(mode="append_extra_row_to_passing_set", foreign_scope=foreign_scope):
                e_foreign, b_foreign = make_evidence(foreign_scope, "c-1", "judge-1", "pass", b"foreign")
                decision = decide(
                    mandate,
                    [e_cur_1, e_cur_2, e_foreign],
                    {**b_cur_1, **b_cur_2, **b_foreign},
                )
                self.assertNotEqual(decision.status, "合格")
                self.assertValidDecision(decision, "判定不能")

            with self.subTest(mode="relabel_foreign_digest_with_current_scope", foreign_scope=foreign_scope):
                e_foreign, b_foreign = make_evidence(foreign_scope, "c-2", "judge-1", "pass", b"foreign")
                relabeled = replace(e_foreign, scope=current_scope)
                decision = decide(mandate, [e_cur_1, relabeled], {**b_cur_1, **b_foreign})
                self.assertNotEqual(decision.status, "合格")
                self.assertValidDecision(decision, "判定不能")

    # ⑧ 4区分排他、自動公開なし・純粋オフライン性・ダイジェスト境界分離
    def test_c8_four_categories_exclusive_pure_offline_and_immutable(self) -> None:
        forbidden_modules = {"os", "sys", "subprocess", "socket", "urllib", "http", "pathlib", "shutil"}
        imported_names = set(gate.__dict__.keys())
        self.assertTrue(forbidden_modules.isdisjoint(imported_names))

        mandate = make_mandate()
        rows, blobs = make_full_evidence(mandate)
        rows_snapshot = list(rows)
        blobs_snapshot = dict(blobs)
        decision = decide(mandate, rows, blobs)

        self.assertEqual(rows, rows_snapshot)
        self.assertEqual(blobs, blobs_snapshot)
        self.assertValidDecision(decision, "合格")

        with self.assertRaises(FrozenInstanceError):
            decision.status = "不合格"  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            mandate.quorum = 99  # type: ignore[misc]

    def test_c8_evidence_digest_domain_separation_against_null_and_boundary_injection(self) -> None:
        s1 = make_scope(project="p\x00a", requirement="r", revision="v1", artifact=ARTIFACT_A)
        s2 = make_scope(project="p", requirement="a\x00r", revision="v1", artifact=ARTIFACT_A)
        d1 = evidence_digest(s1, "chk", "jdg", "pass", b"x\x00y")
        d2 = evidence_digest(s2, "chk", "jdg", "pass", b"x\x00y")
        d3 = evidence_digest(s1, "chk\x00jdg", "", "pass", b"x\x00y")
        d4 = evidence_digest(s1, "chk", "jdg", "pass\x00x", b"y")
        self.assertEqual(len({d1, d2, d3, d4}), 4)

    # 境界回帰試験（静的型注釈 frozenset[str] を実行時に破る入力でも例外を送出せず再審議を返すこと）
    def test_boundary_defect_runtime_tuple_approvals_lexicographical_bypass(self) -> None:
        cases = [
            {"humans": ("human-z",), "approvals": ("builder-a",)},
            {"humans": frozenset({"human-z"}), "approvals": ("human-z",)},
            {"humans": ("human-z",), "approvals": frozenset({"human-z"})},
            {"humans": frozenset({1}), "approvals": frozenset({1})},
        ]
        for overrides in cases:
            with self.subTest(**overrides):
                mandate = make_mandate(quorum=1, **overrides)  # type: ignore[arg-type]
                rows, blobs = make_full_evidence(mandate)
                decision = decide(mandate, rows, blobs)
                self.assertValidDecision(decision, "再審議")

    def test_boundary_defect_runtime_list_duplicate_approvals_quorum_bypass(self) -> None:
        cases = [
            {"humans": ["human-1", "human-2"], "approvals": ["human-1", "human-1"]},
            {"humans": frozenset({"human-1", "human-2"}), "approvals": ["human-1", "human-1"]},
            {"humans": {"human-1", "human-2"}, "approvals": {"human-1", "human-2"}},
            {"humans": None, "approvals": frozenset({"human-1"})},
        ]
        for overrides in cases:
            with self.subTest(**overrides):
                mandate = make_mandate(quorum=2, **overrides)  # type: ignore[arg-type]
                rows, blobs = make_full_evidence(mandate)
                decision = decide(mandate, rows, blobs)
                self.assertValidDecision(decision, "再審議")


if __name__ == "__main__":
    unittest.main()
