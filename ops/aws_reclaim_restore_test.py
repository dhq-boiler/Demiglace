"""Rewind local state only. The mTLS witness and its history remain independent."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import shutil
import unittest
from unittest.mock import patch

from aws_reclaim import dispatch_once, inventory
from aws_reclaim_test import ReclaimFixture
from aws_reclaim_witness import ReclaimWitness, WitnessPair, head, provision
from dispatch_witness import initialize, lookup
from handoff_transport_test import certificate


class RestoreTest(ReclaimFixture):
    def copy_before_send(self):
        copy = Path(self.enterContext(TemporaryDirectory()))/"restored"
        return shutil.copytree(self.folder, copy)

    def test_rewind_before_vm_and_disk_after_lost_response(self):
        self.send.side_effect = TimeoutError
        for gone, action in [(False, "Terminate"), (True, "DeleteDisk")]:
            self.decide(gone)
            before = self.copy_before_send()
            self.resources(gone=gone)
            self.assertEqual(self.dispatch(), "reconcile")
            self.assertTrue((self.folder/(action+".intent")).is_file())
            self.assertEqual(lookup(self.server/"history.db"), head(self.lease, action))
            self.folder = before
            self.assertFalse((before/(action+".intent")).exists())
            self.witness = self.connect()
            self.decide(gone)
            self.resources(gone=gone)
            self.assertEqual(self.dispatch(), "reconcile")
        self.assertEqual([c.args[2] for c in self.send.call_args_list], ["terminate_instances","delete_volume"])

    def test_two_restored_copies_only_one_send(self):
        self.decide()
        folders = [self.copy_before_send(), self.copy_before_send()]
        self.resources()
        observed = inventory(self.lease, self.refresh(), float("inf"), verify_bindings=True)
        self.send.side_effect = TimeoutError
        barrier = Barrier(2)
        def dispatch(folder):
            barrier.wait(timeout=5)
            return dispatch_once(folder, self.lease, self.refresh, self.send,
                                 witness=self.witness, creation_settled=True)
        with patch("aws_reclaim.inventory", return_value=observed), ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(pool.map(dispatch, folders)), ["reconcile","reconcile"])
        self.send.assert_called_once()
        self.assertEqual(sum((folder/"Terminate.intent").exists() for folder in folders), 1)

    def test_lost_external_receipt_never_sends(self):
        self.decide()
        original = self.witness.first.request
        def lost(packet=None):
            result = original(packet)
            if packet:
                self.assertEqual(result, head(self.lease, "Terminate"))
                raise TimeoutError
            return result
        self.resources()
        with patch.object(self.witness.first, "request", lost):
            self.assertEqual(self.dispatch(), "reconcile")
        self.assertFalse((self.folder/"Terminate.intent").exists())
        self.assertEqual(lookup(self.server/"history.db"), head(self.lease, "Terminate"))
        self.resources()
        self.assertEqual(self.dispatch(), "reconcile")
        self.send.assert_not_called()

    def test_wrong_lease_or_unprovisioned_witness(self):
        self.assertFalse(self.witness.claim(dict(self.lease, account="000000000000"), "Terminate"))
        self.assertFalse(self.witness.claim(dict(self.lease, rootDiskId="vol-aaaaaaaa"), "DeleteDisk"))
        with self.assertRaises(FileExistsError):
            provision(self.server, self.lease)
        database = self.server/"history.db"
        database.unlink()
        self.decide()
        self.resources()
        self.assertEqual(self.dispatch(), "reconcile")
        self.assertFalse(database.exists())
        initialize(database)
        self.resources()
        self.assertEqual(self.dispatch(), "reconcile")
        self.send.assert_not_called()

    def test_unauthorized_client_and_missing_configuration(self):
        other = self.agent.parent/"other"
        certificate(other,"collector")
        bad = ReclaimWitness("127.0.0.1", self.witness.first.port, other/"identity.pem", self.agent/"server.pem")
        self.witness = WitnessPair(bad, self.witness.second)
        self.decide()
        self.resources()
        self.assertEqual(self.dispatch(), "reconcile")
        with self.assertRaises(ValueError):
            dispatch_once(self.folder, self.lease, self.refresh, self.send, creation_settled=True)
        self.assertEqual(lookup(self.server/"history.db"), head(self.lease, "bound"))
        self.send.assert_not_called()

    def test_rewind_agent_and_one_witness(self):
        self.send.side_effect = TimeoutError
        for gone, phase, server in [(False,"Terminate",self.server),(True,"DeleteDisk",self.mirror)]:
            self.decide(gone)
            before = self.copy_before_send()
            backup = before/"before.db"
            shutil.copyfile(server/"history.db", backup)
            self.resources(gone=gone)
            self.assertEqual(self.dispatch(), "reconcile")
            self.assertEqual(self.witness.inspect(self.lease), (phase,phase))
            self.folder = before
            shutil.copyfile(backup, server/"history.db")
            self.witness = self.connect()
            self.assertNotEqual(*self.witness.inspect(self.lease))
            self.decide(gone)
            self.resources(gone=gone)
            self.assertEqual(self.dispatch(), "reconcile")
            self.assertFalse((before/(phase+".intent")).exists())
            self.assertEqual(self.witness.reconcile(self.lease), phase)
            self.assertEqual(self.witness.inspect(self.lease), (phase,phase))
            self.resources(gone=gone)
            self.assertEqual(self.dispatch(), "reconcile")
        self.assertEqual([c.args[2] for c in self.send.call_args_list], ["terminate_instances","delete_volume"])

    def test_partial_claim_blocks_both_operations_until_reconciled(self):
        original = self.witness.second.request
        def offline(packet=None):
            if packet:
                raise TimeoutError
            return original()
        self.decide()
        self.resources()
        with patch.object(self.witness.second, "request", offline):
            self.assertEqual(self.dispatch(), "reconcile")
        self.assertEqual(self.witness.inspect(self.lease), ("Terminate","bound"))
        self.assertFalse(self.witness.claim(self.lease, "Terminate"))
        self.assertFalse(self.witness.claim(self.lease, "DeleteDisk"))
        self.assertEqual(self.witness.reconcile(self.lease), "Terminate")
        self.assertFalse(self.witness.claim(self.lease, "Terminate"))
        self.assertTrue(self.witness.claim(self.lease, "DeleteDisk"))
        self.send.assert_not_called()

    def test_unbound_store_cannot_be_repaired_from_counterpart(self):
        self.assertTrue(self.witness.claim(self.lease, "Terminate"))
        (self.mirror/"history.db").unlink()
        initialize(self.mirror/"history.db")
        with self.assertRaises(ValueError):
            self.witness.reconcile(self.lease)
        self.assertEqual(self.witness.inspect(self.lease), ("Terminate", None))
        self.assertFalse(self.witness.claim(self.lease, "DeleteDisk"))

    def test_same_witness_twice_or_single_store_rejected(self):
        with self.assertRaises(ValueError):
            WitnessPair(self.witness.first, self.witness.first)
        with self.assertRaises(ValueError):
            WitnessPair(self.witness.first, self.connect().first)
        with self.assertRaises(ValueError):
            dispatch_once(self.folder, self.lease, self.refresh, self.send,
                          witness=self.witness.first, creation_settled=True)
        self.refresh.assert_not_called()

    def test_no_vm_after_disk_even_if_snapshot_reappears(self):
        self.assertTrue(self.witness.claim(self.lease, "DeleteDisk"))
        self.assertFalse(self.witness.claim(self.lease, "Terminate"))
        self.assertFalse(self.witness.claim(self.lease, "DeleteDisk"))


if __name__ == "__main__":
    unittest.main()
