"""Offline boundaries for the synthetic Azure handoff, timing and unsettled cost."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

import azure_rehearsal as lab


def stamp(clock):
    return "2027-01-01T" + clock + "+00:00"


def example(delivered=True):
    ids = {k: str(uuid4()) for k in lab.IDS}
    kit = dict(Artifact="a"*64, Symbols="b"*64, Recipe="c"*64)
    binding = dict(ids, provider="azure", kit=kit)
    pin = "d"*64 if delivered else None
    recovery = dict(activity="Succeeded", foreignResource="Alert", evidence="Stored" if delivered else "Failed",
                    residuals=["Address", "Disk", "NetworkInterface", "Snapshot"])
    observed = dict(ids, simulationOnly=True, firstEmpty=stamp("00:00:07"), recordingSha256=pin, recovery=recovery,
                    **{key.lower(): value for key, value in kit.items()})
    sent = dict(ids, simulationOnly=True, scope=lab.SCOPE.copy(), state="submitted", revision=2,
                submittedAt=stamp("00:00:00"), deadline=stamp("00:30:00"), heldYen=95)
    sent["monitorRun"] = sent.pop("run")
    trial = dict(deepcopy(sent), state="pending", confirmedAt=stamp("00:00:37"), actualYen=None)
    warning = dict(reason="resources-present", at=stamp("00:00:06.8"))
    row = dict(trial=trial, estimate=35, synthetic=True, recoveryWarnings=[warning],
               recoveryTiming=dict(expectedSeconds=600, upperSeconds=1800, elapsedSeconds=37))
    balance = dict(reserved=0, pending=95, settled=0, remaining=2905)
    history = dict(total=1, items=[row], summary=dict(balance=balance, busy=False, simulationOnly=True))
    return dict(binding=binding, observation=observed, submitted=sent, history=history,
                protected=stamp("00:00:05") if delivered else None, removed=stamp("00:00:06"), pin=pin)


class AzureClosureTest(unittest.TestCase):
    def setUp(self):
        self.data = example()
        self.history = self.data["history"]
        self.row, = self.history["items"]
        self.trial = self.row["trial"]

    def rejects(self, target, **changes):
        for name, value in changes.items():
            old = target[name]
            target[name] = value
            try:
                with self.subTest(field=name, value=value), self.assertRaises(ValueError):
                    lab.validate_closure(**self.data)
            finally:
                target[name] = old

    def test_g1_every_stage_is_simulation_only(self):
        self.rejects(self.history["summary"], simulationOnly=False)
        self.rejects(self.row, synthetic=False)
        for step in (self.trial, self.data["submitted"], self.data["observation"]):
            self.rejects(step, simulationOnly=False)
        for scope in (self.trial["scope"], self.data["submitted"]["scope"]):
            self.rejects(scope, provider="gcp", account="other", region="other", purchase="spot")
        self.rejects(self.data["binding"], provider="aws")

    def test_g2_all_three_kit_digests_must_match(self):
        self.rejects(self.data["observation"], artifact="f"*64, recipe="d"*64, symbols="e"*64)
        self.rejects(self.data["binding"], kit={})

    def test_g3_recovered_monitor_cannot_substitute_a_recording_or_lose_its_scope(self):
        self.rejects(self.data["observation"], recordingSha256="0"*64)
        self.rejects(self.data["observation"]["recovery"], activity="Pending", evidence="Failed",
                     foreignResource="Reclaim", residuals=["Disk"])
        self.rejects(self.data, protected=None, pin=None)

    def test_g3_a_different_trial_project_run_or_quote_cannot_close_a_hold(self):
        for name in lab.IDS:
            self.rejects(self.data["observation"], **{name: str(uuid4())})
            field = "monitorRun" if name == "run" else name
            for step in (self.trial, self.data["submitted"]):
                self.rejects(step, **{field: str(uuid4())})
        self.rejects(self.data["submitted"], revision=1, state="held")
        self.rejects(self.history, total=2, items=[self.row, self.row])

    def test_g4_protection_precedes_removal_and_the_final_two_empty_scans(self):
        self.rejects(self.data, protected=stamp("00:00:06.0000001"), removed=stamp("00:00:04"))
        self.rejects(self.data, removed=stamp("00:00:07.0000001"))
        self.rejects(self.row, recoveryWarnings=[])
        self.rejects(self.row, recoveryWarnings=self.row["recoveryWarnings"]*2)
        self.rejects(self.row["recoveryWarnings"][0], at=stamp("00:00:07"), reason="invalid-input")
        self.rejects(self.trial, deadline=stamp("00:30:01"), submittedAt=stamp("00:00:00.0000001"))

    def test_g4_30_seconds_inclusive_even_at_dotnet_tick_precision(self):
        self.rejects(self.data["observation"], firstEmpty=stamp("00:00:07.0000001"))
        self.assertEqual(lab.validate_closure(**self.data)["elapsedSeconds"], 37)
        self.trial["confirmedAt"] = stamp("00:00:37.0000001")
        self.row["recoveryTiming"]["elapsedSeconds"] = 38
        self.assertEqual(lab.validate_closure(**self.data)["elapsedSeconds"], 38)

    def test_g4_confirmation_must_precede_the_30_minute_deadline(self):
        self.trial["confirmedAt"] = stamp("00:29:59.9999999")
        self.row["recoveryTiming"]["elapsedSeconds"] = 1800
        self.assertEqual(lab.validate_closure(**self.data)["elapsedSeconds"], 1800)
        self.rejects(self.trial, confirmedAt=stamp("00:30:00"))
        self.rejects(self.trial, confirmedAt=stamp("00:30:00.0000001"))

    def test_g5_pending_is_neither_free_nor_settled(self):
        for data in (self.data, example(delivered=False)):
            result = lab.validate_closure(**data)
            self.assertIsNone(result["actualYen"])
            self.assertEqual((result["estimateYen"], result["pendingYen"]), (35, 95))
        self.rejects(self.trial, actualYen=0, state="settled", heldYen=35)
        self.rejects(self.history["summary"], busy=True)
        self.rejects(self.history["summary"]["balance"], pending=0, remaining=3000, reserved=95, settled=95)
        self.rejects(self.row, estimate=95)
        self.rejects(self.row["recoveryTiming"], expectedSeconds=1, upperSeconds=1799, elapsedSeconds=1)

    def test_g5_pinned_summary_cannot_upgrade_missing_media_to_live_success_or_clear_a_charge(self):
        output = Path(self.enterContext(TemporaryDirectory()))
        data = example(delivered=False)
        report = dict(lab.validate_closure(**data), binding=data["binding"],
                      submittedAt=data["submitted"]["submittedAt"], protectedAt=None, removedAt=data["removed"],
                      recording="missing", evidenceSha256=None, reestimatedYen=None,
                      liveAcceptance="unverified", simulationOnly=True)
        path = output / "rehearsal.json"

        def save(summary):
            body = lab.encode(summary)
            path.write_bytes(body)
            return sha256(body).hexdigest()

        pin = save(report)
        self.assertEqual(lab.verify(output, pin), report)
        for key, value in (("liveAcceptance", "passed"), ("recording", "replayed"), ("simulationOnly", False),
                           ("reestimatedYen", 8), ("actualYen", 0), ("protectedAt", stamp("00:00:05"))):
            other = save(dict(report, **{key: value}))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "Changed rehearsal"):
                lab.verify(output, pin)
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.verify(output, other)
        save(report)
        (output / "recording").mkdir()
        with self.assertRaisesRegex(ValueError, "Inconsistent missing"):
            lab.verify(output, pin)


if __name__ == "__main__":
    unittest.main()
