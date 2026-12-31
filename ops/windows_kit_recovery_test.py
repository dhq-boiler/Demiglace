"""Signed dispatch recovery using a synthetic server and the current user's DPAPI."""
from contextlib import ExitStack, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"runner"))
import windows_kit_runner as kit


class Recovery(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(kit,"preflight",return_value=None))
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        profile = patch.dict(os.environ, LOCALAPPDATA=directory.name)
        profile.start()
        self.addCleanup(profile.stop)
        self.client = Mock(server="https://test.invalid")
        self.state = dict(device=str(uuid4()))
        self.attempt = uuid4()
        self.file = kit.pending_path(self.state)
        self.data = dict(self.state, server=self.client.server, batch=str(uuid4()),
                         run=str(self.attempt), lease=str(uuid4()))
        self.file.write_bytes(kit.protect(json.dumps(self.data).encode()))
        self.client.sign.side_effect = lambda *args,command: command
        self.run_data = dict(id=str(self.attempt), deviceId=self.state["device"],
                             events=[{},{}], phase="executing")
        self.status = dict(batchId=self.data["batch"], state="active", run=self.run_data)
        self.finished = dict(self.status,run=dict(self.run_data,phase="finished",cleanup="released"))

    def recording_job(self):
        environment = dict(fixtureHash=kit.DIGEST, recording=True, buildHash="synthetic",
                           dpi=kit.ctypes.windll.user32.GetDpiForSystem())
        return dict(self.status, version=dict(recipe=dict(restore="ResetFixture / Original",environment=environment)))

    def test_no_request_before_durable_publication(self):
        self.file.unlink()
        with patch.object(kit.os,"fsync",side_effect=OSError()), self.assertRaises(OSError):
            kit.claim(kit.Lease(self.client,self.state),None)
        self.client.send.assert_not_called()
        self.assertFalse(self.file.exists())
        self.client.send.return_value = {"idle":True}
        kit.claim(kit.Lease(self.client,self.state),None)
        self.assertFalse(self.file.with_suffix(".writing").exists())
        self.assertFalse(self.file.exists())

    def test_failed_publication_after_claim_keeps_first_receipt(self):
        self.file.unlink()
        self.client.send.return_value = self.status
        lease = kit.Lease(self.client,self.state)
        with patch.object(Path,"replace",side_effect=OSError()), self.assertRaises(OSError):
            kit.claim(lease,None)
        receipt = json.loads(kit.protect(self.file.read_bytes(),True))
        self.assertTrue(receipt["claiming"])
        self.assertEqual(receipt["lease"],lease.lease)
        self.client.send.side_effect = [TimeoutError(),self.status,{},self.finished]
        with self.assertRaises(TimeoutError):
            kit.reconcile(self.client,self.state)
        self.assertTrue(self.file.exists())
        kit.reconcile(self.client,self.state)
        self.assertFalse(self.file.exists())
        self.assertEqual([c.args[1]["action"] for c in self.client.send.call_args_list],
                         ["claim","resolveClaim","resolveClaim","failed","released"])

    def test_wrong_continuation_is_not_released(self):
        self.file.unlink()
        self.client.send.side_effect = [TimeoutError(),self.status]
        with self.assertRaises(TimeoutError):
            kit.claim(kit.Lease(self.client,self.state),str(uuid4()))
        with self.assertRaises(ValueError):
            kit.reconcile(self.client,self.state)
        self.assertTrue(self.file.exists())
        self.assertEqual(self.client.send.call_count,2)

    def test_second_session_cannot_reconcile_an_active_claim(self):
        def other_session(*args,**kwargs):
            with self.assertRaises(OSError):
                kit.run_kit(self.client,self.state,0)
        self.file.unlink()
        with patch.object(kit,"run_once",side_effect=other_session):
            kit.run_kit(self.client,self.state,0)
            kit.run_kit(self.client,self.state,0)
        self.client.send.assert_not_called()

    def test_live_workspace_prevents_release(self):
        with kit.workspace(self.attempt):
            with self.assertRaises(RuntimeError):
                kit.reconcile(self.client,self.state)
        self.client.send.assert_not_called()
        self.assertTrue(self.file.exists())

    def test_lost_heartbeat_stops_playback_and_keeps_receipt_until_reconnected(self):
        lease = kit.Lease(self.client,self.state)
        lease.lease = self.data["lease"]
        job = self.recording_job()
        interrupted = []
        def capture(root, attempt, lease, lock, build, variant, *, diagnostics):
            self.assertFalse(diagnostics)
            lease.send("restored")
            try:
                kit.run_capture(lock, sys.executable, "import time; time.sleep(10)", attempt,
                                cwd=root, env=dict(os.environ), stop=lease.done, timeout=4)
            except kit.PlaybackStopped:
                interrupted.append(attempt)
                raise

        self.client.send.side_effect = [{}, TimeoutError("renewal"), TimeoutError("status")]
        with patch.object(kit, "record", side_effect=capture), self.assertRaisesRegex(TimeoutError, "status"):
            kit.execute(lease, job)
        self.assertTrue(lease.done.is_set())
        self.assertEqual(interrupted, [self.attempt])
        self.assertTrue(self.file.exists())
        self.assertEqual(list(kit.trial_base().iterdir()), [])
        self.client.send.side_effect = [self.status, {}, dict(self.finished,state="failed")]
        kit.reconcile(self.client,self.state)
        self.assertFalse(self.file.exists())
        self.assertEqual([c.args[1]["action"] for c in self.client.send.call_args_list],
                         ["restored","heartbeat","status","status","failed","released"])

    def test_open_recording_blocks_release_until_the_file_can_be_recovered(self):
        with ExitStack() as handles:
            with self.assertRaises(PermissionError):
                with kit.workspace(self.attempt) as (root, _):
                    handles.enter_context((root/"recording.tmp").open("xb"))
            with self.assertRaisesRegex(RuntimeError, "Trial cleanup pending"):
                kit.reconcile(self.client,self.state)
            self.assertTrue(self.file.exists())
            self.assertFalse(kit.cleared(self.attempt))
            self.client.send.assert_not_called()
        self.client.send.side_effect = [self.status, {}, dict(self.finished,state="failed")]
        kit.reconcile(self.client,self.state)
        self.assertTrue(kit.cleared(self.attempt))
        self.assertFalse(self.file.exists())
        self.assertEqual([c.args[1]["action"] for c in self.client.send.call_args_list],
                         ["status","failed","released"])

    def test_an_unconfirmed_tree_exit_blocks_release_until_recovery(self):
        from windows_kit_workspace import CleanupPending
        job = self.recording_job()
        held = dict(self.status,state="blocked",run=dict(self.run_data,phase="cleanup",cleanup="failed"))
        self.client.send.side_effect = [self.status,{},held,held,self.finished]
        with patch.object(kit,"record",side_effect=CleanupPending()), self.assertRaises(CleanupPending):
            kit.execute(kit.Lease(self.client,self.state),job)
        self.assertTrue(self.file.exists())
        self.assertFalse(kit.cleared(self.attempt))
        kit.reconcile(self.client,self.state)
        self.assertTrue(kit.cleared(self.attempt))
        self.assertFalse(self.file.exists())
        self.assertEqual([c.args[1]["action"] for c in self.client.send.call_args_list],
                         ["status","failed","cleanupFailed","status","released"])

    def test_cleanup_failure_and_lost_status_are_logged_separately_without_private_data(self):
        # BUG-54: an expected status timeout can hide the earlier file sharing violation.
        job = self.recording_job()
        log = StringIO()
        with ExitStack() as handles:
            def busy(root, *args, **kwargs):
                handles.enter_context((root/"private-clip.tmp").open("xb"))
                raise kit.PlaybackStopped()

            self.client.send.side_effect = [TimeoutError("private-endpoint")]
            with (patch.object(kit, "record", side_effect=busy), redirect_stderr(log),
                  self.assertRaisesRegex(TimeoutError, "private-endpoint")):
                kit.execute(kit.Lease(self.client,self.state), job)
            lines = log.getvalue().splitlines()
            self.assertEqual(len(lines), 2, lines)
            self.assertIn("remove", lines[0])
            self.assertIn("winerror=32", lines[0])
            self.assertIn("finish", lines[1])
            self.assertIn("TimeoutError", lines[1])
            for line in lines:
                self.assertIn(self.attempt.hex, line)
                for private in ("private-", str(kit.trial_base()), self.data["lease"], self.state["device"]):
                    self.assertNotIn(private, line)
            with self.assertRaisesRegex(RuntimeError, "Trial cleanup pending"):
                kit.run_kit(self.client, self.state, 0)
            self.assertTrue(self.file.exists())
            self.assertFalse(kit.cleared(self.attempt))
            self.assertEqual(self.client.send.call_count, 1)
        self.client.send.side_effect = [self.status, {}, dict(self.finished, state="failed")]
        kit.run_kit(self.client, self.state, 0)
        self.assertFalse(self.file.exists())
        self.assertTrue(kit.cleared(self.attempt))
        self.assertEqual([c.args[1]["action"] for c in self.client.send.call_args_list],
                         ["status","status","failed","released"])

    def test_a_release_reply_cannot_discard_the_receipt_while_the_marker_is_locked(self):
        log = StringIO()
        with ExitStack() as handles:
            def hold_marker(root, attempt, lease, lock, *args, **kwargs):
                handles.callback(os.close, os.dup(lock.fileno()))
                raise kit.PlaybackStopped()

            self.client.send.side_effect = [self.status, {}, self.finished, self.finished]
            with (patch.object(kit, "record", side_effect=hold_marker), redirect_stderr(log),
                  self.assertRaises(PermissionError)):
                kit.execute(kit.Lease(self.client, self.state), self.recording_job())
            self.assertIn("stage=marker PermissionError winerror=32", log.getvalue())
            self.assertTrue(self.file.exists())
            self.assertFalse((kit.trial_base()/self.attempt.hex).exists())
            with self.assertRaisesRegex(RuntimeError, "Trial cleanup pending"):
                kit.reconcile(self.client, self.state)
        kit.reconcile(self.client, self.state)
        self.assertFalse(self.file.exists())
        self.assertTrue(kit.cleared(self.attempt))
        self.assertEqual([c.args[1]["action"] for c in self.client.send.call_args_list],
                         ["status", "failed", "cleanupFailed", "status"])

    def test_unreadable_cleanup_state_stops_renewal_and_retains_the_receipt(self):
        lease = kit.Lease(self.client, self.state)
        held = dict(self.status, state="blocked", run=dict(self.run_data, phase="cleanup", cleanup="failed"))
        self.client.send.side_effect = [self.status, {}, held, held, self.finished]
        log = StringIO()
        try:
            with (patch.object(kit, "record", side_effect=kit.PlaybackStopped()),
                  patch.object(kit, "cleared", side_effect=PermissionError("private-path")),
                  redirect_stderr(log), self.assertRaises(kit.CleanupPending)):
                kit.execute(lease, self.recording_job())
            self.assertTrue(lease.done.is_set())
            self.assertFalse(lease.thread.is_alive())
        finally:
            lease.done.set()
        self.assertIn("stage=check PermissionError", log.getvalue())
        self.assertNotIn("private-path", log.getvalue())
        self.assertTrue(self.file.exists())
        kit.reconcile(self.client, self.state)
        self.assertFalse(self.file.exists())
        self.assertEqual([c.args[1]["action"] for c in self.client.send.call_args_list],
                         ["status", "failed", "cleanupFailed", "status", "released"])

    def test_command_line_does_not_dump_the_exception_chain_on_communication_loss(self):
        import kit_start
        root = kit.trial_base().parent
        (root/"server.txt").write_text(self.client.server)
        (root/"server.pem").write_bytes(b"synthetic")
        with (patch.object(kit_start, "ROOT", root), patch.object(sys, "argv", ["kit_start.py", "once"]),
              patch.object(kit_start, "registration", return_value=self.state),
              patch.object(kit_start, "Runner", return_value=self.client),
              patch.object(kit_start.win, "desktop_problem", return_value=None),
              patch.object(kit_start, "run_kit", side_effect=TimeoutError("private-endpoint")),
              self.assertRaises(SystemExit) as error):
            kit_start.main()
        self.assertNotIn("private-endpoint", str(error.exception))
        self.assertIn("TimeoutError", str(error.exception))
        self.assertTrue(error.exception.__suppress_context__)

    def test_wrong_endpoint_or_batch_preserves_receipt(self):
        self.client.server = "https://other.invalid"
        with self.assertRaises(ValueError):
            kit.reconcile(self.client,self.state)
        self.client.send.assert_not_called()
        self.client.server = self.data["server"]
        self.client.send.return_value = dict(self.status,batchId=str(uuid4()))
        with self.assertRaises(ValueError):
            kit.reconcile(self.client,self.state)
        self.assertEqual(self.client.send.call_count,1)
        self.assertTrue(self.file.exists())

    def test_interrupted_before_timeout(self):
        for state,action in (("active","failed"),("stopping","stopped")):
            with self.subTest(state=state):
                self.file.write_bytes(kit.protect(json.dumps(self.data).encode()))
                self.client.send.reset_mock()
                self.client.send.side_effect = [dict(self.status,state=state),{},self.finished]
                kit.reconcile(self.client,self.state)
                messages = [call.args[1] for call in self.client.send.call_args_list]
                self.assertEqual([(m["action"],m["sequence"]) for m in messages],
                                 [("status",0),(action,2),("released",3)])
                self.assertFalse(self.file.exists())

    def layout_receipt(self):
        expected = dict(sha256="a"*64, bytes=9912, durationMs=2240, stepMs=360)
        kit.persist(self.file, dict(self.data, layoutMovie=expected), replace=True)
        run = dict(self.run_data, phase="collecting")
        return dict(self.status, recordingStored=True, run=run,
                    recordingReceipt=dict(expected,run=run["id"]))

    def test_receipt_mismatch_never_confirms_or_releases_a_layout(self):
        valid = self.layout_receipt()
        for field,wrong in dict(bytes=True,stepMs=320,durationMs=2400,sha256="b"*64,
                                run=str(uuid4()),reason="interrupted").items():
            with self.subTest(field=field):
                self.client.send.reset_mock()
                changed = dict(valid["recordingReceipt"], **{field:wrong})
                self.client.send.side_effect = [valid,dict(valid,recordingReceipt=changed)]
                with self.assertRaises(kit.KitReceiptError):
                    kit.reconcile(self.client,self.state)
                self.assertTrue(self.file.exists())
                self.assertEqual([c.args[1]["action"] for c in self.client.send.call_args_list],
                                 ["status","status"])

    def test_collection_reply_loss_is_reconciled_without_a_second_confirmation(self):
        valid = self.layout_receipt()
        collected = dict(self.status,run=dict(self.run_data,phase="cleanup",collection="collected"))
        self.client.send.side_effect = [valid,valid,TimeoutError(),collected,self.finished]
        with self.assertRaises(TimeoutError):
            kit.reconcile(self.client,self.state)
        self.assertTrue(self.file.exists())
        kit.reconcile(self.client,self.state)
        self.assertFalse(self.file.exists())
        calls = [c.args[1] for c in self.client.send.call_args_list]
        self.assertEqual([c["action"] for c in calls],["status","status","collected","status","released"])
        self.assertEqual(calls[2]["recordingDigest"],valid["recordingReceipt"]["sha256"])

    def test_cancel_expiry_or_missing_movie_cannot_be_promoted_to_collected(self):
        for state,phase,stored,expected in [("stopping","collecting",True,["stopped"]),
                                           ("blocked","cleanup",True,[]),
                                           ("active","collecting",False,["failed"])]:
            with self.subTest(state=state):
                valid = self.layout_receipt()
                reply = dict(valid,state=state,recordingStored=stored,run=dict(valid["run"],phase=phase))
                self.client.send.reset_mock()
                self.client.send.side_effect = [reply]+[{}]*len(expected)+[self.finished]
                kit.reconcile(self.client,self.state)
                self.assertEqual([c.args[1]["action"] for c in self.client.send.call_args_list],
                                 ["status",*expected,"released"])
                self.assertFalse(self.file.exists())

    def test_wrong_trial_after_movie_confirmation_blocks_release(self):
        valid = self.layout_receipt()
        other = dict(valid, run=dict(self.run_data,id=str(uuid4()),phase="cleanup",collection="collected"))
        self.client.send.side_effect = [valid,valid,other]
        with self.assertRaises(ValueError):
            kit.reconcile(self.client,self.state)
        self.assertTrue(self.file.exists())
        self.assertEqual([c.args[1]["action"] for c in self.client.send.call_args_list],
                         ["status","status","collected"])

    def test_another_trials_release_cannot_clear_the_recovery_record(self):
        self.run_data["phase"] = "cleanup"
        for wrong in (dict(self.finished,batchId=str(uuid4())),
                      dict(self.finished,run=dict(self.finished["run"],id=str(uuid4()))),
                      dict(self.finished,run=dict(self.finished["run"],deviceId=str(uuid4())))):
            with self.subTest(reply=wrong):
                self.file.write_bytes(kit.protect(json.dumps(self.data).encode()))
                self.client.send.side_effect = [self.status,wrong]
                with self.assertRaises(ValueError):
                    kit.reconcile(self.client,self.state)
                self.assertTrue(self.file.exists())

    def test_lost_release_response_does_not_duplicate_events(self):
        self.run_data["phase"] = "cleanup"
        self.client.send.side_effect = [self.status,TimeoutError(),self.finished]
        with self.assertRaises(TimeoutError):
            kit.reconcile(self.client,self.state)
        self.assertTrue(self.file.exists())
        kit.reconcile(self.client,self.state)
        self.assertFalse(self.file.exists())
        self.assertEqual([c.args[1]["action"] for c in self.client.send.call_args_list],
                         ["status","released","status"])


if __name__=="__main__":
    unittest.main()
