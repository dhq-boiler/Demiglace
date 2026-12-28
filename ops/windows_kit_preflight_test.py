"""Windows Kit preflight with a disposable local profile and synthetic payloads."""
from hashlib import sha256
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"runner"))
import windows_kit_receive as package
import windows_kit_runner as kit


class NativeDiagnostics(unittest.TestCase):
    def setUp(self):
        from windows_kit_interactive_test import require_native_test
        self.check = require_native_test
        self.enterContext(patch.dict(os.environ,clear=True,DG_KIT_BOOTSTRAP="1",DG_KIT_TRANSPORT="native",
                                     DG_KIT_NATIVE_DIAGNOSTICS="1",DG_KIT_DISTRIBUTION="test"))
        self.desktop = self.enterContext(patch("windows_kit_interactive_test.require_desktop"))

    def test_external_signing_profiles_remote_transports_and_other_modes_are_excluded(self):
        cases = [("DG_KIT_BOOTSTRAP","0"),("DG_KIT_TRANSPORT","ssh"),("DG_KIT_TRANSPORT","wsl"),
                 ("DG_KIT_DISTRIBUTION",""),("DG_KIT_TRUST","mock"),("DG_KIT_RELEASE","mock")]
        cases.extend((key,"1") for key in ("DG_INSTALL_ONLY","DG_KIT_LOCKED","DG_KIT_DISCONNECT",
            "DG_KIT_INTERRUPT","DG_KIT_PREFLIGHT_ONLY","DG_KIT_DIAGNOSTICS_ONLY","DG_KIT_CLAIM_LOSS"))
        for key,value in cases:
            with self.subTest(key=key,value=value),patch.dict(os.environ,{key:value}),self.assertRaises(ValueError):
                self.check()
        self.desktop.assert_not_called()

    def test_unavailable_session_stops_before_installation(self):
        self.desktop.side_effect = RuntimeError("No desktop")
        with self.assertRaisesRegex(RuntimeError,"No desktop"):
            self.check()


