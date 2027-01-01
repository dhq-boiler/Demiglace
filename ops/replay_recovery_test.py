"""Offline only. Exercise the guardian with a synthetic or previously recorded WPF session."""
import argparse
from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from aws_s3_mock import bucket
from aws_s3_restart_test import exercise_restart
from aws_session_test import FILES, SUBJECT, completion_record, digest, retain
from session_evidence_test import fixture
from session_replay_evidence import check_records
from session_s3 import SessionArchive, SessionRecovery
from session_vault import verify_snapshot

sys.path.insert(0, str(Path(__file__).resolve().parent / "aws_trial"))
from automation_test import Fixture, Scenario


def recorded(path, checksum):
    attempt = UUID(hex=path.stem)
    if path.name != attempt.hex + ".zip" or path.is_symlink() or not attempt.int:
        raise ValueError("Expected the original synthetic session ZIP")
    marker, expected = completion_record(path, attempt, checksum)
    if marker.read_bytes() != expected:
        raise ValueError("Wrong completion record")
    desktop = check_records(path.parent, attempt, checksum)
    return attempt, desktop


class Vault:
    def __init__(self, path, attempt, info):
        self.path, self.attempt, self.info = path, attempt, info
        self.events = ["claim", "restored"]
        self.receipts = {}

    def send(self, action, index=0, **fields):
        if action == "status":
            events = [dict(action=v, sequence=i) for i, v in enumerate(self.events)]
            phase = "cleanup" if self.events[-1] == "collected" else "preparing"
            return dict(run=dict(id=str(self.attempt), phase=phase, events=events), recordingStored=self.path.exists())
        signature = sha256(json.dumps([action, fields], sort_keys=True).encode()).digest()
        if index in self.receipts:
            if self.receipts[index] != signature:
                raise ValueError("Conflicting dispatch")
            return
        if index != len(self.events) or action != ("played", "diagnosed", "recording", "collected")[index-2]:
            raise ValueError("Unexpected dispatch")
        if action == "recording":
            with self.path.open("xb") as target:
                target.write(b64decode(fields["movie"]["data"], validate=True))
        self.events.append(action)
        self.receipts[index] = signature

    def verify(self, movie, checksum):
        if (movie["durationMs"] != self.info["durationMs"] or movie["stepMs"] != self.info["invokeMs"]
                or movie["reason"] is not None or checksum != self.info["sha256"]):
            raise ValueError("Wrong vault metadata")
        return self.path.read_bytes()


class Guest(Fixture):
    def __init__(self, source, recording):
        super().__init__()
        self.source, self.recording = source, recording

    def plan(self, row):
        return dict(super().plan(row), recipe=self.recording.recipe)

    def protect_result(self, row):
        return self.recording.protect_result(row)

    def check_reclaim(self, row, action):
        execute = super().check_reclaim(row, action)

        def remove():
            self.source.unlink()
            execute()

        return remove

    def preserve(self, row):
        if self.source.exists():
            raise AssertionError("Source still available")
        return self.recording.preserve(row)

    def empty(self, row):
        self.recording.empty(row)
        super().empty(row)


