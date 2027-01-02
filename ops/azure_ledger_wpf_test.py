"""A local WPF capture and monitor handoff within one synthetic DG52 trial."""
from contextlib import contextmanager, ExitStack
from functools import partial
from hashlib import sha256
import json
import multiprocessing as mp
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
import unittest
from unittest.mock import patch
from uuid import uuid4

from azure_isolation import FIXTURE_PREFIX
from azure_isolation_policy import timestamp
from azure_isolation_sample import sample
from azure_ledger import EMPTY_MS, LEASE_MS, Hold, Ledger, Trial
import azure_ledger_drill as admission
from azure_ledger_drill import actor, call, choose_owner, controller_handoff, denied, finish, lose_worker
from azure_ledger_test import interrupt_controller
from azure_observer import staging_id
from azure_standby import ticks
import azure_ledger_watch as watch
import azure_windows as windows
import azure_wpf as wpf


def interrupt_during_upload(ledger, role, *args, movie, **kwargs):
    if role == "primary":
        wpf.require(mp.parent_process() is not None, "Only the spawned monitor can be interrupted")

        def interrupt():
            if movie.wait(65):
                os._exit(87)

        Thread(target=interrupt, daemon=True).start()
    watch.run_role(ledger, role, *args, **kwargs)


def hold_second_object(channel, archive, *args, movie, exited, **kwargs):
    save = wpf.write_once

    def save_first(path, data):
        save(path, data)
        if path == archive / "capture.mp4":
            movie.set()
            wpf.require(exited.wait(5) and not (archive / "evidence.json").exists(),
                        "The primary must exit between the two creates")

    with patch.object(wpf, "write_once", save_first):
        windows.collector(channel, archive, *args, **kwargs)


def stage_until_removal(ledger, out, ready, report):
    until = monotonic() + watch.TIMEOUT
    with report:
        with TemporaryDirectory(dir=ledger.file.parent, prefix="guest-") as scratch:
            vm = Path(scratch)
            original = staging_id(vm)
            shutil.copytree(out, vm / "out", symlinks=True)
            wpf.require(windows.identity(wpf.identify(vm / "out")) == ledger.trial.kit_digest, "Staging mismatch")
            report.send(("armed", vm))
            watch.wait_for(ledger, until, lambda s: s.submitted is not None)
            ready.set()
            confirmed = watch.wait_for(ledger, until, lambda s: s.done >= 1)
            wpf.require(staging_id(vm) == original, "Guest staging changed")
        report.send(("removed", (confirmed.receipt, windows.now(), ledger.state().now)))


