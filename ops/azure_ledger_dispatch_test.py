"""#52. Local fault injection around the provider's delete call."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from azure_isolation_policy import Hold, timestamp
from azure_isolation_sample import sample
from azure_ledger import Delivery, EMPTY_MS, LEASE_MS, Ledger, Trial
from azure_ledger_drill import Fleet, read_reply
import azure_ledger_watch as watch


class LedgerDispatchTest(unittest.TestCase):
    def setUp(self):
        plan, snapshot = sample(with_arm=True)
        self.trial = Trial.from_snapshot(plan, snapshot, timestamp(snapshot["finishedAt"]))
        self.ledger = Ledger.create(self.enterContext(TemporaryDirectory()), self.trial)
        self.fleet = Fleet(self.ledger)
        self.ledger.submit(self.trial.scope)
        self.order = self.ledger.propose(self.trial.primary, 1)

    def execute(self, order):
        self.ledger.execute(self.trial.reaper, order, self.fleet)

    def take_over(self):
        self.ledger.advance(LEASE_MS)
        return self.ledger.takeover(self.trial.standby, 1)

    def defer_delivery(self):
        with patch.object(self.fleet, "delete", side_effect=TimeoutError) as send, self.assertRaises(TimeoutError):
            self.execute(self.order)
        send.assert_called_once()
        self.assertEqual(self.ledger.state().pending, self.order)
        self.assertFalse(self.fleet.calls)
        return send.call_args.args[0]

    def test_g3_proposal_or_unconfirmed_reservation_alone_cannot_delete(self):
        fake = Delivery(self.order, bytes(16))
        before = self.fleet.inventory()
        with self.assertRaisesRegex(Hold, "delivery"):
            self.fleet.delete(fake)
        self.assertEqual(self.ledger.state().proposal, self.order.operation)
        inventory = self.fleet.inventory

        def stop_during_last_read(request):
            if self.ledger.state().pending:
                with self.assertRaisesRegex(Hold, "delivery"):
                    self.fleet.delete(fake)
                raise EOFError
            return inventory(request)

        with patch.object(self.fleet, "inventory", stop_during_last_read), self.assertRaisesRegex(Hold, "inventory"):
            self.execute(self.order)
        self.assertIsNone(self.ledger.state().pending)
        self.assertEqual(self.fleet.arrivals, 2)
        self.assertFalse(self.fleet.history)
        self.assertEqual(self.fleet.inventory(), before)

    def test_g3_concurrent_copies_apply_once_even_if_acknowledgement_is_lost(self):
        message = self.defer_delivery()
        self.take_over()
        gate = Barrier(2, timeout=10)

        def deliver():
            gate.wait()
            try:
                self.fleet.delete(message)
                return "applied"
            except Hold as exc:
                return str(exc)

        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(deliver) for _ in range(2)]
            self.assertCountEqual([r.result(timeout=15) for r in requests], ["applied", "duplicate-delivery"])
        self.assertEqual(self.fleet.arrivals, 2)
        self.assertEqual(self.fleet.calls, [self.order])
        self.assertEqual(self.ledger.state().pending, self.order)
        self.ledger.reconcile(self.trial.reaper, self.fleet)
        self.assertEqual(self.ledger.state().done, 1)
        self.assertTrue(self.trial.matches(self.fleet.inventory(), 1))

    def test_g3_reappearing_target_is_preserved_on_replay_before_and_after_confirmation(self):
        message = self.defer_delivery()
        self.fleet.delete(message)
        for confirmed in (False, True):
            if confirmed:
                self.ledger.reconcile(self.trial.reaper, self.fleet)
            self.fleet.assets.insert(0, self.order.target)
            before = self.fleet.inventory()
            with self.subTest(confirmed=confirmed), self.assertRaises(Hold):
                self.fleet.delete(message)
            self.assertEqual(self.fleet.inventory(), before)
            self.assertEqual(self.fleet.calls, [self.order])
            self.fleet.assets.pop(0)

    def test_g4_ticket_and_order_are_bound_to_each_other_and_the_original_trial(self):
        message = self.defer_delivery()
        self.take_over()
        before = self.fleet.inventory()
        altered = [replace(self.order, target=target) for target in (*self.trial.retained, self.trial.targets[1])]
        altered.extend([replace(self.order, epoch=True), replace(self.order, serial=True),
                        replace(self.order, operation="other"), replace(self.order, scope="other"),
                        self.trial.order(self.trial.standby, 2, 0, self.order.serial + 1)])
        invalid = [self.order, None, replace(message, ticket=None), replace(message, ticket=bytes(16)),
                   replace(message, ticket=message.ticket[:-1]), replace(message, order=None),
                   *(replace(message, order=order) for order in altered)]
        for i, item in enumerate(invalid):
            with self.subTest(i=i), self.assertRaisesRegex(Hold, "delivery"):
                self.fleet.delete(item)
        self.assertEqual(self.fleet.inventory(), before)
        self.assertFalse(self.fleet.history)
        self.assertEqual(self.ledger.state().pending, self.order)
        self.fleet.delete(message)
        self.ledger.reconcile(self.trial.reaper, self.fleet)
        self.assertEqual(self.fleet.calls, [self.order])

    def test_g4_delivery_cannot_delete_when_resources_change_after_dispatch(self):
        message = self.defer_delivery()
        initial = self.fleet.assets.copy()
        other = replace(self.order.target, owner="different")
        for assets in ([replace(self.order.target, incarnation="new"), *initial[1:]],
                       [replace(self.order.target, incarnation=[]), *initial[1:]],
                       [other, *initial[1:]], [*initial, other], initial[1:], initial[:-1],
                       [*initial[:-1], initial[0]]):
            self.fleet.assets = assets
            before = self.fleet.inventory()
            with self.assertRaisesRegex(Hold, "delivery-inventory"):
                self.fleet.delete(message)
            self.assertEqual(self.fleet.inventory(), before)
        self.assertFalse(self.fleet.calls)
        self.assertFalse(self.fleet.history)
        with self.assertRaisesRegex(Hold, "unresolved"):
            self.ledger.reconcile(self.trial.reaper, self.fleet)
        self.assertEqual(self.ledger.state().pending, self.order)
        with self.assertRaisesRegex(Hold, "lookup-only"):
            self.ledger.propose(self.trial.primary, 1)

    def test_g5_missing_ledger_at_delivery_cannot_be_recreated_to_accept_the_order(self):
        message = self.defer_delivery()
        self.ledger.file.rename(self.ledger.file.with_suffix(".previous"))
        before = self.fleet.inventory()
        with self.assertRaisesRegex(Hold, "delivery-ledger"):
            self.fleet.delete(message)
        self.assertFalse(self.ledger.file.exists())
        Ledger.create(self.ledger.file.parent, self.trial)
        with self.assertRaisesRegex(Hold, "ledger-replaced"):
            self.fleet.delete(message)
        self.assertEqual(self.fleet.inventory(), before)
        self.assertFalse(self.fleet.calls)

    def change_pin(self):
        with closing(sqlite3.connect(self.ledger.file)) as db, db:
            db.execute("UPDATE operations SET delivery=zeroblob(32)")

    def test_g5_changed_delivery_pin_does_not_clear_pending_or_let_an_old_request_through(self):
        message = self.defer_delivery()
        before = self.fleet.inventory()
        self.change_pin()
        with self.assertRaisesRegex(Hold, "delivery"):
            self.fleet.delete(message)
        self.assertEqual(self.fleet.inventory(), before)
        self.assertFalse(self.fleet.history)
        self.assertEqual(self.ledger.state().pending, self.order)

    def test_g5_an_empty_delivery_pin_in_storage_is_not_a_reason_to_poll_history(self):
        self.defer_delivery()
        self.change_pin()
        with self.assertRaisesRegex(Hold, "unresolved"):
            self.ledger.reconcile(self.trial.reaper, self.fleet)
        self.assertFalse(self.fleet.lookups)
        self.assertEqual(self.ledger.state().pending, self.order)

    def test_g5_changed_pin_while_checking_inventory_cannot_confirm_or_dispatch_again(self):
        message = self.defer_delivery()
        self.fleet.delete(message)
        inventory = self.fleet.inventory

        def alter_after_lookup(query):
            snapshot = inventory(query)
            self.change_pin()
            return snapshot

        with patch.object(self.fleet, "inventory", alter_after_lookup), self.assertRaisesRegex(Hold, "unresolved"):
            self.ledger.reconcile(self.trial.reaper, self.fleet)
        self.assertEqual(self.ledger.state().pending, self.order)
        self.assertEqual(self.ledger.state().done, 0)
        self.take_over()
        with self.assertRaisesRegex(Hold, "lookup-only"):
            self.ledger.propose(self.trial.standby, 2)
        with self.assertRaisesRegex(Hold, "unresolved"):
            self.ledger.reconcile(self.trial.reaper, self.fleet)
        self.assertEqual(self.fleet.calls, [self.order])
        self.assertTrue(self.trial.matches(inventory(), 1))

    def test_g5_confirmation_and_delivery_must_still_match_when_reopened(self):
        self.execute(self.order)
        self.assertEqual(self.ledger.state().done, 1)
        self.change_pin()
        with self.assertRaisesRegex(Hold, "confirmation"):
            self.ledger.propose(self.trial.primary, 1)
        self.assertEqual(self.fleet.calls, [self.order])

    def test_g3_second_inventory_disconnect_leaves_no_dispatch_authority(self):
        self.assert_final_inventory_failure_prevents_delete(ConnectionError)

    def test_g3_second_inventory_eof_leaves_no_dispatch_authority(self):
        self.assert_final_inventory_failure_prevents_delete(EOFError)

    def test_g3_unreadable_inventory_revokes_the_order_even_for_the_same_monitor(self):
        inventory = self.fleet.inventory
        current = self.order
        old = []
        for fail_at in (1, 2):
            with self.subTest(fail_at=fail_at):
                reads = []

                def fail(*args):
                    reads.append(args)
                    if len(reads) == fail_at:
                        raise TimeoutError
                    return inventory(*args)

                with patch.object(self.fleet, "inventory", fail), self.assertRaisesRegex(Hold, "inventory"):
                    self.execute(current)
                self.assertEqual(len(reads), fail_at)
                state = self.ledger.state()
                self.assertIsNone(state.pending)
                self.assertIsNone(state.proposal)
                old.append(current)
                current = self.ledger.propose(self.trial.primary, 1)
                self.assertEqual(self.ledger.propose(self.trial.primary, 1), current)
                for stale in old:
                    self.assertNotEqual(stale.operation, current.operation)
                    with self.assertRaises(Hold):
                        self.execute(stale)
                    self.assertEqual(self.ledger.state().proposal, current.operation)
                self.assertFalse(self.fleet.calls)
        self.execute(current)
        self.assertEqual(self.fleet.calls, [current])
        self.assertEqual(self.ledger.state().done, 1)

    def assert_final_inventory_failure_prevents_delete(self, failure):
        inventory = self.fleet.inventory
        scans = 0

        def fail_final_inventory(*args, **kwargs):
            nonlocal scans
            scans += 1
            if scans == 2:
                raise failure
            return inventory(*args, **kwargs)

        before = inventory()
        with patch.object(self.fleet, "delete", wraps=self.fleet.delete) as delete:
            with patch.object(self.fleet, "inventory", side_effect=fail_final_inventory):
                with self.assertRaises((Hold, OSError, EOFError)):
                    self.execute(self.order)
            self.assertEqual(scans, 2)
            delete.assert_not_called()
            self.assertEqual(inventory(), before)
            state = self.ledger.state()
            self.assertIsNone(state.pending)
            self.assertIsNone(state.proposal)
            self.assertEqual(state.done, 0)

            with self.assertRaises(Hold):
                self.execute(self.order)
            epoch = self.take_over()
            current = self.ledger.propose(self.trial.standby, epoch)
            self.assertEqual(current.target, self.order.target)
            self.assertNotEqual(current.operation, self.order.operation)
            with self.assertRaises(Hold):
                self.execute(self.order)
            delete.assert_not_called()

            self.execute(current)
            delete.assert_called_once()
            self.assertEqual(delete.call_args.args[0].order, current)
        self.assertEqual(self.fleet.assets, list(self.trial.targets[1:] + self.trial.retained))
        self.assertEqual(self.ledger.state().done, 1)
        self.assertIsNone(self.ledger.state().pending)

    def test_g5_lost_delete_response_preserves_pending_without_resend(self):
        delete = self.fleet.delete

        def delete_then_disconnect(order):
            delete(order)
            raise ConnectionError

        with patch.object(self.fleet, "delete", side_effect=delete_then_disconnect):
            with self.assertRaises((Hold, OSError, EOFError)):
                self.execute(self.order)
        self.assert_pending_until_inventory_and_history_agree()

    def test_g5_failed_history_read_after_delete_preserves_pending_without_resend(self):
        with patch.object(self.fleet, "lookup", side_effect=EOFError) as lookup:
            with self.assertRaises((Hold, OSError, EOFError)):
                self.execute(self.order)
        lookup.assert_called_once_with(self.order.operation)
        self.assert_pending_until_inventory_and_history_agree()

    def assert_pending_until_inventory_and_history_agree(self):
        self.assert_pending_and_sent_once()
        epoch = self.take_over()
        with patch.object(self.fleet, "delete", wraps=self.fleet.delete) as delete:
            with self.assertRaises(Hold):
                self.execute(self.order)
            with self.assertRaises(Hold):
                self.ledger.propose(self.trial.standby, epoch)
            with patch.object(self.fleet, "lookup", side_effect=ConnectionError):
                with self.assertRaises((Hold, OSError, EOFError)):
                    self.ledger.reconcile(self.trial.reaper, self.fleet)
            self.assert_pending_and_sent_once()

            # An exact receipt cannot confirm removal while the target is still visible.
            self.fleet.assets.insert(0, self.order.target)
            with self.assertRaises(Hold):
                self.ledger.reconcile(self.trial.reaper, self.fleet)
            self.assert_pending_and_sent_once()
            self.fleet.assets.remove(self.order.target)

            with patch.object(self.fleet, "lookup", return_value=None):
                with self.assertRaises(Hold):
                    self.ledger.reconcile(self.trial.reaper, self.fleet)
            self.assert_pending_and_sent_once()

            self.ledger.reconcile(self.trial.reaper, self.fleet)
            delete.assert_not_called()
        self.assertEqual(self.fleet.calls, [self.order])
        self.assertEqual(self.ledger.state().done, 1)
        self.assertIsNone(self.ledger.state().pending)

    def assert_pending_and_sent_once(self):
        state = self.ledger.state()
        self.assertEqual(state.pending, self.order)
        self.assertEqual(state.done, 0)
        self.assertEqual(self.fleet.calls, [self.order])


class AutonomousReadTest(unittest.TestCase):
    def setUp(self):
        plan, snapshot = sample(with_arm=True)
        self.trial = Trial.from_snapshot(plan, snapshot, timestamp(snapshot["finishedAt"]))
        self.db = Ledger.create(self.enterContext(TemporaryDirectory()), self.trial)
        self.fleet = Fleet(self.db)
        self.db.submit(self.trial.scope)
        self.db.heartbeat(self.trial.primary, 1)
        self.order = self.db.propose(self.trial.primary, 1)
        self.elapsed = 0
        self.delays = []
        self.enterContext(patch.object(watch, "monotonic", lambda: self.elapsed / 1000))
        self.enterContext(patch.object(watch, "monotonic_ns", lambda: self.elapsed * 1_000_000))
        self.enterContext(patch.object(watch, "sleep", self.tick))

    def tick(self, seconds):
        self.delays.append(seconds)
        ms = max(1, round(seconds * 1000))
        if self.db.state().first is not None:
            ms = max(ms, EMPTY_MS)
        self.elapsed += ms
        self.db.advance(ms)
        s = self.db.state()
        if s.epoch == 1 and s.now >= s.until:
            self.db.takeover(self.trial.standby, 1)
            s = self.db.state()
        worker = self.trial.primary if s.epoch == 1 else self.trial.standby
        self.db.heartbeat(worker, s.epoch)
        if s.pending is None and s.proposal is None and s.done < len(self.trial.targets):
            self.db.propose(worker, s.epoch)

    def recover(self, seconds=120):
        return watch.recover(self.db, seconds, self.fleet, self.trial.reaper)

    def assert_closed_once(self):
        state = self.db.state()
        self.assertIsNone(state.pending)
        self.assertLess(state.closed, self.trial.deadline)
        self.assertGreaterEqual(state.closed - state.first, EMPTY_MS)
        self.assertEqual(self.fleet.arrivals, len(self.trial.targets))
        self.assertEqual(tuple(order.target for order in self.fleet.calls), self.trial.targets)
        self.assertEqual(tuple(self.fleet.assets), self.trial.retained)

    def test_g3_disconnect_before_send_retires_the_order_and_uses_a_fresh_proposal(self):
        inventory = self.fleet.inventory
        reads = 0

        def interrupted(request):
            nonlocal reads
            reads += 1
            if reads in (1, 3):
                raise EOFError
            return inventory(request)

        with patch.object(self.fleet, "inventory", interrupted):
            proof = self.recover()
        self.assertEqual(proof.cancelled, 2)
        self.assertEqual(self.fleet.calls[0].serial, self.order.serial + 2)
        self.assertNotIn(self.order, self.fleet.calls)
        self.assert_closed_once()

    def test_g3_expiry_during_inventory_needs_no_advance_notice_of_the_handoff(self):
        inventory = self.fleet.inventory

        def delayed(request):
            result = inventory(request)
            if self.db.state().pending == self.order:
                self.db.advance(LEASE_MS)
                self.elapsed += LEASE_MS
            return result

        with patch.object(self.fleet, "inventory", delayed):
            proof = self.recover()
        self.assertEqual(proof.stale, self.order.operation)
        self.assertTrue(all(order.worker == self.trial.standby for order in self.fleet.calls))
        self.assert_closed_once()

    def test_g1_expired_monitor_cannot_act_without_a_standby_claim(self):
        self.db.advance(LEASE_MS)

        def no_monitor(seconds):
            self.elapsed += round(seconds * 1000)

        with patch.object(watch, "sleep", no_monitor), self.assertRaisesRegex(Hold, "watch-timeout"):
            self.recover(1)
        self.assertEqual(self.db.state().epoch, 1)
        self.assertIsNone(self.db.state().pending)
        self.assertEqual(self.fleet.arrivals, 0)

    def test_g1_replaced_reaper_cannot_poll_or_reissue_on_behalf_of_its_successor(self):
        with patch.object(self.fleet, "delete", side_effect=TimeoutError) as send, self.assertRaises(TimeoutError):
            self.db.execute(self.trial.reaper, self.order, self.fleet)
        successor = self.db.restart_reaper(self.trial.reaper)
        self.fleet.delete(send.call_args.args[0])
        with self.assertRaisesRegex(Hold, "not-reaper"):
            self.recover()
        self.assertFalse(self.fleet.lookups)
        self.assertEqual(self.db.state().pending, self.order)
        watch.recover(self.db, 120, self.fleet, successor)
        self.assertEqual(self.fleet.lookups[0], self.order.operation)
        self.assert_closed_once()

    def test_g3_delete_reply_lost_then_delayed_history_and_confirmation_read_use_lookup_only(self):
        inventory, send, lookup = self.fleet.inventory, self.fleet.delete, self.fleet.lookup
        attempts = 0

        def delete(message):
            send(message)
            if message.order == self.order:
                raise ConnectionResetError

        def history(operation):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise TimeoutError
            if attempts == 2:
                return None
            return lookup(operation)

        def read(request):
            if attempts == 3:
                raise EOFError
            return inventory(request)

        with patch.object(self.fleet, "delete", delete), patch.object(self.fleet, "lookup", history), \
                patch.object(self.fleet, "inventory", read):
            proof = self.recover()
        self.assertEqual((proof.lost, proof.unconfirmed, proof.cancelled), (self.order.operation, 3, 0))
        self.assertEqual(self.fleet.calls[0], self.order)
        self.assert_closed_once()

    def test_g4_failed_second_empty_read_requires_two_more_observations(self):
        inventory = self.fleet.inventory
        scans = []

        def read(request):
            state = self.db.state()
            if state.scan is not None:
                scans.append((request, state.now))
                if len(scans) == 2:
                    raise ConnectionError
            return inventory(request)

        with patch.object(self.fleet, "inventory", read):
            self.assertEqual(self.recover().reset_scans, 1)
        self.assertEqual(len(scans), 4)
        self.assertEqual([(o.request, o.issued) for o in self.db.state().observations], scans[2:])
        self.assert_closed_once()

    def move_to_standby(self):
        state = self.db.state()
        self.assertEqual(state.epoch, 1)
        advance = max(0, state.until - state.now)
        self.db.advance(advance)
        self.elapsed += advance
        self.db.takeover(self.trial.standby, 1)

    def assert_standby_scans(self, proof, reads):
        state = self.db.state()
        self.assertEqual(proof.reset_scans, 1)
        self.assertGreaterEqual(proof.observed_gap_ns, EMPTY_MS * 1_000_000)
        self.assertEqual(state.reaper, self.trial.reaper)
        self.assertEqual(state.epoch, 2)
        self.assertEqual([o.request for o in state.observations], reads[-2:])
        self.assertGreaterEqual(state.observations[0].issued, state.changed)
        self.assertGreaterEqual(state.observations[1].issued - state.observations[0].received, EMPTY_MS)
        self.assert_closed_once()

    def test_g2_handoff_just_before_second_scan_does_not_count_as_late(self):
        observe, inventory = Ledger.observe, self.fleet.inventory
        reads = []

        def begin(db, *args, **kwargs):
            if db.state().epoch == 1 and db.state().first is not None:
                self.move_to_standby()
            return observe(db, *args, **kwargs)

        def read(request):
            if self.db.state().scan:
                reads.append(request)
            return inventory(request)

        with patch.object(Ledger, "observe", begin), patch.object(self.fleet, "inventory", read):
            proof = self.recover(180)
        self.assertEqual(len(reads), 3)
        self.assert_standby_scans(proof, reads)

    def during_scan(self, position, fault=None, replace_reaper=False, remaining=None):
        inventory = self.fleet.inventory
        reads = []

        def read(request):
            result = inventory(request)
            if self.db.state().scan:
                reads.append(request)
                if len(reads) == position:
                    if remaining is not None:
                        wait = self.trial.deadline - self.db.state().now - remaining
                        self.db.advance(wait)
                        self.elapsed += wait
                    self.move_to_standby()
                    if replace_reaper:
                        self.db.restart_reaper(self.trial.reaper)
                    if fault:
                        raise fault
            return result

        self.enterContext(patch.object(self.fleet, "inventory", read))
        return reads

    def test_g1_handoff_during_first_scan_needs_two_fresh_replies_without_restart(self):
        reads = self.during_scan(1)
        proof = self.recover(180)
        self.assertEqual(len(reads), 3)
        self.assert_standby_scans(proof, reads)

    def test_g3_handoff_during_second_scan_discards_both_old_observations(self):
        reads = self.during_scan(2)
        proof = self.recover(180)
        self.assertEqual(len(reads), 4)
        self.assert_standby_scans(proof, reads)

    def test_g3_lost_reply_during_handoff_can_only_repeat_empty_checks(self):
        reads = self.during_scan(2, TimeoutError)
        proof = self.recover(180)
        self.assertEqual(len(reads), 4)
        self.assert_standby_scans(proof, reads)

    def test_g4_handoff_cannot_mask_a_denied_inventory(self):
        reads = self.during_scan(2, PermissionError)
        with self.assertRaisesRegex(Hold, "^incomplete-scan$"):
            self.recover(180)
        self.assertEqual(len(reads), 2)
        self.assertIsNone(self.db.state().closed)
        self.assertFalse(self.db.state().observations)

    def test_g4_simultaneous_reaper_change_fences_the_old_reader_even_on_timeout(self):
        reads = self.during_scan(1, TimeoutError, replace_reaper=True)
        with self.assertRaisesRegex(Hold, "^stale-scan$"):
            self.recover(180)
        self.assertEqual(len(reads), 1)
        self.assertIsNone(self.db.state().closed)
        self.assertFalse(self.db.state().observations)

    def test_g2_handoff_cannot_extend_the_deadline_to_fit_the_new_pair(self):
        reads = self.during_scan(2, remaining=EMPTY_MS)
        with self.assertRaisesRegex(Hold, "^late$"):
            self.recover(1801)
        state = self.db.state()
        self.assertGreaterEqual(state.closed, self.trial.deadline)
        self.assertEqual(len(reads), 4)
        self.assertEqual([o.request for o in state.observations], reads[2:])
        self.assertEqual(self.fleet.arrivals, len(self.trial.targets))

    def test_g4_permission_denial_and_incomplete_inventory_do_not_authorize_a_retry(self):
        for defect in (PermissionError(), replace(self.fleet.inventory(), complete=False)):
            def read(request):
                if isinstance(defect, Exception):
                    raise defect
                return replace(defect, request=request)

            self.db.propose(self.trial.primary, 1)
            with self.subTest(defect=type(defect).__name__), patch.object(self.fleet, "inventory", read), \
                    self.assertRaisesRegex(Hold, "^inventory$"):
                self.recover()
            self.assertFalse(self.fleet.arrivals)
            self.assertFalse(self.delays)

    def test_g4_contradictory_history_is_not_treated_as_a_delayed_reply(self):
        with patch.object(self.fleet, "lookup", return_value=self.order), self.assertRaisesRegex(Hold, "unresolved"):
            self.recover()
        self.assertEqual(self.fleet.calls, [self.order])
        self.assertEqual(self.db.state().pending, self.order)
        self.assertFalse(self.delays)

    def test_g4_conflicting_receipt_is_rejected_before_a_lost_inventory_can_mask_it(self):
        lookup, inventory = self.fleet.lookup, self.fleet.inventory

        def changed(operation):
            receipt = lookup(operation)
            if len(self.fleet.lookups) == 1:
                return replace(receipt, pin=bytes(32))
            return receipt

        def interrupted(request):
            if len(self.fleet.lookups) == 1:
                raise EOFError
            return inventory(request)

        with patch.object(self.fleet, "lookup", changed), patch.object(self.fleet, "inventory", interrupted), \
                self.assertRaisesRegex(Hold, "unresolved"):
            self.recover()
        self.assertEqual(self.fleet.lookups, [self.order.operation])
        self.assertEqual(self.db.state().pending, self.order)
        self.assertFalse(self.delays)

    def test_g5_permanent_history_loss_limits_polling_and_preserves_the_unconfirmed_delete(self):
        with patch.object(self.fleet, "lookup", return_value=None) as lookups, \
                self.assertRaisesRegex(Hold, "reaper-timeout"):
            self.recover(12)
        self.assertEqual(self.elapsed, 12000)
        self.assertGreater(lookups.call_count, 1)
        self.assertLess(lookups.call_count, 12)
        self.assertEqual(self.fleet.calls, [self.order])
        state = self.db.state()
        self.assertEqual((state.pending, state.done, state.closed), (self.order, 0, None))
        with self.assertRaisesRegex(Hold, "lookup-only"):
            self.db.propose(self.trial.primary, 1)

    def test_g5_expired_reply_wait_never_reads_a_late_message(self):
        with self.assertRaises(TimeoutError):
            read_reply(None, "expired", 0)


if __name__ == "__main__":
    unittest.main()