class Preflight(unittest.TestCase):
    def test_bundled_tools_ignore_inherited_runtime_and_profiler_configuration(self):
        hooks = dict(DOTNET_STARTUP_HOOKS="ignore",CORECLR_ENABLE_PROFILING="1",DOTNET_ROOT="outside",
                     PYTHONPATH="outside",PATH="outside",DG_KIT_VARIANT="Exit")
        with patch.dict(os.environ,hooks):
            env = kit.capture_environment(self.archive.parent)
        self.assertEqual(env["DOTNET_ROOT"],str(self.archive.parent/"dotnet"))
        self.assertNotIn("outside",env["PATH"].split(os.pathsep))
        self.assertFalse({"DOTNET_STARTUP_HOOKS","CORECLR_ENABLE_PROFILING","PYTHONPATH","DG_KIT_VARIANT"} & env.keys())

    def setUp(self):
        profile = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(profile)))
        self.state = dict(device=str(uuid4()))
        self.archive = profile/"kit.zip"
        self.enterContext(patch.object(kit,"DIAGNOSTICS",profile/"kit-diagnostics"))
        self.archive.write_bytes(b"abc")
        self.enterContext(patch.object(kit, "ARCHIVE", self.archive))
        self.enterContext(patch.object(kit, "SIZE", 3))
        self.enterContext(patch.object(kit, "DIGEST", sha256(b"abc").hexdigest()))
        self.free = self.enterContext(patch.object(kit, "available_bytes", return_value=kit.REPLAY_BYTES))

    def test_quota_is_for_current_user_and_includes_extracted_files_and_all_frames(self):
        self.assertEqual(kit.CAPTURE_BYTES, 5_554_831_360)
        self.assertEqual(kit.REPLAY_BYTES, 6_075_938_151)
        kit.preflight(verify=True)
        self.free.assert_called_once_with(kit.trial_base())
        self.free.return_value -= 1
        with self.assertRaisesRegex(kit.KitPreflightError, "必要 .* MiB、空き .* MiB"):
            kit.preflight()

    def test_unreadable_quota_never_dispatches_or_persists_a_claim(self):
        self.free.side_effect = PermissionError("private path")
        lease = Mock(state=self.state)
        with self.assertRaisesRegex(kit.KitPreflightError, "確認できません") as error:
            kit.claim(lease, None)
        self.assertNotIn("private", str(error.exception))
        lease.send.assert_not_called()
        self.assertFalse(kit.pending_path(self.state).exists())

    def test_diagnostics_need_their_own_staging_space_before_claim_and_replay(self):
        kit.DIAGNOSTICS.mkdir()
        lease = Mock(state=self.state, lease=str(uuid4()), client=Mock(server="https://test.invalid"))
        lease.done.is_set.return_value = False
        with patch.object(kit,"diagnostic_files"):
            self.free.return_value = kit.REPLAY_BYTES + kit.MIB - 1
            with self.assertRaisesRegex(kit.KitPreflightError,"空き容量"):
                kit.claim(lease,None)
            lease.send.assert_not_called()
            self.assertFalse(kit.pending_path(self.state).exists())
            self.free.return_value += 1
            lease.send.return_value = {"idle":True}
            kit.claim(lease,None)
            lease.send.assert_called_once_with("claim",continueBatch=None,windowsKit=True,
                                               supportsVariants=True,kitSymbols=kit.guest_fixture.SYMBOLS)
            self.free.return_value -= 1
            with kit.workspace() as (root,lock), patch.object(kit,"receive") as copy:
                with self.assertRaisesRegex(kit.KitPreflightError,"空き容量"):
                    kit.record(root,uuid4(),lease,lock,"unused","Fixed",diagnostics=True)
                copy.assert_not_called()

    def test_incomplete_diagnostics_never_fall_back_to_a_legacy_claim(self):
        kit.DIAGNOSTICS.mkdir()
        lease = Mock(state=self.state)
        for filename in ("Fixture.zip","Fixture.pdb","wrong"):
            (kit.DIAGNOSTICS/filename).write_bytes(b"tampered")
            with self.assertRaisesRegex(kit.KitPreflightError,"シンボル"):
                kit.claim(lease,None)
        lease.send.assert_not_called()
        self.assertFalse(kit.pending_path(self.state).exists())

    def test_every_poll_including_continuations_checks_space_again(self):
        lease = Mock(state=self.state, lease=str(uuid4()), client=Mock(server="https://test.invalid"))
        lease.send.return_value = dict(idle=True)
        self.assertEqual(kit.claim(lease, None), dict(idle=True))
        self.free.return_value = 1 << 30
        for batch in (None, str(uuid4())):
            with self.assertRaises(kit.KitPreflightError):
                kit.claim(lease, batch)
        self.assertEqual(lease.send.call_count, 1)
        self.assertFalse(kit.pending_path(self.state).exists())

    def test_missing_truncated_or_substituted_archive_never_starts_polling(self):
        with patch.object(kit,"run_once") as poll:
            for value in (None, b"ab", b"xyz"):
                with self.subTest(value=value):
                    self.archive.unlink(missing_ok=True)
                    if value is not None:
                        self.archive.write_bytes(value)
                    with self.assertRaisesRegex(kit.KitPreflightError, "照合"):
                        kit.run_kit(Mock(), self.state, 0)
            poll.assert_not_called()

    def test_low_quota_does_not_block_reconciliation_of_previous_run(self):
        self.free.return_value = 0
        with patch.object(kit,"reconcile",return_value=None) as recover, patch.object(kit,"run_once") as poll:
            with self.assertRaises(kit.KitPreflightError):
                kit.run_kit(Mock(), self.state, 0)
            recover.assert_called_once()
            poll.assert_not_called()

    def test_capacity_lost_after_claim_does_not_copy_archive_and_retains_unconfirmed_receipt(self):
        self.free.return_value = kit.REPLAY_BYTES - 1
        receipt = kit.pending_path(self.state)
        receipt.write_bytes(b"pending")
        lease = Mock(state=self.state)
        lease.finish.side_effect = TimeoutError()
        lease.done.is_set.return_value = False
        job = dict(run=dict(id=str(uuid4())), version=dict(recipe=dict(restore="ResetFixture / Original", environment=dict(
            fixtureHash=kit.DIGEST, buildHash="0"*64, recording=True, dpi=kit.ctypes.windll.user32.GetDpiForSystem()))))
        with patch.object(kit,"receive") as copy, self.assertRaises(TimeoutError):
            kit.execute(lease, job)
        copy.assert_not_called()
        lease.finish.assert_called_once_with(True)
        self.assertEqual(receipt.read_bytes(), b"pending")
        self.assertEqual(list(kit.trial_base().iterdir()), [])

    def test_only_exact_kit_restore_variants_can_reach_the_recorder(self):
        for restore in (None, "", "Fixed", "ResetFixture / fixed", "ResetFixture / Exit "):
            with self.subTest(restore=restore), patch.object(kit,"workspace") as workspace:
                run = str(uuid4())
                lease = Mock(state=self.state)
                kit.pending_path(self.state).write_bytes(b"pending")
                batch = str(uuid4())
                lease.finish.return_value = dict(batchId=batch,state="failed",
                    run=dict(id=run,deviceId=self.state["device"],phase="finished",cleanup="released"))
                job = dict(batchId=batch,run=dict(id=run),version=dict(recipe=dict(restore=restore)))
                with self.assertRaisesRegex(kit.KitPreflightError, "録画サンプル"):
                    kit.execute(lease, job)
                workspace.assert_not_called()
                lease.finish.assert_called_once_with(True)
                self.assertFalse(kit.pending_path(self.state).exists())

    def test_stop_during_copy_or_extraction_never_touches_the_desktop(self):
        from zipfile import ZipFile
        with (patch.object(kit,"require_desktop") as desktop, patch.object(kit,"run_capture") as capture):
            lease = Mock()
            lease.done.is_set.side_effect = [False, True]
            with kit.workspace() as (root, lock), self.assertRaises(kit.PlaybackStopped):
                kit.record(root, uuid4(), lease, lock, "unused", "Original")
            with ZipFile(self.archive,"w") as package_file:
                package_file.writestr("sample",b"abc")
                package_file.writestr("SHA256SUMS",kit.DIGEST+"  sample\n")
            lease.done.is_set.side_effect = [False, False, True]
            with (patch.object(package,"SIZE",self.archive.stat().st_size),
                  patch.object(package,"DIGEST",sha256(self.archive.read_bytes()).hexdigest()),
                  kit.workspace() as (root, lock), self.assertRaises(kit.PlaybackStopped)):
                kit.record(root, uuid4(), lease, lock, "unused", "Original")
        desktop.assert_not_called()
        capture.assert_not_called()
        lease.send.assert_not_called()
        self.assertEqual(list(kit.trial_base().iterdir()), [])

    def test_matching_build_and_exact_capacity_reach_the_recorder(self):
        def unpack(archive, root, *, check):
            check()
            subject = root/"experiments/replay-poc/Fixture/bin/Release/net10.0-windows/publish"
            subject.mkdir(parents=True)
            (subject/"Fixture.dll").write_bytes(b"sample")
        def capture(*args, cwd, **kwargs):
            self.assertFalse((cwd/"kit.zip").exists())
            (cwd/"steps.json").write_text("{}")
            (cwd/"capture.mp4").write_bytes(b"synthetic")
        lease = Mock()
        lease.done.is_set.return_value = False
        self.free.side_effect = [kit.REPLAY_BYTES, kit.CAPTURE_BYTES]
        expected = sha256(b"sample").hexdigest()
        with (kit.workspace() as (root, lock), patch.object(package,"SIZE",3),
              patch.object(package,"DIGEST",kit.DIGEST), patch.object(kit,"extract",side_effect=unpack),
              patch.object(kit,"require_desktop"), patch.object(kit,"run_capture",side_effect=capture) as child):
            self.assertEqual(kit.record(root, uuid4(), lease, lock, expected, "Fixed"),
                             ({}, b"synthetic", {"Fixture.dll": expected}))
        lease.send.assert_called_once_with("restored")
        child.assert_called_once()
        self.assertEqual(child.call_args.kwargs["env"]["DG_KIT_VARIANT"], "Fixed")