@unittest.skipUnless(os.name == "nt", "The synthetic WPF fixture requires Windows")
class SharedRecordingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = cls.enterClassContext(TemporaryDirectory(prefix="dg52-publish-"))
        cls.out, cls.kit = wpf.build(Path(folder), self_contained=True)

    def setUp(self):
        self.ctx = mp.get_context("spawn")
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="dg52-ledger-film-")))
        self.plan, self.snapshot = sample(with_arm=True, attempt=FIXTURE_PREFIX + uuid4().hex[-12:], kit=self.kit)
        self.binding = dict(provider="azure", attempt=self.plan["attempt"], kit=self.kit,
                            **{k: str(uuid4()) for k in ("project", "run", "quote", "refresh")})
        self.archive = self.root / "recording"

    @contextmanager
    def guest_roles(self, vm, ready, withholding, lost, gate=None, *, collector=windows.collector):
        ctx = self.ctx
        abort = ctx.Event()
        released, signal = ctx.Pipe(duplex=False)
        writer, reader = ctx.Pipe()
        incoming, outgoing = ctx.Pipe(duplex=False)
        children = []
        with ExitStack() as stack:
            for port in (released, signal, writer, reader, incoming, outgoing):
                stack.enter_context(port)
            try:
                for function, args, extra in (
                        (windows.preparer, (ready, vm, self.binding, abort, signal), {}),
                        (windows.guest, (released, vm, self.binding, withholding, abort, writer),
                         {"gate": gate}),
                        (collector, (reader, self.archive, self.binding, withholding, lost, outgoing),
                         {"before_delivery": gate is not None})):
                    child = ctx.Process(target=function, args=args, kwargs=extra)
                    child.start()
                    children.append(child)
                for port in (released, signal, writer, reader, outgoing):
                    port.close()
                yield incoming
            finally:
                abort.set()
                if gate:
                    gate[1].set()
                for child in children:
                    child.join(20)
                    if child.is_alive():
                        child.kill()
                        child.join(5)
                self.assertTrue(all(child.exitcode == 0 for child in children))

    def capture(self, vm, withholding, lost):
        ready, staged, resume = (self.ctx.Event() for _ in range(3))
        ready.set()
        with self.guest_roles(vm, ready, withholding, lost, (staged, resume)) as incoming:
            self.assertTrue(staged.wait(45))
            self.assertFalse(self.archive.exists())
            self.assertTrue((vm / "staged/capture.mp4").is_file())
            old = call(self.primary, "propose", 1)
            owner, epoch = choose_owner(self.ledger, self.primary, self.backup, self.reaper, old,
                                        "delayed-command")
            claimed = windows.now()
            self.assertIs(owner, self.backup)
            self.assertEqual(epoch, 2)
            self.assertIsNone(self.ledger.state().proposal)
            self.assertFalse(self.archive.exists())
            resume.set()
            digest, protected, state, receipt = windows.notice(incoming, self.binding)
            self.assertEqual(state, "withheld" if withholding else "stored")
            args = self.binding["attempt"], windows.identity(self.kit), receipt
            denied(self.primary, "fenced", "record", 1, *args)
            call(owner, "record", epoch, *args)
            return old, claimed, digest, protected

    def exercise(self, *, withholding=False, lost=None, lose_reaper=False):
        trial = Trial.from_snapshot(self.plan, self.snapshot, timestamp(self.snapshot["finishedAt"]))
        self.ledger = Ledger.create(self.root, trial)
        self.fleet = self.enterContext(actor(self.ctx, self.ledger, "inventory"))
        self.primary = self.enterContext(actor(self.ctx, self.ledger, "primary"))
        self.backup = self.enterContext(actor(self.ctx, self.ledger, "standby"))
        self.reaper = self.enterContext(actor(self.ctx, self.ledger, "reaper", self.fleet, crash=lose_reaper))
        self.enterContext(controller_handoff(self.ctx, self.ledger))
        launch = windows.now()
        with TemporaryDirectory(dir=self.root, prefix="guest-") as scratch:
            vm = Path(scratch)
            identity = staging_id(vm)
            shutil.copytree(self.out, vm / "out", symlinks=True)
            self.assertEqual(wpf.identify(vm / "out"), self.kit)
            old, claimed, digest, protected = self.capture(vm, withholding, lost)
            self.assertEqual(identity, staging_id(vm))
            if digest:
                wpf.read_archive(self.archive, self.binding, digest, decode=False)
            denied(self.reaper, "fenced", "delete", old)
            command = call(self.backup, "propose", 2)
            self.assertEqual(command.target, old.target)
            self.assertEqual(command.target.name, "vm")
            if lose_reaper:
                lose_worker(self.ledger, self.reaper, command)
                self.assertEqual(self.ledger.state().done, 0)
                self.assertTrue(self.ledger.trial.matches(call(self.fleet, "inventory"), 1))
            else:
                call(self.reaper, "delete", command)
                self.assertEqual(self.ledger.state().done, 1)
            self.assertEqual(staging_id(vm), identity)
        removed = windows.now()
        self.assertFalse(vm.exists())
        if lose_reaper:
            self.reaper = self.enterContext(actor(self.ctx, self.ledger, "reaper", self.fleet))
            denied(self.backup, "lookup-only", "propose", 2)
            denied(self.reaper, "lookup-only", "delete", command)
            call(self.reaper, "lookup")
            self.assertEqual(self.ledger.state().done, 1)
        self.ledger.advance(1000)
        calls, _ = finish(self.ledger, self.backup, 2, self.reaper, self.fleet, old)
        self.assertEqual(calls, 9)
        final = self.ledger.state()
        self.assertEqual(final.done, 9)
        self.assertEqual(final.closed - final.first, 30000)
        self.assertLess(final.closed, self.ledger.trial.deadline)
        observed = wpf.read_file(self.root / "windows.json", windows.LIMIT)
        self.assertEqual(final.receipt, sha256(observed).hexdigest())
        evidence = json.loads(observed, object_pairs_hook=wpf.unique)
        self.assertEqual(observed, wpf.encode(evidence))
        self.assertIs(evidence["simulationOnly"], True)
        self.assertEqual(evidence["liveAcceptance"], "unverified")
        self.assertEqual(evidence["evidenceSha256"], digest)
        capture = evidence["capture"]
        windows.check_capture(self.binding, capture, before_delivery=True)
        sequence = (launch, capture["startAt"], capture["capturedAt"], claimed,
                    capture["transferAt"], evidence["checkedAt"], protected or removed, removed)
        self.assertEqual(list(map(ticks, sequence)), sorted(map(ticks, sequence)))
        if withholding:
            self.assertIsNone(protected)
            self.assertIsNone(digest)
            self.assertEqual(evidence["responses"], [])
            self.assertFalse(self.archive.exists())
            return
        self.assertEqual(evidence["responses"], windows.ACKNOWLEDGMENTS[lost])
        self.assertIsNotNone(protected)
        result = wpf.read_archive(self.archive, self.binding, digest, decode=True)
        self.assertEqual(result["fault"], wpf.EXPECTED_FAULT)
        self.assertEqual(result["movie"]["frames"], 8)
        windows.check_duration(capture, result["movie"]["durationMs"])

    def test_g2_disconnect_then_transfer_and_play_after_recovery(self):
        self.exercise()

    def test_g3_autonomous_lease_expiry_preserves_the_same_movie_when_both_replies_are_lost(self):
        self.autonomous_handoff(lose_primary=False)

    def test_g3_primary_exits_after_pinning_the_movie_before_the_first_delete(self):
        self.autonomous_handoff(lose_primary=True)

    def test_g3_abrupt_controller_exit_after_send_keeps_recording_and_standby_recovery(self):
        scratch = self.enterContext(TemporaryDirectory())
        hit = self.ctx.Event()
        request = partial(interrupt_controller, stage="after", scratch=scratch, hit=hit)
        with (self.autonomous_recording() as (ledger, recording),
              patch.object(admission, "control_pc", request),
              self.assertRaisesRegex(Hold, "^controller-failed$")):
            watch.run(ledger, interrupted=True, recording=recording)
        self.assertTrue(hit.is_set())
        self.assertFalse(any(Path(scratch).iterdir()))
        final = ledger.state()
        self.assertEqual((final.epoch, final.done, final.serial), (2, 9, 10))
        self.assertIsNone(final.pending)
        self.assertGreaterEqual(final.changed - final.submitted, LEASE_MS)
        self.assertGreaterEqual(final.observations[1].issued - final.first, EMPTY_MS)
        self.assertLess(final.closed, ledger.trial.deadline)
        with self.assertRaisesRegex(Hold, "^dispatch$"):
            ledger.submit(ledger.trial.scope)

    def test_g3_unplanned_exit_between_uploads_preserves_the_original_receipt_and_fails_the_trial(self):
        movie, exited = self.ctx.Event(), self.ctx.Event()
        collect = partial(hold_second_object, movie=movie, exited=exited)
        interrupt = partial(interrupt_during_upload, movie=movie)
        observe = watch.finish_primary

        def confirm_exit(ledger, port, child, *args):
            try:
                return observe(ledger, port, child, *args)
            finally:
                child.join(3)
                if child.exitcode == 87 and movie.is_set():
                    exited.set()

        with (self.autonomous_recording(collector=collect) as (ledger, recording),
              patch.object(watch, "run_role", interrupt), patch.object(watch, "finish_primary", confirm_exit),
              self.assertRaisesRegex(Hold, "^primary-failed$")):
            watch.run(ledger, interrupted=False, recording=recording)
        self.assertTrue(exited.is_set())
        final = ledger.state()
        self.assertEqual((final.epoch, final.done, final.serial), (2, 9, 9))
        self.assertGreaterEqual(final.changed - final.submitted, LEASE_MS)
        self.assertGreaterEqual(final.observations[1].issued - final.first, EMPTY_MS)
        self.assertLess(final.closed, ledger.trial.deadline)

    @contextmanager
    def autonomous_recording(self, *, collector=windows.collector):
        trial = Trial.from_snapshot(self.plan, self.snapshot, realtime=True)
        ledger = Ledger.create(self.root, trial)
        ready = self.ctx.Event()
        updates, report = self.ctx.Pipe(duplex=False)
        with updates, report, ExitStack() as guard:
            host = self.ctx.Process(target=stage_until_removal, args=(ledger, self.out, ready, report))
            host.start()
            guard.callback(watch.stop, host)
            report.close()
            vm = watch.receive(updates, monotonic() + 20, "armed")
            self.assertEqual(vm.parent, self.root)
            self.assertFalse(ready.is_set())
            with self.guest_roles(vm, ready, False, "movie", collector=collector) as incoming:
                yield ledger, (self.binding, incoming)
            receipt, removed, removed_ms = watch.receive(updates, monotonic() + 5, "removed")
            host.join(5)
            self.assertEqual(host.exitcode, 0)
        self.assertFalse(vm.exists())
        final = ledger.state()
        self.assertEqual(final.reaper, trial.reaper)
        self.check_recording(final, receipt, removed, removed_ms)

    def autonomous_handoff(self, *, lose_primary):
        with self.autonomous_recording() as (ledger, recording):
            final, recovery = watch.run(ledger, interrupted=True, read_loss=not lose_primary,
                                        lose_primary=lose_primary, recording=recording)
        trial = ledger.trial
        self.assertEqual(recovery.stale, trial.order(trial.primary, 1, 0, 1).operation)
        self.assertIsNotNone(recovery.lost)
        if lose_primary:
            self.assertLessEqual(final.submitted, recovery.primary_exit_at)
            self.assertLess(recovery.primary_exit_at, final.previous_expiry)
        else:
            self.assertIsNone(recovery.primary_exit_at)
        self.assertEqual((recovery.cancelled, recovery.unconfirmed, recovery.reset_scans),
                         (0, 0, 0) if lose_primary else (2, 3, 2))

    def check_recording(self, final, receipt, removed, removed_ms):
        self.assertLessEqual(final.changed, removed_ms)
        self.assertLess(removed_ms, final.observations[0].issued)
        self.assertEqual(receipt, final.receipt)
        raw = wpf.read_file(self.root / "windows.json", windows.LIMIT)
        self.assertEqual(sha256(raw).hexdigest(), final.receipt)
        record = json.loads(raw, object_pairs_hook=wpf.unique)
        self.assertEqual(raw, wpf.encode(record))
        self.assertIs(record["simulationOnly"], True)
        self.assertEqual(record["liveAcceptance"], "unverified")
        self.assertEqual(record["responses"], windows.ACKNOWLEDGMENTS["movie"])
        windows.check_capture(self.binding, record["capture"])
        self.assertLessEqual(ticks(record["capture"]["capturedAt"]), ticks(record["checkedAt"]))
        self.assertLess(ticks(record["checkedAt"]), ticks(removed))
        verified = wpf.read_archive(self.archive, self.binding, record["evidenceSha256"], decode=True)
        self.assertEqual(verified["fault"], wpf.EXPECTED_FAULT)
        self.assertEqual(verified["movie"]["frames"], 8)
        windows.check_duration(record["capture"], verified["movie"]["durationMs"])

    def test_g3_live_previous_owner_and_lost_upload_acknowledgement(self):
        self.exercise(lost="movie")

    def test_g3_receipt_survives_reaper_loss_and_vm_disappearance(self):
        self.exercise(lose_reaper=True)

    def test_g5_unreceived_movie_does_not_hold_the_vm(self):
        self.exercise(withholding=True)


if __name__ == "__main__":
    unittest.main()