class Recovery(Scenario):
    archive = None

    def setUp(self):
        super().setUp()
        self.root = Path(self.enterContext(TemporaryDirectory()))
        if self.archive:
            path, checksum = self.archive
            attempt, desktop = recorded(path, checksum)
        else:
            source = self.root / "pattern"
            source.mkdir()
            attempt = fixture(source)
            path, checksum = retain(source, attempt, self.root / "sample")
            desktop = 2
        hashes = {name: digest(SUBJECT / name) for name in FILES}
        with path.open("rb") as stream:
            data = stream.read(3*1024**2 + 1)
        info, _ = verify_snapshot(data, checksum, attempt, hashes)
        self.assertIs(type(desktop), int)
        self.assertEqual(desktop, info["sessions"]["desktop"])
        self.origin = path
        self.copy = self.root / "temporary-vm.zip"
        self.copy.write_bytes(data)
        self.expected = dict(digest=checksum, hashes=hashes, info=info,
                             environment=dict(buildHash=hashes["Fixture.dll"], recording=True, dpi=info["desktopDpi"]))
        self.trial = self.job(attempt.hex)
        self.bucket = self.enterContext(bucket())
        self.remote = SessionArchive(*self.bucket, attempt)
        self.journal = self.root / "collection.json"
        self.vault = Vault(self.root / "vault.mp4", attempt, info)
        self.cloud = Guest(self.copy, self.adapter())
        self.start()

    def adapter(self):
        return SessionRecovery(self.remote, self.journal, self.vault.verify, **self.expected)

    def transfer(self, restart=False):
        hashes, env = self.expected["hashes"], self.expected["environment"]
        checksum = self.remote.stage(self.copy, self.expected["digest"], hashes)
        self.assertIsNone(self.cloud.protect_result(self.trial.read()))
        if restart:
            release = exercise_restart(self.bucket, self.journal, self.remote.attempt, str(uuid4()), checksum,
                                       "Original", hashes, env, self.vault.send, self.vault.verify,
                                       "recording", session_zip=True)
        else:
            release = self.remote.commit(checksum, "Original", hashes, self.vault.send, env,
                                         self.vault.verify, self.journal)
        self.assertEqual(release, 6)
        self.assertEqual(self.vault.events.count("recording"), 1)

    def test_g1_g2_g3_mp4_survives_response_loss_restarts_and_removal(self):
        self.transfer(restart=True)
        self.cloud.lost.add("terminate")
        self.tick(5)
        self.assertFalse(self.copy.exists())
        self.assertEqual(self.trial.read()["terminate"]["evidence"], digest(self.vault.path))
        self.trial = self.job(self.remote.attempt.hex)
        self.cloud.recording = self.adapter()
        self.tick(10)
        self.tick(29)
        self.assertNotIn("empty", self.cloud.log)
        self.tick(1)
        self.assertEqual(self.tick(1), "done")
        result = self.trial.read()
        self.assertEqual(result["verdict"], "observed")
        self.assertEqual(result["zeros"][1] - result["zeros"][0], 30)
        self.assertLess(result["finished"], result["deadline"])
        self.assertEqual(result["proof"], self.adapter().preserve(result))
        self.assertEqual(result["proof"]["receipt"], digest(self.origin))
        for action in ("run", "terminate", "delete"):
            self.assertEqual(self.cloud.log.count(action), 1)
        movie = result["proof"]["movie"]
        print("PASS offline MP4", movie["durationMs"], "ms", movie["decoded"], "frames, source copy removed")

    def test_g4_missing_receipt_still_reclaims_once_without_acceptance(self):
        self.tick(1440)
        self.assertFalse(self.copy.exists())
        self.tick(5)
        row = self.finish()
        self.assertEqual(row["terminate"]["reason"], "deadline")
        self.assertEqual(row["verdict"], "unconfirmed")
        self.assertNotIn("received", row["proof"])
        self.assertLess(row["finished"], row["deadline"])

    def test_g3_monitor_waits_during_in_flight_transfer_even_after_the_first_minute(self):
        self.remote.stage(self.copy, self.expected["digest"], self.expected["hashes"])
        original = self.remote.client.delete_object

        def observe(**kwargs):
            self.assertEqual(self.tick(60), "wait")
            return original(**kwargs)

        with patch.object(self.remote.client, "delete_object", observe):
            self.remote.commit(self.expected["digest"], "Original", self.expected["hashes"],
                               self.vault.send, self.expected["environment"], self.vault.verify, self.journal)
        self.assertNotIn("halt", self.trial.read())
        self.assertTrue(self.copy.exists())
        self.tick()
        self.tick(1)
        self.assertEqual(self.finish()["verdict"], "observed")

    def test_g4_pending_zip_survives_deadline_and_is_collected_after_the_vm_disappears(self):
        self.remote.stage(self.copy, self.expected["digest"], self.expected["hashes"])
        self.tick(1440)
        self.assertFalse(self.copy.exists())
        self.tick(1)
        self.tick(30)
        self.assertNotIn("empty", self.cloud.log)
        self.assertNotIn("delete", self.cloud.log)
        self.assertEqual(self.remote.commit(self.expected["digest"], "Original", self.expected["hashes"],
                                            self.vault.send, self.expected["environment"], self.vault.verify,
                                            self.journal), 6)
        self.tick(5)
        self.assertEqual(self.tick(5), "done")
        row = self.trial.read()
        self.assertLess(row["finished"], row["deadline"])
        self.assertEqual(row["verdict"], "unconfirmed")
        self.assertEqual(row["proof"]["movie"]["sha256"], digest(self.vault.path))
        self.assertEqual(self.cloud.log.count("terminate"), 1)

    def test_g5_wrong_attempt_and_changed_vault_hold_until_the_same_movie_returns(self):
        self.transfer()
        row = self.trial.read()
        for wrong in (dict(row, job=uuid4().hex), dict(row, plan={"recipe": "0"*64})):
            with self.assertRaises(ValueError):
                self.cloud.protect_result(wrong)
        self.tick(3)
        self.tick(1)
        original = self.vault.path.read_bytes()
        self.vault.path.write_bytes(original[:100])
        self.assertEqual(self.tick(30), "wait")
        self.assertNotIn("delete", self.cloud.log)
        self.assertNotIn("empty", self.cloud.log)
        self.vault.path.write_bytes(original)
        self.tick(5)
        self.assertEqual(self.tick(5), "done")
        self.assertEqual(self.cloud.log.count("terminate"), 1)
        self.assertEqual(self.vault.events.count("recording"), 1)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, help="Original synthetic WPF ZIP with split-registrar receipts")
    parser.add_argument("--sha256", help="Expected archive SHA-256 from the independent trial record")
    args = parser.parse_args()
    if bool(args.archive) != bool(args.sha256):
        parser.error("Specify both --archive and --sha256 or neither")
    if args.archive:
        Recovery.archive = args.archive, args.sha256.lower()
    unittest.main(argv=[sys.argv[0]], verbosity=2)