class VaultReceipts(unittest.TestCase):
    def test_only_the_same_run_device_batch_and_movie_confirm_collection(self):
        lease = Mock(state=dict(device=str(uuid4())), run=str(uuid4()))
        batch = str(uuid4())
        digest = sha256(b"sample").hexdigest()
        movie = dict(durationMs=900, stepMs=0)
        receipt = dict(run=lease.run, sha256=digest, bytes=6, **movie)
        run = dict(id=lease.run, deviceId=lease.state["device"], phase="collecting")
        status = dict(state="active", batchId=batch, recordingStored=True, recordingReceipt=receipt, run=run)
        lease.send.return_value = status
        kit.verify_vault(lease, batch, movie, digest, 6)
        lease.send.assert_called_once_with("status", windowsKit=True)
        mismatches = [
            dict(recordingStored=False), dict(recordingStored=1), dict(state="stopping"),
            dict(batchId=str(uuid4())), dict(run=None), dict(run=dict(run, id=str(uuid4()))),
            dict(run=dict(run, deviceId=str(uuid4()))), dict(run=dict(run, phase="cleanup")),
            dict(recordingReceipt=None), dict(recordingReceipt={}),
        ]
        for key, value in (("run",str(uuid4())),("bytes",5),("sha256","0"*64),("durationMs",899),
                           ("stepMs",1),("stepMs",False),("bytes",6.0),("reason","interrupted")):
            mismatches.append(dict(recordingReceipt={**receipt,key:value}))
        for change in mismatches:
            with self.subTest(change=change), self.assertRaises(kit.KitReceiptError):
                lease.send.return_value = {**status, **change}
                kit.verify_vault(lease, batch, movie, digest, 6)
        partial = dict(movie,reason="interrupted")
        for reason in (None,"gap","limit"):
            lease.send.return_value = dict(status,recordingReceipt=dict(receipt,reason=reason))
            with self.subTest(reason=reason), self.assertRaises(kit.KitReceiptError):
                kit.verify_vault(lease, batch, partial, digest, 6)
        lease.send.return_value = dict(status,recordingReceipt=dict(receipt,reason="interrupted"))
        kit.verify_vault(lease, batch, partial, digest, 6)


if __name__ == "__main__":
    unittest.main()
