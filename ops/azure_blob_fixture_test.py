"""Exercise the local pipe with fresh synthetic media and no WPF process."""
from contextlib import suppress
from hashlib import sha256
from multiprocessing import get_context
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from uuid import UUID

import azure_blob_fixture as fixture
import azure_wpf
from aws_trial.wpf_movie import encode_sample, header


def receiver(channel, archive, binding, lose_ack=None, timeout=10):
    fixture.TIMEOUT = timeout
    with channel:
        channel.send_bytes(b"ready")
        try:
            pin, statuses = fixture.receive(channel, archive, binding, lose_ack=lose_ack)
        except fixture.FixtureError as error:
            channel.send_bytes(str(error).encode("ascii"))
        else:
            if channel.poll(2) and channel.recv_bytes(4) == b"next":
                channel.send_bytes(azure_wpf.encode([pin, statuses]))


class AzureBlobFixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        deltas = (100, 110, 120, 140, 110, 180, 5, 5)
        frames = [azure_wpf.Image.new("RGB", (360, 216), color)
                  for color in ("navy", "silver", "teal", "white")]
        cls.movie = header(deltas) + b"".join(encode_sample(i, frames[i // 2]) for i in range(8))

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="blob-fixture-")))
        self.binding = dict(provider="azure", attempt=str(UUID(int=1)), run=str(UUID(int=2)),
                            kit={"Artifact": "a" * 64, "Symbols": "b" * 64, "Recipe": "c" * 64})
        self.receipt = dict(simulationOnly=True, binding=self.binding, fault=azure_wpf.EXPECTED_FAULT,
                            steps=dict(covered=210, before=470, invoked=690, observed=760, end=770),
                            movie=dict(sha256=sha256(self.movie).hexdigest(), durationMs=770, frames=8, stepMs=690))
        self.raw = azure_wpf.encode(self.receipt)
        self.pin = sha256(self.raw).hexdigest()
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "capture.mp4").write_bytes(self.movie)
        (self.source / "evidence.json").write_bytes(self.raw)
        (self.source / "synthetic.log").write_bytes(b"synthetic private canary")
        self.archive = self.root / "archive"

    def start_receiver(self, *, binding=None, lose_ack=None, timeout=10):
        context = get_context("spawn")
        guest, storage = context.Pipe(duplex=True)
        self.enterContext(guest)
        with storage:
            expected = self.binding if binding is None else binding
            proc = context.Process(target=receiver, args=(storage, self.archive, expected, lose_ack, timeout))
            proc.start()
        self.addCleanup(self.finish, proc)
        self.assertEqual(self.read(guest, 5), b"ready")
        return guest

    def finish(self, proc):
        proc.join(3)
        if proc.is_alive():
            proc.terminate()
            proc.join(3)
        self.assertEqual(proc.exitcode, 0)
        proc.close()

    def read(self, guest, limit):
        self.assertTrue(guest.poll(12), "missing receiver response")
        return guest.recv_bytes(limit)

    def assert_rejected(self, guest):
        self.assertEqual(self.read(guest, 1), b"X")
        self.assertEqual(self.read(guest, 64), b"Synthetic evidence receive failed")

    def packet(self, tag, data, *, binding=None, pin=None):
        identity = sha256(azure_wpf.encode(self.binding if binding is None else binding)).digest()
        return fixture._packet(tag, identity, bytes.fromhex(self.pin if pin is None else pin), data)

    def assert_transfer(self, lose_ack, statuses):
        guest = self.start_receiver(lose_ack=lose_ack)
        self.assertEqual(fixture.upload(guest, self.source, self.binding, self.pin), statuses)
        guest.send_bytes(b"next")
        self.assertEqual(self.read(guest, 160), azure_wpf.encode([self.pin, statuses]))
        for name in ("capture.mp4", "evidence.json", "synthetic.log"):
            (self.source / name).unlink()
        self.source.rmdir()
        self.assertEqual({p.name for p in self.archive.iterdir()}, {"capture.mp4", "evidence.json"})
        self.assertEqual((self.archive / "capture.mp4").read_bytes(), self.movie)
        self.assertEqual((self.archive / "evidence.json").read_bytes(), self.raw)
        self.assertEqual(azure_wpf.read_archive(self.archive, self.binding, self.pin, decode=False), self.receipt)

    def test_g3_create_preserves_media_and_receipt_with_a_reusable_pipe(self):
        self.assert_transfer(None, ["created", "created"])

    def test_g4_unknown_movie_ack_does_not_retry(self):
        self.assert_transfer("movie", ["unknown", "created"])

    def test_g4_unknown_receipt_ack_does_not_retry(self):
        self.assert_transfer("receipt", ["created", "unknown"])

    def test_g4_no_movie_ack_is_inferred_from_silence_and_late_ack_is_not_for_the_receipt(self):
        guest = MagicMock()
        guest.poll.side_effect = [False, True]
        guest.recv_bytes.return_value = fixture.ACKS[b"M"]
        with self.assertRaises(fixture.FixtureError):
            fixture.upload(guest, self.source, self.binding, self.pin)
        self.assertEqual([c.args[0][:1] for c in guest.send_bytes.call_args_list], [b"M", b"R"])

    def test_g4_missing_responses_never_repeat_a_create_or_imply_confirmation(self):
        guest = MagicMock()
        guest.poll.return_value = False
        self.assertEqual(fixture.upload(guest, self.source, self.binding, self.pin), ["unknown", "unknown"])
        self.assertEqual([c.args[0][:1] for c in guest.send_bytes.call_args_list], [b"M", b"R"])
        guest.recv_bytes.assert_not_called()

    def test_g4_existing_archive_is_preserved(self):
        shutil.copytree(self.source, self.archive, ignore=shutil.ignore_patterns("*.log"))
        for binding in (self.binding, dict(self.binding, attempt="another-trial")):
            with self.subTest(binding=binding):
                guest = self.start_receiver(binding=binding)
                guest.send_bytes(self.packet(b"M", self.movie, binding=binding))
                self.assert_rejected(guest)
                self.assertEqual((self.archive / "capture.mp4").read_bytes(), self.movie)
                self.assertEqual((self.archive / "evidence.json").read_bytes(), self.raw)

    def test_g4_refuses_wrong_order_attempt_release_and_movie_bytes(self):
        changed_kit = dict(self.binding["kit"], Artifact="d" * 64)
        movie = self.packet(b"M", self.movie)
        for label, packet in (
            ("order", self.packet(b"R", self.raw)),
            ("attempt", self.packet(b"M", self.movie, binding=dict(self.binding, attempt="other"))),
            ("release", self.packet(b"M", self.movie, binding=dict(self.binding, kit=changed_kit))),
            ("digest", movie[:-1] + bytes([movie[-1] ^ 1])),
            ("size", self.packet(b"M", self.movie + b"!")),
        ):
            with self.subTest(label=label):
                guest = self.start_receiver()
                # A bounded Windows pipe read can reject the frame before the writer finishes.
                with suppress(BrokenPipeError) if label == "size" else suppress():
                    guest.send_bytes(packet)
                self.assert_rejected(guest)
                self.assertFalse(self.archive.exists())

    def test_g4_refuses_a_duplicate_or_invalid_receipt_and_discards_partial_evidence(self):
        movie = self.packet(b"M", self.movie)
        foreign = azure_wpf.encode(dict(self.receipt, binding=dict(self.binding, attempt="other")))
        unrelated = azure_wpf.encode(dict(self.receipt, movie=dict(self.receipt["movie"], sha256="0" * 64)))
        for label, pin, packet in (
            ("duplicate", self.pin, movie),
            ("pin", self.pin, self.packet(b"R", self.raw, pin="0" * 64)),
            ("digest", self.pin, self.packet(b"R", self.raw + b" ")),
            ("binding", sha256(foreign).hexdigest(), self.packet(b"R", foreign, pin=sha256(foreign).hexdigest())),
            ("movie", sha256(unrelated).hexdigest(),
             self.packet(b"R", unrelated, pin=sha256(unrelated).hexdigest())),
        ):
            with self.subTest(label=label):
                guest = self.start_receiver()
                guest.send_bytes(self.packet(b"M", self.movie, pin=pin))
                self.assertEqual(self.read(guest, 1), b"C")
                with suppress(BrokenPipeError) if label == "duplicate" else suppress():
                    guest.send_bytes(packet)
                self.assert_rejected(guest)
                self.assertFalse(self.archive.exists())

    def test_g5_receipt_never_sent_after_deadline_during_movie_ack_wait(self):
        for late in (0, .001):
            guest = MagicMock()
            with self.subTest(late=late), patch.object(fixture, "monotonic", return_value=0) as clock:
                def pause(_):
                    clock.return_value = fixture.TIMEOUT + late
                    return False
                guest.poll.side_effect = pause
                with self.assertRaisesRegex(fixture.FixtureError, "^Synthetic evidence upload failed$"):
                    fixture.upload(guest, self.source, self.binding, self.pin)
                self.assertEqual([c.args[0][:1] for c in guest.send_bytes.call_args_list], [b"M"])

    def test_g5_final_ack_must_arrive_before_the_original_deadline(self):
        for late in (-.001, 0, .001):
            guest = MagicMock()
            guest.poll.return_value = True
            with self.subTest(late=late), patch.object(fixture, "monotonic", return_value=0) as clock:
                def ack(_):
                    if guest.send_bytes.call_count == 1:
                        return fixture.ACKS[b"M"]
                    clock.return_value = fixture.TIMEOUT + late
                    return fixture.ACKS[b"R"]
                guest.recv_bytes.side_effect = ack
                if late < 0:
                    self.assertEqual(fixture.upload(guest, self.source, self.binding, self.pin), ["created"]*2)
                else:
                    with self.assertRaises(fixture.FixtureError):
                        fixture.upload(guest, self.source, self.binding, self.pin)
                self.assertEqual([c.args[0][:1] for c in guest.send_bytes.call_args_list], [b"M", b"R"])

    def test_g5_readable_does_not_mean_the_entire_object_arrived_in_time(self):
        for tag in (b"M", b"R"):
            receiver = MagicMock()
            packets = iter((self.packet(b"M", self.movie), self.packet(b"R", self.raw)))
            receiver.poll.return_value = True
            with self.subTest(tag=tag), patch.object(fixture, "monotonic", return_value=0) as clock:
                def delayed(_):
                    packet = next(packets)
                    if packet[:1] == tag:
                        clock.return_value = fixture.TIMEOUT
                    return packet
                receiver.recv_bytes.side_effect = delayed
                with self.assertRaisesRegex(fixture.FixtureError, "^Synthetic evidence receive failed$"):
                    fixture.receive(receiver, self.archive, self.binding)
                self.assertEqual([c.args[0] for c in receiver.send_bytes.call_args_list],
                                 ([b"C"] if tag == b"R" else []) + [b"X"])
                self.assertFalse(self.archive.exists())

    def test_g5_late_validation_never_confirms_or_destroys_a_verified_pair(self):
        receiver = MagicMock()
        receiver.poll.return_value = True
        receiver.recv_bytes.side_effect = (self.packet(b"M", self.movie), self.packet(b"R", self.raw))
        read = azure_wpf.read_archive
        with patch.object(fixture, "monotonic", return_value=0) as clock:
            def validate(*args, **kwargs):
                receipt = read(*args, **kwargs)
                clock.return_value = fixture.TIMEOUT
                return receipt
            with patch.object(azure_wpf, "read_archive", side_effect=validate), self.assertRaises(fixture.FixtureError):
                fixture.receive(receiver, self.archive, self.binding)
        self.assertEqual([c.args[0] for c in receiver.send_bytes.call_args_list], [b"C", b"X"])
        self.assertEqual(read(self.archive, self.binding, self.pin, decode=False), self.receipt)

    def test_g5_a_blocked_final_reply_is_not_followed_by_a_contradictory_rejection(self):
        receiver = MagicMock()
        receiver.poll.return_value = True
        receiver.recv_bytes.side_effect = (self.packet(b"M", self.movie), self.packet(b"R", self.raw))
        with patch.object(fixture, "monotonic", return_value=0) as clock:
            def pause(data):
                if data == b"R":
                    clock.return_value = fixture.TIMEOUT
            receiver.send_bytes.side_effect = pause
            with self.assertRaises(fixture.FixtureError):
                fixture.receive(receiver, self.archive, self.binding)
        self.assertEqual([c.args[0] for c in receiver.send_bytes.call_args_list], [b"C", b"R"])
        self.assertEqual(azure_wpf.read_archive(self.archive, self.binding, self.pin, decode=False), self.receipt)

    def test_g5_missing_receipt_never_leaves_an_archive(self):
        guest = self.start_receiver(timeout=1)
        guest.send_bytes(self.packet(b"M", self.movie))
        self.assertEqual(self.read(guest, 1), b"C")
        self.assert_rejected(guest)
        self.assertFalse(self.archive.exists())

    def test_g5_late_collision_is_not_deleted_with_the_partial_upload(self):
        guest = self.start_receiver()
        guest.send_bytes(self.packet(b"M", self.movie))
        self.assertEqual(self.read(guest, 1), b"C")
        receipt = self.archive / "evidence.json"
        receipt.write_bytes(b"unrelated")
        guest.send_bytes(self.packet(b"R", self.raw))
        self.assertEqual(self.read(guest, 1), b"X")
        self.assertEqual(self.read(guest, 64), b"Incomplete archive cleanup failed")
        self.assertEqual(receipt.read_bytes(), b"unrelated")
        self.assertFalse((self.archive/"capture.mp4").exists())

    def test_g5_replaced_movie_is_preserved_and_can_never_complete_a_pair(self):
        guest = self.start_receiver()
        guest.send_bytes(self.packet(b"M", self.movie))
        self.assertEqual(self.read(guest, 1), b"C")
        movie = self.archive / "capture.mp4"
        movie.write_bytes(b"unrelated")
        guest.send_bytes(self.packet(b"R", self.raw))
        self.assertEqual(self.read(guest, 1), b"X")
        self.assertEqual(self.read(guest, 64), b"Incomplete archive cleanup failed")
        self.assertEqual(movie.read_bytes(), b"unrelated")
        self.assertFalse((self.archive/"evidence.json").exists())

    def test_g5_upload_does_not_send_missing_or_unapproved_evidence(self):
        context = get_context("spawn")
        guest, storage = context.Pipe(duplex=True)
        with guest, storage:
            (self.source / "evidence.json").unlink()
            with self.assertRaisesRegex(fixture.FixtureError, "^Synthetic evidence upload failed$"):
                fixture.upload(guest, self.source, self.binding, self.pin)
            self.assertFalse(storage.poll())
            (self.source / "evidence.json").write_bytes(self.raw)
            with self.assertRaisesRegex(fixture.FixtureError, "^Synthetic evidence upload failed$"):
                fixture.upload(guest, self.source, self.binding, "0" * 64)
            self.assertFalse(storage.poll())


if __name__ == "__main__":
    unittest.main()
