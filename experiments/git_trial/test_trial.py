import hashlib
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from .trial import Blocked, MAIN, Trial


class Integration(unittest.TestCase):
    def setUp(self):
        self.t = Trial()
        self.addCleanup(self.t.temp.cleanup)
        self.git = self.t.git
        self.t.claim("ui", "human")
        self.t.claim("keys", "agent", "sponsor")
        self.ui = self.change("ui", "view", "settings")
        self.keys = self.change("keys", "key", "enter")
        self.t.submit("1", "ui", ["87"])
        self.t.submit("2", "keys", ["87", "89"])

    def change(self, branch, filename, content, parent=None):
        ref = "refs/heads/" + branch
        old = self.t.ref(ref)
        parent = parent or old
        blob = self.git("hash-object", "-w", "--stdin", data=content)
        entries = [line for line in self.git("ls-tree", parent).splitlines()
                   if not line.endswith("\t" + filename)]
        entries.append(f"100644 blob {blob}\t{filename}")
        tree = self.git("mktree", data="\n".join(entries) + "\n")
        new = self.t.commit(tree, content, parent)
        self.git("update-ref", ref, new, old)
        return new

    def candidate(self, pr):
        return self.t.candidate(self.t.snapshot()[1], pr, "policy-v1")

    def check(self, pr):
        c = self.candidate(pr)
        actual = self.git("show", c["tree"] + (":view" if pr == "1" else ":key"))
        self.t.record(c, "judge", actual in ("settings", "enter"), actual)
        return c

    def merge(self, pr):
        return self.t.integrate(pr, "policy-v1")

    def test_two_claims_from_same_snapshot_have_one_winner(self):
        both_ready = Barrier(2, timeout=10)
        save = self.t.save

        def concurrent_save(*args):
            both_ready.wait()
            save(*args)

        def claim(worker):
            try:
                self.t.claim("shared", worker)
                return worker
            except Blocked as error:
                self.assertIn("transaction rejected", str(error))
                return None

        with patch.object(self.t, "save", concurrent_save), ThreadPoolExecutor(2) as pool:
            winners = list(filter(None, pool.map(claim, ["human", "agent"])))
        self.assertEqual(winners, [self.t.snapshot()[1]["branches"]["shared"]["worker"]])

    def test_three_individual_passes_cannot_replace_combined_test(self):
        self.t.claim("editor", "markdown", "editor-owner")
        self.change("editor", "markdown", "enter")
        self.t.submit("3", "editor", ["87"])

        def submissions(tree):
            files = self.git("ls-tree", "--name-only", tree).splitlines()
            bindings = {f: self.git("show", tree + ":" + f) for f in files}
            return int(bindings.get("view") == "settings" and bindings.get("key") == "enter") + int(
                bindings.get("markdown") == "enter")

        for pr in ("1", "2", "3"):
            single = self.candidate(pr)
            self.assertLessEqual(submissions(single["tree"]), 1)
            self.t.record(single, "judge", True, "at most one submission")
        order = ["1", "2", "3"]
        candidate = self.t.combined(self.t.snapshot()[1], order, "policy-v1")
        self.assertEqual(submissions(candidate["tree"]), 2)
        with self.assertRaisesRegex(Blocked, "role"):
            self.t.record_combined(candidate, "editor-owner", True, "self")
        self.t.record_combined(candidate, "judge", False, "double submission")
        self.change("editor", "markdown", "ctrl-enter")
        with self.assertRaisesRegex(Blocked, "stale"):
            self.t.record_combined(candidate, "judge", True, "old")
        fixed = self.t.combined(self.t.snapshot()[1], order, "policy-v1")
        self.assertEqual(submissions(fixed["tree"]), 1)
        self.t.record_combined(fixed, "judge", True, "one submission")
        state = self.t.snapshot()[1]
        reverse = self.t.combined(state, order[::-1], "policy-v1")
        self.assertEqual(reverse["tree"], fixed["tree"])
        self.assertNotEqual(reverse, state["combined"]["candidate"])
        self.assertEqual([s["combined"]["passed"] for s in self.t.history()
                          if s["event"] == "combined"], [True, False])
        self.assertEqual(self.t.ref(MAIN), candidate["base"])
        with self.assertRaisesRegex(Blocked, "retest"):
            self.merge("3")

    def test_combined_order_requires_predecessor(self):
        self.t.claim("editor", "markdown")
        self.change("editor", "markdown", "enter")
        self.t.submit("3", "editor", ["87"], ["2"])
        state = self.t.snapshot()[1]
        for order in (["3", "2"], ["1", "3"]):
            with self.assertRaisesRegex(Blocked, "dependency"):
                self.t.combined(state, order, "policy-v1")
        self.t.combined(state, ["2", "3"], "policy-v1")

    def test_exclusive_claim_and_confirmed_transfer(self):
        self.check("2")
        with self.assertRaisesRegex(Blocked, "occupied"):
            self.t.claim("keys", "other")
        with self.assertRaisesRegex(Blocked, "wrong worker"):
            self.t.stop("keys", "other")
        with self.assertRaisesRegex(Blocked, "stop required"):
            self.t.handover("keys", "other")
        self.t.stop("keys", "agent")
        self.t.handover("keys", "other")
        with self.assertRaisesRegex(Blocked, "retest"):
            self.merge("2")
        for actor in ("other", "agent", "sponsor"):
            with self.assertRaisesRegex(Blocked, "role"):
                self.t.record(self.candidate("2"), actor, True, "ok")
        self.check("2")
        actor = self.t.audit(self.merge("2"))["candidate"]["actor"]
        self.assertEqual((actor["start"], actor["previous"]["owner"]), (self.keys, "sponsor"))

    def test_new_base_requires_combined_test_and_preserves_history(self):
        first = self.check("2")
        self.check("1")
        self.merge("1")
        self.assertEqual(self.t.remaining("87"), {"2": "open"})
        with self.assertRaisesRegex(Blocked, "retest"):
            self.merge("2")
        second = self.check("2")
        self.assertEqual(first["head"], second["head"])
        self.assertNotEqual(first["tree"], second["tree"])
        self.assertEqual(self.git("show", second["tree"] + ":view"), "settings")
        merge = self.merge("2")
        self.assertEqual(self.git("rev-parse", merge + "^{tree}"), second["tree"])
        self.assertEqual(self.t.remaining("89"), {})
        self.assertIn(first, [s["prs"]["2"]["result"]["candidate"] for s in self.t.history()
                              if "result" in s["prs"].get("2", {})])

    def test_conflict_resolution_and_new_head_invalidate_previous_result(self):
        old = self.check("2")
        base = self.change("main", "key", "another")
        with self.assertRaisesRegex(Blocked, "conflict"):
            self.merge("2")
        self.change("keys", "key", "enter", parent=base)
        with self.assertRaisesRegex(Blocked, "retest"):
            self.merge("2")
        self.check("2")
        self.change("keys", "extra", "added")
        with self.assertRaisesRegex(Blocked, "retest"):
            self.merge("2")
        with self.assertRaisesRegex(Blocked, "stale"):
            self.t.record(old, "judge", True, "old")

    def test_atomic_compare_at_write(self):
        for branch in ("main", "keys"):
            c = self.check("2")
            with self.assertRaisesRegex(Blocked, "transaction rejected"):
                self.t.integrate("2", "policy-v1", before_write=lambda: self.change(branch, branch, "race"))
            self.assertEqual(self.t.remaining("89"), {"2": "open"})
            self.assertNotIn("merge", [s["event"] for s in self.t.history()])
            if branch == "keys":
                self.assertEqual(self.t.ref(MAIN), c["base"])

    def test_lost_reply_replays_receipt_and_audit(self):
        c = self.check("2")
        self.merge("2")
        saved = self.t.ref(MAIN)
        self.change("main", "other", "later")
        before = self.t.snapshot()[0], self.t.ref(MAIN)
        self.assertEqual(self.merge("2"), saved)
        self.assertEqual(before, (self.t.snapshot()[0], self.t.ref(MAIN)))
        r = self.t.audit(saved)
        self.assertEqual(r["candidate"], c)
        self.assertEqual((r["judge"], r["passed"]), ("judge", True))
        self.assertEqual(r["digest"], hashlib.sha256(b"enter").hexdigest())
        self.assertEqual(self.git("remote"), "")

    def test_external_integration_is_held_and_withdrawal_not_completion(self):
        self.check("1")
        self.git("update-ref", MAIN, self.ui)
        with self.assertRaisesRegex(Blocked, "already integrated"):
            self.merge("1")
        self.t.withdraw("2")
        with self.assertRaisesRegex(Blocked, "closed"):
            self.merge("2")
        self.assertEqual(self.t.remaining("87"), {"1": "open", "2": "withdrawn"})
        self.assertEqual(self.t.ref(MAIN), self.ui)

    def test_equivalent_external_squash_needs_reconciliation(self):
        c = self.check("2")
        squash = self.t.commit(c["tree"], "external squash", c["base"])
        self.git("update-ref", MAIN, squash)
        with self.assertRaisesRegex(Blocked, "reconcile"):
            self.merge("2")
        self.assertEqual(self.t.ref(MAIN), squash)
        self.assertEqual(self.t.remaining("89"), {"2": "open"})

    def test_dependencies_rule_change_and_negative_verdict(self):
        self.t.claim("markdown", "agent2", "sponsor")
        self.change("markdown", "md", "preview")
        self.t.submit("3", "markdown", ["87"], ["2"])
        with self.assertRaisesRegex(Blocked, "dependency"):
            self.candidate("3")
        c = self.check("2")
        with self.assertRaisesRegex(Blocked, "retest"):
            self.t.integrate("2", "policy-v2")
        self.t.record(c, "judge", False, "failure")
        with self.assertRaisesRegex(Blocked, "retest"):
            self.merge("2")
        self.check("2")
        self.merge("2")
        self.assertEqual(self.candidate("3")["base"], self.t.ref(MAIN))
