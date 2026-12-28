"""Signed dispatch recovery using a synthetic server and the current user's DPAPI."""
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
        self.enterContext(patch.object(kit,"preflight"))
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
