"""#52. Synthetic time and separate SQLite connections exercise ordering without Azure access."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from functools import partial
import multiprocessing as mp
import os
from pathlib import Path
import sqlite3
import tempfile
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from azure_isolation_policy import Hold, timestamp
from azure_isolation_sample import sample
from azure_ledger import EMPTY_MS, LEASE_MS, Ledger, Trial
import azure_ledger_drill as admission
from azure_ledger_drill import Fleet, call, control_pc, drill
import azure_ledger_watch as watch
from azure_ledger_watch import run_role as run_regular_role


class LedgerTest(unittest.TestCase):
    def setUp(self):
        plan, snapshot = sample(with_arm=True)
        self.plan, self.snapshot = plan, snapshot
        self.now = timestamp(snapshot["finishedAt"])
        self.trial = Trial.from_snapshot(plan, snapshot, self.now)
        self.primary, self.standby, self.executor = self.trial.primary, self.trial.standby, self.trial.reaper
        self.directory = self.enterContext(TemporaryDirectory())
        self.ledger = Ledger.create(self.directory, self.trial)
        self.fleet = Fleet(self.ledger)

    def start(self):
        self.ledger.submit(self.trial.scope)
        return self.ledger.propose(self.primary, 1)

    def take(self):
        self.ledger.advance(LEASE_MS)
        return self.ledger.takeover(self.standby, 1)

    def execute(self, order):
        self.ledger.execute(self.executor, order, self.fleet)

    def drain(self):
        self.start()
        for asset in self.trial.targets:
            order = self.ledger.propose(self.primary, 1)
            self.assertEqual(order.target, asset)
            self.execute(order)
        self.assertEqual(self.fleet.assets, list(self.trial.retained))
        self.assertEqual(self.ledger.state().done, len(self.trial.targets))

    def observe(self):
        return self.ledger.observe(self.executor, self.fleet)

    def primary_result(self, code, expected=True, message=None):
        reader, writer = mp.Pipe(duplex=False)
        with reader:
            with writer:
                if message is not None:
                    writer.send(message)
            return watch.finish_primary(self.ledger, reader, Mock(exitcode=code), monotonic() + 2, expected)

    def test_g3_primary_exit_needs_the_first_reservation_with_the_original_live_lease(self):
        with self.assertRaisesRegex(Hold, "primary-exit-phase"):
            self.primary_result(watch.PRIMARY_EXIT)
        order = self.start()
        with self.assertRaisesRegex(Hold, "primary-exit-phase"):
            self.primary_result(watch.PRIMARY_EXIT)
        with patch.object(self.fleet, "delete", side_effect=TimeoutError), self.assertRaises(TimeoutError):
            self.execute(order)
        self.assertEqual(self.primary_result(watch.PRIMARY_EXIT), (order.operation, self.ledger.state().now))
        self.ledger.advance(LEASE_MS)
        with self.assertRaisesRegex(Hold, "primary-exit-phase"):
            self.primary_result(watch.PRIMARY_EXIT)
        self.ledger.takeover(self.standby, 1)
        with self.assertRaisesRegex(Hold, "primary-exit-phase"):
            self.primary_result(watch.PRIMARY_EXIT)
        self.assertEqual(self.ledger.state().pending, order)
        self.assertFalse(self.fleet.calls)

    def test_g5_eof_hold_and_normal_finish_cannot_substitute_for_a_planned_exit(self):
        order = self.start()
        with patch.object(self.fleet, "delete", side_effect=TimeoutError), self.assertRaises(TimeoutError):
            self.execute(order)
        for code, expected, message in (
                (None, True, None), (0, True, None), (87, True, None), (watch.PRIMARY_EXIT, False, None),
                (0, True, ("finished", order.operation)), (watch.PRIMARY_EXIT, True, ("hold", "primary")),
                (87, False, ("finished", order.operation))):
            with self.subTest(code=code, expected=expected, message=message), self.assertRaises(Hold):
                self.primary_result(code, expected, message)
        self.assertEqual(self.primary_result(0, False, ("finished", order.operation)), (order.operation, None))
        self.ledger.restart_reaper(self.executor)
        with self.assertRaisesRegex(Hold, "primary-exit-phase"):
            self.primary_result(watch.PRIMARY_EXIT)

    def race(self, action):
        barrier = Barrier(2, timeout=10)

        def start_both():
            barrier.wait()
            try:
                action()
                return "accepted"
            except Hold:
                return "refused"

        with ThreadPoolExecutor(max_workers=2) as pool:
            work = [pool.submit(start_both) for _ in range(2)]
            self.assertCountEqual([f.result(timeout=15) for f in work], ["accepted", "refused"])

    def test_g1_concurrent_submissions_and_claims_get_a_single_owner(self):
        self.race(lambda: self.ledger.submit(self.trial.scope))
        self.ledger.advance(LEASE_MS)
        self.race(lambda: self.ledger.takeover(self.standby, 1))
        state = self.ledger.state()
        self.assertEqual(state.epoch, 2)
        self.assertEqual(state.submitted + LEASE_MS, state.previous_expiry)
        self.assertEqual(state.previous_expiry, state.changed)

    def test_g1_lease_boundary_and_heartbeats_do_not_restore_the_old_monitor(self):
        first = self.start()
        self.ledger.advance(LEASE_MS - 1)
        self.ledger.heartbeat(self.primary, 1)
        self.ledger.advance(1)
        with self.assertRaisesRegex(Hold, "takeover"):
            self.ledger.takeover(self.standby, 1)
        self.ledger.advance(LEASE_MS - 1)
        with self.assertRaisesRegex(Hold, "fenced"):
            self.ledger.heartbeat(self.primary, 1)
        with self.assertRaisesRegex(Hold, "fenced"):
            self.execute(first)
        self.assertEqual(2, self.ledger.takeover(self.standby, 1))
        for worker, epoch in ((self.primary, 1), (self.primary, 2), (self.standby, 1), (self.executor, 2)):
            with self.assertRaisesRegex(Hold, "fenced"):
                self.ledger.heartbeat(worker, epoch)
        self.ledger.heartbeat(self.standby, 2)
        self.assertEqual(self.fleet.calls, [])

    def test_g1_missing_acknowledgement_wrong_job_or_outdated_observer_prevents_arming(self):
        for role in ("primary", "standby", "reaper"):
            plan, snapshot = sample(with_arm=True)
            monitors = snapshot["sections"]["monitors"]["value"]
            del monitors["window"]["acknowledgements"][role]
            with self.subTest(role=role), self.assertRaises(Hold):
                Trial.from_snapshot(plan, snapshot)
        with self.assertRaisesRegex(Hold, "owner-expired"):
            Trial.from_snapshot(self.plan, self.snapshot, self.now + timedelta(milliseconds=LEASE_MS))
        with self.assertRaises(Hold):
            Trial.from_snapshot(*sample())
        self.start()
        self.ledger.advance(LEASE_MS)
        for worker in (self.primary, self.executor, replace(self.standby, job=self.primary.job),
                       replace(self.standby, principal=self.executor.principal)):
            with self.assertRaises(Hold):
                self.ledger.takeover(worker, 1)
        self.assertEqual(self.ledger.state().epoch, 1)

    def test_g2_deadline_includes_first_network_request_and_cannot_be_refreshed(self):
        self.start()
        original = self.trial.start + 1_800_000
        self.assertEqual(self.trial.observed - self.trial.start, 120_000)
        self.take()
        with self.assertRaises(Hold):
            self.ledger.advance(-1)
        for trial in (replace(self.trial, deadline=original+1), replace(self.trial, attempt="other"),
                      replace(self.trial, start=self.trial.start+1, deadline=original+1),
                      replace(self.trial, standby=self.primary), replace(self.trial, targets=self.trial.retained)):
            with self.assertRaisesRegex(Hold, "wrong-trial"):
                replace(self.ledger, trial=trial).state()
        self.assertEqual(self.ledger.trial.deadline, original)

    def test_g2_missing_receipt_duplicate_control_and_expired_launch_do_not_dispatch(self):
        with self.assertRaises(Hold):
            self.ledger.propose(self.primary, 1)
        with self.assertRaises(Hold):
            self.ledger.submit("other")
        before = self.ledger.state()
        with self.assertRaises(FileExistsError):
            Ledger.create(self.directory, self.trial)
        self.assertEqual(self.ledger.state(), before)
        self.ledger.advance(LEASE_MS)
        with self.assertRaisesRegex(Hold, "dispatch-expired"):
            self.ledger.submit(self.trial.scope)
        self.assertIsNone(self.ledger.state().submitted)

    def test_g3_one_request_survives_two_concurrent_reaper_deliveries(self):
        order = self.start()
        self.race(lambda: self.execute(order))
        self.assertEqual([order], self.fleet.calls)
        self.assertEqual(1, self.ledger.state().done)
        self.assertIsNone(self.ledger.state().pending)

    def test_g3_delayed_old_order_cannot_consume_the_new_command(self):
        old = self.start()
        self.take()
        current = self.ledger.propose(self.standby, 2)
        self.assertEqual(old.target, current.target)
        self.assertNotEqual(old.operation, current.operation)
        for wrong in (old, replace(old, epoch=2), replace(old, epoch=2, worker=self.standby),
                      replace(current, epoch=1), replace(current, worker=self.primary)):
            with self.assertRaises(Hold):
                self.execute(wrong)
        self.execute(current)
        for again in (old, current):
            with self.assertRaises(Hold):
                self.execute(again)
        self.assertEqual([current], self.fleet.calls)

    def test_g3_a_valid_looking_relabelled_command_needs_a_durable_current_proposal(self):
        old = self.start()
        self.assertEqual(self.ledger.state().proposal, old.operation)
        self.take()
        self.assertIsNone(self.ledger.state().proposal)
        forged = self.trial.order(self.standby, 2, 0, old.serial + 1)
        with self.assertRaisesRegex(Hold, "not-proposed"):
            self.execute(forged)
        self.assertEqual(self.fleet.calls, [])
        current = self.ledger.propose(self.standby, 2)
        self.assertEqual(self.ledger.propose(self.standby, 2), current)
        self.execute(current)
        self.assertIsNone(self.ledger.state().proposal)

    def test_g3_takeover_between_durable_intent_and_send_fences_old_worker(self):
        order = self.start()
        inventory = self.fleet.inventory
        reads = []

        def interleave(request):
            snapshot = inventory(request)
            reads.append(request)
            if len(reads) == 2:
                self.assertEqual(order, self.ledger.state().pending)
                self.take()
            return snapshot

        with patch.object(self.fleet, "inventory", interleave), self.assertRaisesRegex(Hold, "fenced"):
            self.execute(order)
        self.assertEqual(len(reads), 2)
        self.assertIsNone(self.ledger.state().pending)
        current = self.ledger.propose(self.standby, 2)
        self.execute(current)
        self.assertEqual([current], self.fleet.calls)

    def test_g3_reaper_confirmation_after_takeover_cannot_trigger_a_resend(self):
        order = self.start()
        sent = Event()
        ready = Event()
        original = self.fleet.delete

        def delay(value):
            original(value)
            sent.set()

            def receive():
                self.assertTrue(ready.wait(8))
                self.assertEqual(self.ledger.state().epoch, 2)

            return receive

        def takeover():
            self.assertTrue(sent.wait(5))
            epoch = self.take()
            ready.set()
            return epoch

        with patch.object(self.fleet, "delete", delay), ThreadPoolExecutor(max_workers=2) as pool:
            actor = pool.submit(takeover)
            self.execute(order)
            self.assertEqual(actor.result(timeout=8), 2)
        self.assertEqual([order], self.fleet.calls)
        self.assertEqual(1, self.ledger.state().done)
        self.assertNotEqual(self.ledger.propose(self.standby, 2).target, order.target)

    def test_g3_takeover_while_initial_inventory_is_in_flight_preserves_new_proposal(self):
        old = self.start()
        inventory = self.fleet.inventory

        def supersede(request):
            result = inventory(request)
            self.take()
            self.ledger.propose(self.standby, 2)
            return result

        with patch.object(self.fleet, "inventory", supersede), self.assertRaisesRegex(Hold, "fenced"):
            self.execute(old)
        state = self.ledger.state()
        self.assertIsNone(state.pending)
        self.assertIsNotNone(state.proposal)
        current = self.ledger.propose(self.standby, 2)
        self.assertEqual(state.proposal, current.operation)
        self.execute(current)
        self.assertEqual(self.fleet.calls, [current])

    def test_g3_reaper_replaced_during_history_lookup_cannot_confirm_old_reply(self):
        order = self.start()
        lookup = self.fleet.lookup

        def supersede(operation):
            result = lookup(operation)
            self.executor = self.ledger.restart_reaper(self.executor)
            return result

        with patch.object(self.fleet, "lookup", supersede), self.assertRaises(Hold):
            self.execute(order)
        self.assertEqual(self.ledger.state().pending, order)
        self.ledger.reconcile(self.executor, self.fleet)
        self.assertEqual(self.fleet.calls, [order])
        self.assertEqual(self.ledger.state().done, 1)

    def test_g3_response_loss_after_dispatch_retains_a_lookup_only_record(self):
        order = self.start()
        delete = self.fleet.delete

        def lost(value):
            delete(value)

            def receive():
                self.take()
                raise EOFError

            return receive

        with patch.object(self.fleet, "delete", lost), self.assertRaises(EOFError):
            self.execute(order)
        self.assertEqual(self.ledger.state().pending, order)
        with self.assertRaisesRegex(Hold, "lookup-only"):
            self.ledger.propose(self.standby, 2)
        self.ledger.reconcile(self.executor, self.fleet)
        self.assertEqual(self.fleet.calls, [order])
        self.assertEqual(self.ledger.state().done, 1)

    def test_g4_only_the_bound_reaper_and_exact_trial_operation_may_delete(self):
        order = self.start()
        for worker in (self.primary, self.standby, replace(self.executor, job=self.primary.job)):
            with self.assertRaises(Hold):
                self.ledger.execute(worker, order, self.fleet)
        for wrong in (replace(order, epoch=True), replace(order, serial=True), replace(order, serial=0),
                      replace(order, serial=order.serial + 1), replace(order, scope="foreign"),
                      replace(order, operation="wrong"), replace(order, target=self.trial.targets[1]),
                      replace(order, target=replace(order.target, owner="other")),
                      replace(order, target=replace(order.target, incarnation="replacement")),
                      *(replace(order, target=t) for t in self.trial.retained)):
            with self.assertRaises(Hold):
                self.execute(wrong)
        self.assertFalse(self.fleet.calls)

    def test_g4_only_current_monitor_can_pin_one_receipt_for_the_same_release_before_removal(self):
        self.start()
        self.take()
        attempt, kit = self.trial.attempt, self.trial.kit_digest
        receipt = "d" * 64
        for who, epoch, source, version, value in (
                (self.primary, 1, attempt, kit, receipt), (self.executor, 2, attempt, kit, receipt),
                (self.standby, 2, "elsewhere", kit, receipt), (self.standby, 2, attempt, "c"*64, receipt),
                (self.standby, 2, attempt, kit, None), (self.standby, 2, attempt, kit, "0"*64)):
            with self.assertRaises(Hold):
                self.ledger.record(who, epoch, source, version, value)
        self.assertIsNone(self.ledger.state().receipt)
        self.ledger.record(self.standby, 2, attempt, kit, receipt)
        with self.assertRaises(Hold):
            self.ledger.record(self.standby, 2, attempt, kit, "e"*64)
        self.execute(self.ledger.propose(self.standby, 2))
        self.assertEqual(self.ledger.state().receipt, receipt)

    def test_g5_missing_receipt_does_not_block_recovery_and_cannot_be_backfilled(self):
        self.execute(self.start())
        with self.assertRaises(Hold):
            self.ledger.record(self.primary, 1, self.trial.attempt, self.trial.kit_digest, "d"*64)
        self.assertIsNone(self.ledger.state().receipt)

    def test_g4_unresolved_creation_or_wrong_inventory_blocks_even_a_valid_order(self):
        self.start()
        original = self.fleet.inventory()
        for wrong in (replace(original, complete=False), replace(original, complete=1), replace(original, settled=False),
                      replace(original, scope="other"), replace(original, assets=original.assets + (original.assets[0],)),
                      replace(original, assets=(replace(original.assets[0], owner="other"),)+original.assets[1:])):
            order = self.ledger.propose(self.primary, 1)
            def faulty_inventory(request):
                return replace(wrong, request=request)

            with patch.object(self.fleet, "inventory", faulty_inventory), self.assertRaisesRegex(Hold, "inventory"):
                self.execute(order)
            self.assertIsNone(self.ledger.state().proposal)
        self.assertFalse(self.fleet.calls)
        self.assertIsNone(self.ledger.state().pending)

    def test_g4_replaced_resource_before_final_check_never_reaches_the_provider(self):
        order = self.start()
        inventory = self.fleet.inventory
        calls = []

        def replaced(*args):
            snapshot = inventory(*args)
            calls.append(snapshot)
            if len(calls) == 1:
                return snapshot
            return replace(snapshot, assets=(replace(order.target, incarnation="new"),)+snapshot.assets[1:])

        with patch.object(self.fleet, "inventory", replaced), self.assertRaises(Hold):
            self.execute(order)
        self.assertEqual(len(calls), 2)
        self.assertFalse(self.fleet.calls)
        self.assertIsNone(self.ledger.state().pending)
        self.assertIsNone(self.ledger.state().proposal)

    def test_g4_first_inventory_cannot_be_replayed_as_the_final_check(self):
        order = self.start()
        original = self.fleet.inventory
        snapshots = []

        def stale(*args):
            if not snapshots:
                snapshots.append(original(*args))
            return snapshots[0]

        with patch.object(self.fleet, "inventory", stale), self.assertRaisesRegex(Hold, "inventory"):
            self.execute(order)
        self.assertFalse(self.fleet.calls)
        self.assertIsNone(self.ledger.state().pending)
        self.assertIsNone(self.ledger.state().proposal)

    def test_g5_uncertain_operation_survives_disconnect_and_incomplete_or_mismatched_history(self):
        order = self.start()
        with patch.object(self.fleet, "delete", side_effect=TimeoutError) as delayed, self.assertRaises(TimeoutError):
            self.execute(order)
        self.take()
        with self.assertRaisesRegex(Hold, "lookup-only"):
            self.ledger.propose(self.standby, 2)
        for reply in (None, order, replace(order, operation="other")):
            with patch.object(self.fleet, "lookup", return_value=reply), self.assertRaisesRegex(Hold, "unresolved"):
                self.ledger.reconcile(self.executor, self.fleet)
        self.assertEqual(self.ledger.state().pending, order)
        self.assertFalse(self.fleet.calls)
        self.fleet.delete(*delayed.call_args.args)
        receipt = self.fleet.history[order.operation]
        wrong = [replace(order, epoch=True), replace(order, serial=True), replace(order, serial=2),
                 replace(order, worker=self.standby), replace(order, scope="other")]
        for reply in (order, replace(receipt, pin=bytes(32)), replace(receipt, pin=None),
                      *(replace(receipt, order=item) for item in wrong)):
            with patch.object(self.fleet, "lookup", return_value=reply), self.assertRaisesRegex(Hold, "unresolved"):
                self.ledger.reconcile(self.executor, self.fleet)
        self.ledger.reconcile(self.executor, self.fleet)
        self.assertEqual(self.ledger.state().done, 1)
        self.assertEqual([order], self.fleet.calls)

    def test_g5_missing_or_replaced_database_cannot_recreate_dispatch_authority(self):
        order = self.start()
        self.ledger.file.rename(Path(self.directory)/"original.sqlite")
        with self.assertRaises(OSError):
            self.execute(order)
        self.assertFalse(self.ledger.file.exists())
        Ledger.create(self.directory, self.trial)
        with self.assertRaisesRegex(Hold, "ledger-replaced"):
            self.execute(order)
        self.assertFalse(self.fleet.calls)

    def test_g5_mutated_history_cannot_be_used_as_clearance(self):
        order = self.start()
        self.execute(order)
        with sqlite3.connect(self.ledger.file) as db:
            db.execute("UPDATE operations SET operation='wrong'")
        db.close()
        with self.assertRaisesRegex(Hold, "operation"):
            self.ledger.propose(self.primary, 1)

    def test_g5_missing_last_intent_is_not_treated_as_permission_to_resend(self):
        order = self.start()
        with patch.object(self.fleet, "delete", side_effect=TimeoutError), self.assertRaises(TimeoutError):
            self.execute(order)
        with sqlite3.connect(self.ledger.file) as db:
            db.execute("DELETE FROM operations")
        db.close()
        with self.assertRaisesRegex(Hold, "incomplete-journal"):
            self.ledger.propose(self.primary, 1)
        with self.assertRaisesRegex(Hold, "incomplete-journal"):
            self.execute(order)
        self.assertFalse(self.fleet.calls)

    def test_g5_no_resubmission_after_the_first_or_second_empty_observation(self):
        self.drain()
        self.observe()
        with self.assertRaises(Hold):
            self.ledger.submit(self.trial.scope)
        self.ledger.advance(EMPTY_MS)
        self.assertEqual(self.observe(), "closed")
        with self.assertRaises(Hold):
            self.ledger.submit(self.trial.scope)
        with self.assertRaises(Hold):
            self.ledger.heartbeat(self.primary, 1)
        with self.assertRaises(Hold):
            self.ledger.propose(self.primary, 1)
        with self.assertRaises(Hold):
            self.take()

    def test_g5_takeover_cannot_predate_previous_expiry_on_reopen(self):
        self.start()
        self.take()
        with sqlite3.connect(self.ledger.file) as db:
            db.execute("UPDATE trial SET changed=previous_expiry-1")
        db.close()
        with self.assertRaisesRegex(Hold, "takeover-record"):
            self.ledger.propose(self.standby, 2)

    def test_g5_incomplete_scan_reappearance_or_network_loss_restarts_the_empty_interval(self):
        self.drain()
        snap = self.fleet.inventory()
        for defect in (replace(snap, complete=False), replace(snap, settled=False),
                       replace(snap, assets=snap.assets + (self.trial.targets[0],)), EOFError()):
            self.assertEqual(self.observe(), "waiting")
            self.ledger.advance(EMPTY_MS)

            def incomplete(request):
                if isinstance(defect, Exception):
                    raise defect
                return replace(defect, request=request)

            with patch.object(self.fleet, "inventory", incomplete), self.assertRaises(Hold):
                self.observe()
            self.assertIsNone(self.ledger.state().first)
        self.assertEqual(self.observe(), "waiting")
        self.ledger.advance(EMPTY_MS-1)
        self.assertEqual(self.observe(), "waiting")
        self.ledger.advance(1)
        self.assertEqual(self.observe(), "closed")
        with self.assertRaises(Hold):
            self.observe()

    def test_g5_distinct_queries_required_when_vm_reappears_after_first_empty_scan(self):
        self.drain()
        snapshots = []
        original = self.fleet.inventory

        def replay(*args):
            if not snapshots:
                snapshots.append(original(*args))
            return snapshots[0]

        with patch.object(self.fleet, "inventory", replay):
            self.assertEqual(self.observe(), "waiting")
            self.fleet.assets.append(self.trial.targets[0])
            self.ledger.advance(EMPTY_MS)
            with self.assertRaisesRegex(Hold, "incomplete-scan"):
                self.observe()
        self.assertIsNone(self.ledger.state().first)
        self.assertIsNone(self.ledger.state().closed)
        with self.assertRaisesRegex(Hold, "incomplete-scan"):
            self.observe()
        self.fleet.assets.remove(self.trial.targets[0])
        self.assertEqual(self.observe(), "waiting")
        self.ledger.advance(EMPTY_MS)
        self.assertEqual(self.observe(), "closed")

    def test_g5_monitor_takeover_needs_two_new_empty_scans(self):
        self.drain()
        self.assertEqual(self.observe(), "waiting")
        self.take()
        self.assertIsNone(self.ledger.state().first)
        self.assertEqual(self.observe(), "waiting")
        self.ledger.advance(EMPTY_MS)
        self.assertEqual(self.observe(), "closed")

    def test_g5_stopped_reader_cannot_leave_a_reusable_first_scan(self):
        self.drain()
        self.assertEqual(self.observe(), "waiting")
        self.ledger.advance(EMPTY_MS)
        with patch.object(self.fleet, "inventory", side_effect=SystemExit(52)), self.assertRaises(SystemExit):
            self.observe()
        self.assertIsNone(self.ledger.state().first)
        self.assertEqual(self.observe(), "waiting")
        self.ledger.advance(EMPTY_MS)
        self.assertEqual(self.observe(), "closed")

    def test_g3_new_reaper_preserves_uncertain_intent_and_rejects_old_executor(self):
        order = self.start()
        with patch.object(self.fleet, "delete", side_effect=TimeoutError) as delayed, self.assertRaises(TimeoutError):
            self.execute(order)
        old = self.executor
        self.executor = self.ledger.restart_reaper(old)
        self.assertEqual(self.ledger.state().pending, order)
        with self.assertRaises(Hold):
            self.ledger.restart_reaper(old)
        with self.assertRaises(Hold):
            self.ledger.reconcile(old, self.fleet)
        self.assertFalse(self.fleet.lookups)
        with self.assertRaisesRegex(Hold, "lookup-only"):
            self.execute(order)
        self.fleet.delete(*delayed.call_args.args)
        self.ledger.reconcile(self.executor, self.fleet)
        current = self.ledger.propose(self.primary, 1)
        with self.assertRaises(Hold):
            self.ledger.execute(old, current, self.fleet)
        self.execute(current)
        self.assertEqual(self.fleet.calls, [order, current])

    def test_g1_reaper_replacement_fences_old_scans_even_when_both_are_running(self):
        self.drain()
        self.assertEqual(self.observe(), "waiting")
        self.ledger.advance(EMPTY_MS)
        old = self.executor
        for wrong in (self.primary, self.standby, replace(old, job=self.primary.job)):
            with self.assertRaises(Hold):
                self.ledger.restart_reaper(wrong)
        self.executor = self.ledger.restart_reaper(old)
        self.assertIsNone(self.ledger.state().first)
        self.assertEqual(self.observe(), "waiting")
        first = self.ledger.state().first
        self.ledger.advance(EMPTY_MS)
        with self.assertRaises(Hold):
            self.ledger.observe(old, self.fleet)
        self.assertEqual(self.ledger.state().first, first)
        self.assertEqual(self.observe(), "closed")
        with self.assertRaises(Hold):
            self.ledger.restart_reaper(self.executor)

    def test_g3_slow_empty_scan_cannot_commit_over_a_newer_scan_or_a_takeover(self):
        self.drain()
        for change in ("scan", "takeover", "restart"):
            with self.subTest(change=change):
                started, release = Event(), Event()
                original = self.fleet.inventory

                def delayed(*args):
                    answer = original(*args)
                    started.set()
                    self.assertTrue(release.wait(10))
                    return answer

                with ThreadPoolExecutor(max_workers=1) as pool:
                    with patch.object(self.fleet, "inventory", delayed):
                        previous = pool.submit(self.observe)
                        self.assertTrue(started.wait(5))
                    try:
                        if change == "takeover":
                            self.take()
                        elif change == "restart":
                            self.executor = self.ledger.restart_reaper(self.executor)
                        self.assertEqual(self.observe(), "waiting")
                        current = self.ledger.state()
                    finally:
                        release.set()
                    with self.assertRaises(Hold):
                        previous.result(timeout=5)
                self.assertEqual(self.ledger.state(), current)
                self.ledger.advance(EMPTY_MS)
        self.assertEqual(self.observe(), "closed")

    def test_g2_gap_is_between_first_reply_and_start_of_next_scan(self):
        self.drain()
        inventory = self.fleet.inventory

        def slow(*args):
            snapshot = inventory(*args)
            self.ledger.advance(EMPTY_MS)
            return snapshot

        with patch.object(self.fleet, "inventory", slow):
            self.assertEqual(self.observe(), "waiting")
            self.assertEqual(self.ledger.state().first, self.ledger.state().now)
            self.ledger.advance(EMPTY_MS - 1)
            self.assertEqual(self.observe(), "waiting")
        self.assertEqual(self.observe(), "closed")
        first, second = self.ledger.state().observations
        self.assertEqual(first.received - first.issued, EMPTY_MS)
        self.assertGreaterEqual(second.issued - first.received, EMPTY_MS)
        self.assertNotEqual(first.request, second.request)

    def test_g2_second_response_at_deadline_is_not_an_on_time_recovery(self):
        self.drain()
        self.ledger.advance(self.trial.deadline - self.ledger.state().now - EMPTY_MS - 1)
        self.assertEqual(self.observe(), "waiting")
        self.ledger.advance(EMPTY_MS)
        original = self.fleet.inventory

        def respond_at_deadline(request):
            snapshot = original(request)
            self.ledger.advance(1)
            return snapshot

        with patch.object(self.fleet, "inventory", respond_at_deadline):
            self.assertEqual(self.observe(), "late")
        second = self.ledger.state().observations[-1]
        self.assertEqual(second.issued, self.trial.deadline - 1)
        self.assertEqual(second.received, self.trial.deadline)

    def test_g5_timestamp_without_an_observation_cannot_establish_the_empty_interval(self):
        self.drain()
        self.ledger.advance(EMPTY_MS)
        db = sqlite3.connect(self.ledger.file)
        try:
            with db:
                db.execute("UPDATE trial SET first=now-?", (EMPTY_MS,))
        finally:
            db.close()
        with self.assertRaisesRegex(Hold, "scan-proof"):
            self.observe()

    def test_g5_both_empty_observations_must_survive_reopening_and_match_the_same_owner(self):
        self.drain()
        self.take()
        self.assertEqual(self.observe(), "waiting")
        self.ledger.advance(EMPTY_MS)
        self.assertEqual(self.observe(), "closed")
        state = self.ledger.state()
        self.assertEqual([o.received for o in state.observations], [state.first, state.closed])
        for statement in ("DELETE FROM observations WHERE position=1",
                          "UPDATE observations SET issued=issued-1 WHERE position=2",
                          "UPDATE observations SET received=received-1 WHERE position=2",
                          "UPDATE observations SET epoch=1 WHERE position=1",
                          "UPDATE observations SET reaper='other' WHERE position=2",
                          "UPDATE observations SET request='invalid' WHERE position=1"):
            with self.subTest(statement=statement), self.ledger._transaction() as (db, _):
                db.execute("SAVEPOINT defect")
                db.execute(statement)
                with self.assertRaisesRegex(Hold, "scan-proof"):
                    self.ledger._read(db)
                db.execute("ROLLBACK TO defect")
        self.assertEqual(self.ledger.state(), state)

    def test_g5_late_recovery_is_kept_but_cannot_pass_the_deadline(self):
        self.drain()
        self.ledger.advance(self.trial.deadline - self.ledger.state().now - EMPTY_MS)
        self.assertEqual("waiting", self.observe())
        self.ledger.advance(EMPTY_MS)
        self.assertEqual("late", self.observe())
        self.assertEqual(self.ledger.state().closed, self.trial.deadline)

    def test_g5_a_single_millisecond_before_deadline_counts_only_after_two_scans(self):
        self.drain()
        self.ledger.advance(self.trial.deadline - self.ledger.state().now - EMPTY_MS - 1)
        self.assertEqual("waiting", self.observe())
        self.ledger.advance(EMPTY_MS)
        self.assertEqual("closed", self.observe())
        self.assertEqual(self.ledger.state().closed, self.trial.deadline - 1)

    def test_g5_overdue_shutdown_keeps_reclaiming_without_opening_a_new_dispatch(self):
        self.start()
        self.ledger.advance(self.trial.deadline - self.ledger.state().now + 1)
        self.ledger.takeover(self.standby, 1)
        with self.assertRaises(Hold):
            self.ledger.submit(self.trial.scope)
        for _ in self.trial.targets:
            self.execute(self.ledger.propose(self.standby, 2))
        self.assertEqual(self.observe(), "waiting")
        self.ledger.advance(EMPTY_MS)
        self.assertEqual(self.observe(), "late")
        self.assertEqual(self.fleet.assets, list(self.trial.retained))


class ServiceClockTest(unittest.TestCase):
    def setUp(self):
        plan, snapshot = sample(with_arm=True)
        self.trial = Trial.from_snapshot(plan, snapshot, realtime=True)
        self.ledger = Ledger.create(self.enterContext(TemporaryDirectory()), self.trial)
        self.clock = self.enterContext(patch("azure_ledger.monotonic_ns"))
        self.at(0)
        self.ledger.submit(self.trial.scope)
        self.ledger.heartbeat(self.trial.primary, 1)

    def at(self, milliseconds):
        self.clock.return_value = self.trial.clock_origin_ns + milliseconds * 1_000_000

    def test_g1_time_flows_without_commands_and_cannot_be_advanced_by_an_actor(self):
        with self.assertRaisesRegex(Hold, "clock"):
            self.ledger.advance(LEASE_MS)
        self.at(LEASE_MS - 1)
        with self.assertRaisesRegex(Hold, "takeover"):
            self.ledger.takeover(self.trial.standby, 1)
        self.at(LEASE_MS)
        with self.assertRaisesRegex(Hold, "fenced"):
            self.ledger.propose(self.trial.primary, 1)
        self.assertEqual(self.ledger.takeover(self.trial.standby, 1), 2)
        state = self.ledger.state()
        self.assertEqual(state.changed, self.trial.observed + LEASE_MS)
        self.assertEqual(state.changed, state.previous_expiry)

    def test_g2_refresh_by_the_live_primary_overrides_the_original_expiry(self):
        self.at(LEASE_MS - 1)
        self.ledger.heartbeat(self.trial.primary, 1)
        self.at(LEASE_MS)
        with self.assertRaisesRegex(Hold, "takeover"):
            self.ledger.takeover(self.trial.standby, 1)
        self.assertEqual(self.ledger.state().until, self.trial.observed + 2 * LEASE_MS - 1)

    def test_g2_reopening_the_ledger_cannot_restart_change_or_reverse_its_clock(self):
        self.at(2000)
        self.ledger.propose(self.trial.primary, 1)
        for origin in (None, self.clock.return_value):
            changed = replace(self.trial, clock_origin_ns=origin)
            with self.subTest(origin=origin), self.assertRaisesRegex(Hold, "wrong-trial"):
                replace(self.ledger, trial=changed).state()
        self.at(1999)
        with self.assertRaisesRegex(Hold, "clock"):
            self.ledger.heartbeat(self.trial.primary, 1)
        self.at(2001)
        self.assertEqual(self.ledger.state().now, self.trial.observed + 2001)

    def test_g3_final_inventory_reply_after_expiry_blocks_the_actual_send(self):
        fleet = Fleet(self.ledger)
        order = self.ledger.propose(self.trial.primary, 1)
        read = fleet.inventory

        def slow(request):
            result = read(request)
            if self.ledger.state().pending:
                self.at(LEASE_MS)
            return result

        with patch.object(fleet, "inventory", slow), self.assertRaisesRegex(Hold, "fenced"):
            self.ledger.execute(self.trial.reaper, order, fleet)
        self.assertIsNone(self.ledger.state().pending)
        self.assertEqual(fleet.arrivals, 0)
        self.assertEqual(self.ledger.takeover(self.trial.standby, 1), 2)
        current = self.ledger.propose(self.trial.standby, 2)
        self.ledger.execute(self.trial.reaper, current, fleet)
        self.assertEqual(fleet.calls, [current])


class RecordingHandoffTest(unittest.TestCase):
    def setUp(self):
        plan, snapshot = sample(with_arm=True)
        self.trial = Trial.from_snapshot(plan, snapshot, realtime=True)
        self.binding = dict(provider="azure", attempt=self.trial.attempt, kit=plan["kit"])
        self.ledger = Ledger.create(self.enterContext(TemporaryDirectory()), self.trial)
        self.clock = self.enterContext(patch("azure_ledger.monotonic_ns"))
        self.enterContext(patch.object(watch, "monotonic_ns", self.clock))
        self.at(0)
        self.ledger.submit(self.trial.scope)
        self.ledger.heartbeat(self.trial.primary, 1)

    def at(self, milliseconds):
        self.clock.return_value = self.trial.clock_origin_ns + milliseconds * 1_000_000

    def pipe(self):
        reader, writer = mp.Pipe(duplex=False)
        return self.enterContext(reader), self.enterContext(writer)

    def send(self, *, binding=None, close=None, pin="d"*64, duplicate=False):
        import azure_windows as windows
        source, original = self.pipe()
        ready, armed = self.pipe()
        primary, first = self.pipe()
        standby, second = self.pipe()
        if close is not None:
            (primary if close == "primary" else standby).close()
        notice = dict(trial=windows.identity(binding or self.binding), recording="e"*64, windowsSha256=pin)
        original.send_bytes(windows.encode(notice))
        if duplicate:
            original.send_bytes(windows.encode(dict(notice, windowsSha256="b"*64)))
        watch.forward_notice(source, self.binding, self.trial.scope, second, first, armed, monotonic() + 2)
        self.assertEqual(ready.recv()[0], "armed")
        return primary, standby

    def take(self):
        self.at(LEASE_MS)
        self.assertEqual(self.ledger.takeover(self.trial.standby, 1), 2)

    def test_g3_monitor_consumes_notice_then_disappears_before_commit(self):
        self.at(54999)
        first, second = self.send()
        with patch.object(Ledger, "record", side_effect=OSError), self.assertRaises(OSError):
            watch.pin_notice(self.ledger, self.trial.primary, 1, first)
        self.assertIsNone(self.ledger.state().receipt)
        self.take()
        watch.pin_notice(self.ledger, self.trial.standby, 2, second)
        self.assertEqual(self.ledger.state().receipt, "d"*64)

    def test_g3_closed_primary_cannot_lose_copy_and_old_owner_cannot_commit(self):
        self.at(10)
        _, standby = self.send(close="primary")
        self.take()
        with self.assertRaisesRegex(Hold, "fenced"):
            self.ledger.record(self.trial.primary, 1, self.trial.attempt, self.trial.kit_digest, "f"*64)
        watch.pin_notice(self.ledger, self.trial.standby, 2, standby)
        self.assertEqual(self.ledger.state().receipt, "d"*64)

    def test_g1_either_live_primary_or_standby_can_commit_only_once(self):
        self.at(10)
        primary, _ = self.send(close="standby")
        watch.pin_notice(self.ledger, self.trial.primary, 1, primary)
        self.take()
        second = Mock()
        watch.pin_notice(self.ledger, self.trial.standby, 2, second)
        second.poll.assert_not_called()
        self.assertEqual(self.ledger.state().receipt, "d"*64)

    def test_g3_two_monitor_copies_are_identical_and_a_second_notice_cannot_replace_them(self):
        self.at(10)
        first, second = self.send(duplicate=True)
        expected = watch.NOTICE.pack(self.clock.return_value, bytes.fromhex(self.trial.scope), bytes.fromhex("d"*64))
        for port in (first, second):
            self.assertEqual(port.recv_bytes(), expected)
            with self.assertRaises((EOFError, BrokenPipeError)):
                port.recv_bytes()

    def test_g4_bad_receipt_or_other_binding_is_not_relayed_to_either_monitor(self):
        self.at(10)
        for change in (dict(pin="0"*64), dict(binding=dict(self.binding, project="another")),
                       dict(binding=dict(self.binding, attempt="other")), dict(binding=dict(self.binding, kit={}))):
            with self.subTest(field=next(iter(change))):
                first, second = self.send(**change)
                for port in (first, second):
                    with self.assertRaises((EOFError, BrokenPipeError)):
                        port.recv_bytes()

    def test_g4_no_late_replay_even_if_standby_still_has_time_to_recover(self):
        self.take()
        scope = bytes.fromhex(self.trial.scope)
        origin = self.trial.clock_origin_ns
        digest = bytes.fromhex("d"*64)
        valid = watch.NOTICE.pack(origin, scope, digest)
        for packet in (valid[:-1], valid + b"?", watch.NOTICE.pack(origin, bytes(32), digest),
                       watch.NOTICE.pack(origin, scope, bytes(32)), watch.NOTICE.pack(origin - 1, scope, digest),
                       watch.NOTICE.pack(origin + 55000 * 1_000_000, scope, digest)):
            reader, writer = self.pipe()
            writer.send_bytes(packet)
            watch.pin_notice(self.ledger, self.trial.standby, 2, reader)
            self.assertIsNone(self.ledger.state().receipt)
        empty = Mock()
        empty.poll.return_value = False
        watch.pin_notice(self.ledger, self.trial.standby, 2, empty)
        empty.poll.assert_called_once_with(0)

    def test_g5_receipt_is_never_backfilled_after_the_first_removal(self):
        self.at(10)
        _, second = self.send()
        order = self.ledger.propose(self.trial.primary, 1)
        self.ledger.execute(self.trial.reaper, order, Fleet(self.ledger))
        self.take()
        watch.pin_notice(self.ledger, self.trial.standby, 2, second)
        self.assertIsNone(self.ledger.state().receipt)

    def test_g5_notice_wait_uses_the_remaining_window_and_expired_trial_never_pins(self):
        self.at(54600)
        delayed = Mock()
        delayed.poll.return_value = False
        watch.pin_notice(self.ledger, self.trial.primary, 1, delayed)
        delayed.poll.assert_called_once_with(.4)
        self.take()
        self.at(self.trial.deadline - self.trial.observed)
        expired = Mock()
        watch.pin_notice(self.ledger, self.trial.standby, 2, expired)
        expired.poll.assert_not_called()
        self.assertIsNone(self.ledger.state().receipt)


def wrong_primary_exit(*args, **kwargs):
    try:
        run_regular_role(*args, **kwargs)
    except SystemExit as exc:
        if exc.code != watch.PRIMARY_EXIT:
            raise
        raise SystemExit(87) from None


def interrupt_controller(port, scope, *, stage, scratch, hit):
    if mp.parent_process() is None:
        raise RuntimeError("Expected a test child")
    send = port.send_bytes

    def stop():
        hit.set()
        os._exit(86)

    def grant(*args, **kwargs):
        stream = tempfile.TemporaryFile(*args, **kwargs)
        if stage == "file-open":
            stream.read = stop
        return stream

    def cut(data):
        if stage == "partial":
            send(data[:-1])
        elif stage == "after":
            send(data)
        elif stage != "before":
            raise RuntimeError("Missed the requested interruption")
        stop()

    with (patch.object(tempfile, "tempdir", scratch), patch.object(admission, "TemporaryFile", grant),
          patch.object(port, "send_bytes", cut)):
        control_pc(port, scope)


def lose_idle_standby(ledger, role, report, *args, **kwargs):
    if role == "standby":
        if mp.parent_process() is None:
            raise RuntimeError("Expected a test child")
        report.send(("armed", os.getpid()))
        watch.wait_for(ledger, monotonic() + 15, lambda state: state.submitted is not None)
        os._exit(87)
    run_regular_role(ledger, role, report, *args, **kwargs)


class ControllerLossTest(unittest.TestCase):
    def setUp(self):
        self.trial = Trial.from_snapshot(*sample(with_arm=True), realtime=True)
        self.ledger = Ledger.create(self.enterContext(TemporaryDirectory()), self.trial)

    def check_primary_recovery(self):
        state = self.ledger.state()
        self.assertEqual((state.epoch, state.done, state.serial), (1, 9, 9))
        self.assertEqual(state.reaper, self.trial.reaper)
        self.assertIsNone(state.pending)
        first, last = state.observations
        self.assertGreaterEqual(last.issued - first.received, EMPTY_MS)
        self.assertLess(state.closed, self.trial.deadline)
        with self.assertRaisesRegex(Hold, "^dispatch$"):
            self.ledger.submit(self.trial.scope)

    def test_g3_no_or_incomplete_controller_request_never_arms_deletion(self):
        for stage in ("file-open", "before", "partial"):
            with self.subTest(stage=stage), TemporaryDirectory() as scratch:
                hit = mp.get_context("spawn").Event()
                request = partial(interrupt_controller, stage=stage, scratch=scratch, hit=hit)
                with (patch.object(admission, "control_pc", request),
                      self.assertRaisesRegex(Hold, "^controller-not-admitted$")):
                    watch.run(self.ledger, interrupted=False)
                self.assertTrue(hit.is_set())
                self.assertFalse(any(Path(scratch).iterdir()))
                state = self.ledger.state()
                self.assertIsNone(state.submitted)
                self.assertEqual((state.serial, state.done, state.observations), (0, 0, ()))

    def test_g3_committed_admission_without_a_reply_keeps_recovery_but_fails_the_trial(self):
        submit = Ledger.submit
        requests = []

        def lose_reply(ledger, scope):
            requests.append(scope)
            submit(ledger, scope)
            raise TimeoutError

        with patch.object(Ledger, "submit", lose_reply), self.assertRaisesRegex(Hold, "^controller-failed$"):
            watch.run(self.ledger, interrupted=False)
        self.assertEqual(requests, [self.trial.scope])
        self.check_primary_recovery()

    def test_g3_lost_standby_report_does_not_stop_the_healthy_primary(self):
        with patch.object(watch, "run_role", lose_idle_standby), self.assertRaisesRegex(Hold, "^standby-failed$"):
            watch.run(self.ledger, interrupted=False)
        self.check_primary_recovery()

    def test_g4_a_prior_admission_cannot_cover_a_failed_new_request(self):
        self.ledger.submit(self.trial.scope)
        with patch.object(admission, "disconnect") as controller, self.assertRaisesRegex(Hold, "^dispatch$"):
            with admission.controller_handoff(None, self.ledger):
                self.fail("A second controller cannot enter the admitted trial")
        controller.assert_not_called()

    def test_g4_lost_verification_read_neither_resubmits_nor_proves_success(self):
        def lose_reply(ctx, ledger):
            ledger.submit(self.trial.scope)
            raise EOFError

        initial = self.ledger.state()
        with (patch.object(admission, "disconnect", side_effect=lose_reply) as controller,
              patch.object(Ledger, "state", side_effect=[initial, sqlite3.OperationalError()]),
              self.assertRaisesRegex(Hold, "^controller-failed$")):
            with admission.controller_handoff(None, self.ledger):
                controller.assert_called_once()
                self.ledger.propose(self.trial.primary, 1)
        controller.assert_called_once()
        self.assertEqual(self.ledger.state().serial, 1)

    def test_g4_failed_read_with_no_commit_does_not_grant_the_monitor_authority(self):
        initial = self.ledger.state()
        with (patch.object(admission, "disconnect", side_effect=EOFError) as controller,
              patch.object(Ledger, "state", side_effect=[initial, sqlite3.OperationalError()]),
              self.assertRaisesRegex(Hold, "^controller-failed$")):
            with admission.controller_handoff(None, self.ledger):
                with self.assertRaisesRegex(Hold, "^fenced$"):
                    self.ledger.propose(self.trial.primary, 1)
        controller.assert_called_once()
        final = self.ledger.state()
        self.assertIsNone(final.submitted)
        self.assertEqual((final.serial, final.done), (0, 0))


class ProcessTest(unittest.TestCase):
    def test_g3_unexpected_primary_exit_after_no_notice_fails_only_after_recovery(self):
        plan, snapshot = sample(with_arm=True)
        trial = Trial.from_snapshot(plan, snapshot, realtime=True)
        binding = dict(provider="azure", attempt=trial.attempt, kit=plan["kit"])
        ledger = Ledger.create(self.enterContext(TemporaryDirectory()), trial)
        reader, writer = mp.get_context("spawn").Pipe(duplex=False)
        with reader, writer, patch.object(watch, "run_role", wrong_primary_exit):
            with self.assertRaisesRegex(Hold, "^primary-failed$"):
                watch.run(ledger, interrupted=True, lose_primary=True, recording=(binding, reader))
        state = ledger.state()
        self.assertEqual((state.epoch, state.done, state.serial), (2, len(trial.targets), len(trial.targets) + 1))
        self.assertEqual(state.reaper, trial.reaper)
        self.assertIsNone(state.receipt)
        self.assertIsNone(state.pending)
        self.assertGreaterEqual(state.changed, state.previous_expiry)
        first, last = state.observations
        self.assertGreaterEqual(last.issued - first.received, EMPTY_MS)
        self.assertLess(state.closed, trial.deadline)
        with self.assertRaises(Hold):
            ledger.submit(trial.scope)

    def test_g5_invalid_collector_notice_leaves_evidence_unknown_but_all_targets_recovered(self):
        import azure_windows as windows

        plan, snapshot = sample(with_arm=True)
        trial = Trial.from_snapshot(plan, snapshot, realtime=True)
        binding = dict(provider="azure", attempt=trial.attempt, kit=plan["kit"])
        ledger = Ledger.create(self.enterContext(TemporaryDirectory()), trial)
        reader, writer = mp.get_context("spawn").Pipe(duplex=False)
        with reader, writer:
            writer.send_bytes(windows.encode(dict(trial=windows.identity(binding), recording="a"*64,
                                                  windowsSha256="0"*64)))
            state, proof = watch.run(ledger, interrupted=False, recording=(binding, reader))
        self.assertIsNone(state.receipt)
        self.assertEqual(state.done, len(trial.targets))
        self.assertEqual(state.epoch, 1)
        self.assertLess(state.closed, trial.deadline)
        self.assertGreaterEqual(proof.observed_gap_ns, EMPTY_MS * 1_000_000)

    def test_g3_delayed_delivery_after_worker_exit_and_takeover_has_only_one_effect(self):
        self.assertEqual(drill("delayed-delivery"), (9, 218000))

    def test_g3_restarted_reaper_discards_unread_reply_and_observes_twice_again(self):
        self.assertEqual(drill("interrupted-scan"), (9, 249000))

    def test_g3_a_previous_reply_cannot_acknowledge_the_current_command(self):
        client, server = mp.Pipe()
        with client, server, ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(call, client, "delete", "one")
            old, action, args = server.recv()
            self.assertEqual((action, args), ("delete", ("one",)))
            server.send((old, "ok", "applied"))
            self.assertEqual(first.result(timeout=5), "applied")
            server.send((old, "ok", "applied"))
            second = pool.submit(call, client, "delete", "two")
            current, action, args = server.recv()
            self.assertNotEqual(current, old)
            self.assertEqual((action, args), ("delete", ("two",)))
            server.send((current, "hold", "fenced"))
            with self.assertRaisesRegex(Hold, "fenced"):
                second.result(timeout=5)
            self.assertFalse(server.poll())

    def test_g3_no_controller_or_ack_is_needed_after_dispatch(self):
        for case in ("primary-renewed", "delayed-command", "lost-response"):
            with self.subTest(case=case):
                self.assertEqual(drill(case), (9, 218000 if case == "lost-response" else 219000))


if __name__ == "__main__":
    unittest.main()
