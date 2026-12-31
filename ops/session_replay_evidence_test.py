"""A successful controller alone cannot authorize a recording or a completion marker."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from uuid import uuid4

from aws_session_test import completion_record, retain
from session_evidence_test import fixture
from session_replay_evidence import check_controller, collect


class ReplayEvidence(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name)
        self.trial = fixture(data)
        self.root = data / "results"
        self.archive, self.sha = retain(data, self.trial, self.root)
        self.ready, self.expected = completion_record(self.archive, self.trial, self.sha)
        uid = self.trial.hex
        self.controller = dict(
            Name="Demiglace-Replay-" + uid, Stage="finished", Error="none", Registered=True, Runs=1,
            Before="none", RegisteredRights="none", GrantRequested=True, GrantAdded=True, AtStart="direct",
            Stopped=False, Result="0x00000000", Receipt=dict(Trial=uid, Valid=True), Pass=True,
            Deleted=True, Absent=True, Idle=True, After="direct", Restored=True, Final="none")
        self.records = dict(
            scope=dict(trial=uid, host=dict(DesktopOwner=True, StandardUser=True, Session=2)),
            controller=self.controller,
            cleanup=dict(trial=uid, archiveSha256=self.sha, kitAbsent=True, stageAbsent=True,
                         taskAbsent=True, rightsMatch=True),
            postflight=dict(trial=uid, verifiedAbsent=True))
        for name, record in self.records.items():
            self.write(name, record)

    def write(self, name, record):
        (self.root / (name + ".json")).write_text(json.dumps(record), encoding="utf8")

    def test_only_the_verified_record_can_be_recovered_locally(self):
        for _ in range(2):
            self.assertEqual(collect(self.root, self.trial, self.sha)["decoded"], 10)
            self.assertEqual(self.ready.read_bytes(), self.expected)
            for name in ("steps.json", "agent.json", "capture.mp4"):
                self.assertEqual((self.root / name).read_bytes(), (self.root.parent / name).read_bytes())

    def test_restoring_a_new_right_must_preserve_the_existing_group(self):
        auto = dict(self.controller, Before="group", RegisteredRights="both", GrantRequested=False,
                    GrantAdded=False, AtStart="both", After="both", Final="group")
        check_controller(auto, self.trial)
        check_controller(dict(auto, RegisteredRights="group", AtStart="group", After="group",
                              Restored=False), self.trial)
        with self.assertRaises(ValueError):
            check_controller(dict(auto, Final="none"), self.trial)

    def test_wrong_trial_rights_or_unconfirmed_removal_block_completion(self):
        for name, fields in (
            ("scope", dict(trial=uuid4().hex)),
            ("scope", dict(host=dict(self.records["scope"]["host"], Session=3))),
            ("scope", dict(host=dict(self.records["scope"]["host"], StandardUser=False))),
            ("controller", dict(Runs=2)), ("controller", dict(Runs=True)),
            ("controller", dict(Receipt=dict(Trial=uuid4().hex, Valid=True))),
            ("controller", dict(Stopped=True)), ("controller", dict(Absent=False)),
            ("controller", dict(GrantAdded=False)), ("controller", dict(Restored=False)),
            ("controller", dict(Final="direct")), ("controller", dict(Before="denied")),
            ("cleanup", dict(trial=uuid4().hex)), ("cleanup", dict(kitAbsent=False)),
            ("cleanup", dict(stageAbsent=False)), ("cleanup", dict(archiveSha256="0"*64)),
            ("postflight", dict(trial=uuid4().hex)), ("postflight", dict(verifiedAbsent=False)),
        ):
            with self.subTest(name=name, fields=fields):
                self.write(name, dict(self.records[name], **fields))
                with self.assertRaises(ValueError):
                    collect(self.root, self.trial, self.sha)
                self.assertFalse(self.ready.exists())
                self.assertFalse((self.root / "capture.mp4").exists())
                self.write(name, self.records[name])

    def test_conflicting_local_recording_stays_untouched(self):
        target = self.root / "capture.mp4"
        target.write_bytes(b"other")
        with self.assertRaises(ValueError):
            collect(self.root, self.trial, self.sha)
        self.assertEqual(target.read_bytes(), b"other")
        self.assertFalse(self.ready.exists())


if __name__ == "__main__":
    main()
