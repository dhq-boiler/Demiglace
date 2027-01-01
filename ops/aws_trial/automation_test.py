"""G1–G5 offline acceptance. These fixtures have no AWS connection, CLI profiles or deployment hooks."""

import socket
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
from threading import Barrier, Lock
from unittest.mock import patch

import automation
import handlers
from authority import HOME, JST, Contended, Refused, Trial, grant, revoke

NOW = int(datetime(2027, 1, 10, 12, tzinfo=JST).timestamp())
JOB = "a" * 32
PIN = "b" * 64
APPROVAL = "c" * 32
NEXT = "d" * 32
TERMS = {
    "action": "grant",
    "id": APPROVAL,
    "release": PIN,
    "count": 3,
    "start": NOW,
    "end": NOW + 3600,
    "budget": 300,
    "perAttempt": 100,
    "otherYen": 2700,
    "asOf": NOW,
    "through": NOW + 3600,
    "reservedExclusively": True,
    "mode": "wpf",
}
REQUEST = {"job": JOB, "grant": APPROVAL, "release": PIN, "action": "submit"}
IDS = {"vm": "i-" + "0" * 17, "disk": "vol-" + "1" * 17, "nic": "eni-" + "2" * 17}


class Store:
    def __init__(self):
        self.rows = {}
        self.lock = Lock()

    def get(self, key):
        with self.lock:
            return deepcopy(self.rows.get(key, {"version": 0}))

    def save(self, changes, checks=None):
        with self.lock:
            for key, row in {**changes, **(checks or {})}.items():
                if self.rows.get(key, {"version": 0})["version"] != row["version"]:
                    raise Contended()
            for key, row in changes.items():
                self.rows[key] = deepcopy(dict(row, version=row["version"] + 1))


class Fixture:
    def __init__(self):
        self.log = []
        self.lost = set()
        self.yen = 100
        self.stack = "ready"
        self.state = "absent"
        self.received = False
        self.closed = "complete"
        self.status = "observed"

    def put(self, name):
        self.log.append(name)
        if name in self.lost:
            raise TimeoutError("ambiguous response")

    def plan(self, row):
        self.put("quote")
        return {"yen": self.yen, "priced": row["start"]}

    def check_guard(self, row):
        self.put("guard")

    def create(self, row):
        self.put("create")
        return "unique-id"

    def identify(self, row):
        return self.stack, "unique-id", {"VPC": "fixed"}

    def inventory(self, row):
        self.put("scan")
        return self.state, IDS if self.state != "absent" else None

    def check_reaper_policy(self, row):
        self.put("simulate")

    def check_reaper_session(self, row):
        self.put("assume")

    def stage(self, row):
        self.put("stage")
        return {"max": 1}, "pin"

    def send(self, args):
        if args != {"max": 1}:
            raise AssertionError("max count")
        self.state = "live"
        self.put("run")

    def protect_result(self, row):
        if self.received:
            self.put("readback")
            return PIN

    def check_reclaim(self, row, action):
        self.put("dry-" + action)

        def request():
            self.state = "empty"
            self.put(action)

        return request

    def preserve(self, row):
        self.put("protect")
        if self.received:
            return {"result": self.status, "received": PIN, "receipt": PIN}
        return {"result": "unconfirmed", "receipt": PIN}

    def empty(self, row):
        if "proof" not in row:
            raise AssertionError("unsealed")
        self.put("empty")

    def before_delete(self, row, rollback):
        self.put("rollback-check" if rollback else "verify")

    def delete_stack(self, row):
        self.put("delete")

    def deletion(self, row):
        self.put("history")
        return self.closed


class Scenario(unittest.TestCase):
    def setUp(self):
        blocker = patch.object(socket.socket, "connect", side_effect=AssertionError("offline only"))
        blocker.start()
        self.addCleanup(blocker.stop)
        self.clock = NOW
        self.store = Store()
        self.trial = self.job()
        self.cloud = Fixture()

    def job(self, job=JOB):
        return Trial(self.store, job, PIN, lambda: self.clock)

    def open(self, **terms):
        grant(self.store, PIN, dict(TERMS, **terms), self.clock)
        return self.trial.book(APPROVAL)

    def tick(self, seconds=0):
        self.clock += seconds
        return automation.tick(self.trial, self.cloud)

    def prepare(self, **terms):
        self.open(**terms)
        self.assertEqual(self.tick(), "setup")
        automation.work(self.trial, self.cloud, "setup")
        self.assertEqual(self.tick(15), "launch")

    def start(self, **terms):
        self.prepare(**terms)
        automation.work(self.trial, self.cloud, "launch")
        self.assertEqual(self.tick(15), "wait")

    def finish(self):
        self.assertEqual(self.tick(30), "wait")
        self.assertEqual(self.tick(1), "done")
        return self.trial.read()


class Permissions(Scenario):
    def test_g1_machine_cannot_change_terms_script_or_target(self):
        for extra in (
            {"action": "grant"},
            {"action": "recover"},
            {"action": "ledger"},
            {"action": "revoke"},
            {"ami": "mine"},
            {"template": "x"},
            {"account": "other"},
            {"release": "a" * 64},
            {"script": "anything"},
            {"budget": 99},
            {"job": "../trial"},
            {"region": "us-east-1"},
        ):
            with self.subTest(extra=extra), self.assertRaises(Refused):
                handlers.dispatch(self.store, PIN, dict(REQUEST, **extra))
        self.assertFalse(self.store.rows)

    def test_g2_wrong_release_missing_owner_and_invalid_grants(self):
        with self.assertRaises(Refused):
            self.trial.book(APPROVAL)
        for patch_ in (
            {"otherYen": -1},
            {"budget": True},
            {"perAttempt": 0},
            {"perAttempt": 501, "budget": 501, "otherYen": 0},
            {"count": 0},
            {"release": "e" * 64},
            {"through": NOW + 3599},
            {"count": 1.5},
            {"end": NOW + 1799},
            {"asOf": NOW - 900},
            {"asOf": NOW + 1},
            {"otherYen": 2701},
            {"mode": "live"},
            {"reservedExclusively": False},
        ):
            with self.subTest(case=patch_), self.assertRaises(Refused):
                grant(self.store, PIN, dict(TERMS, **patch_), self.clock)
        self.assertFalse(self.store.rows)

    def test_g2_500_and_3000_are_inclusive(self):
        row = self.open(perAttempt=500, budget=500, otherYen=2500)
        self.assertEqual((row["monthTotal"], row["charge"]), (3000, 500))

    def test_g2_explicit_start_and_entire_recovery_window(self):
        grant(self.store, PIN, dict(TERMS, start=NOW + 5), NOW)
        for at in (NOW + 4, NOW + 1801, NOW + 3600):
            self.clock = at
            with self.assertRaises(Refused):
                self.trial.book(APPROVAL)
        self.clock = NOW + 1800
        self.assertEqual(self.trial.book(APPROVAL)["deadline"], TERMS["end"])

    def test_g2_jst_month_rollover_requires_new_snapshot(self):
        now = int(datetime(2027, 1, 31, 23, 30, tzinfo=JST).timestamp())
        with self.assertRaisesRegex(Refused, "month"):
            grant(self.store, PIN, dict(TERMS, start=now, end=now + 1800, asOf=now, through=now + 1800), now)

    def test_g2_limit_survives_reissue_and_replaying_grant_id_fails(self):
        self.open()
        revoke(self.store, APPROVAL, NOW)
        self.assertEqual(self.tick(), "done")
        with self.assertRaisesRegex(Refused, "month-budget"):
            grant(self.store, PIN, dict(TERMS, id=NEXT, otherYen=0), NOW)
        with self.assertRaises(Contended):
            grant(self.store, PIN, dict(TERMS, budget=200), NOW)
        grant(self.store, PIN, dict(TERMS, id=NEXT, budget=200), NOW)
        with self.assertRaisesRegex(Refused, "replayed"):
            self.trial.book(NEXT)
        self.assertEqual(self.job(NEXT).book(NEXT)["monthTotal"], 2900)

    def test_g2_count_and_budget_exhaust_independently(self):
        for change, error in (({"count": 1}, "count"), ({"budget": 199}, "grant-budget")):
            self.store = Store()
            self.trial = self.job()
            self.open(**change)
            self.trial.stop()
            self.assertEqual(self.tick(), "done")
            with self.assertRaisesRegex(Refused, error):
                self.job(NEXT).book(APPROVAL)

    def test_g2_atomic_slot_while_two_requests_compete(self):
        grant(self.store, PIN, TERMS, NOW)
        barrier = Barrier(2)
        get = self.store.get

        def sync(key):
            snap = get(key)
            if key == HOME:
                barrier.wait(timeout=3)
            return snap

        def contend(job):
            try:
                return self.job(job).book(APPROVAL)["job"]
            except Contended:
                return None

        with patch.object(self.store, "get", side_effect=sync), ThreadPoolExecutor(2) as pool:
            winners = list(pool.map(contend, [JOB, NEXT]))
        self.assertEqual(winners.count(None), 1)
        home = get(HOME)
        self.assertIn(home["busy"], winners)
        self.assertEqual((home["committed"], home["used"]), (100, 1))

    def test_g2_stop_racing_with_worker_prevents_the_send(self):
        self.prepare()
        original = self.cloud.stage

        def deny(row):
            revoke(self.store, APPROVAL, self.clock)
            return original(row)

        with patch.object(self.cloud, "stage", side_effect=deny):
            automation.work(self.trial, self.cloud, "launch")
        self.assertNotIn("run", self.cloud.log)
        self.assertFalse(self.trial.read().get("sent"))

    def test_g2_approval_covers_multiple_jobs_but_never_concurrent(self):
        self.open()
        with self.assertRaisesRegex(Refused, "busy"):
            self.job(NEXT).book(APPROVAL)
        self.trial.stop()
        self.tick()
        new = self.job(NEXT).book(APPROVAL)
        self.assertEqual(new["number"], 2)
        self.assertEqual(self.store.get(HOME)["held"], 200)

    def test_g2_quote_over_owner_ceiling_does_not_create_stack(self):
        self.cloud.yen = 101
        self.open()
        self.assertEqual(self.tick(), "setup")
        automation.work(self.trial, self.cloud, "setup")
        self.assertEqual(self.tick(), "done")
        self.assertEqual(self.trial.read()["verdict"], "price")
        self.assertEqual(self.cloud.log, ["quote", "guard"])


class Lifecycle(Scenario):
    def test_g4_cancel_during_sealing_invalidates_the_observation_and_prevents_resend(self):
        self.start()
        self.cloud.received = True

        def cancel(row):
            self.trial.stop()
            return PIN

        with patch.object(self.cloud, "protect_result", cancel):
            self.assertEqual(self.tick(), "wait")
            self.assertNotIn("terminate", self.cloud.log)
        self.tick()
        self.tick(1)
        row = self.finish()
        self.assertEqual(row["terminate"]["reason"], "stopped")
        self.assertEqual(row["verdict"], "unconfirmed")
        self.assertEqual(self.cloud.log.count("terminate"), 1)

    def test_g4_crossing_the_reserve_boundary_during_sealing_prioritizes_reclaim(self):
        self.start()
        self.clock = NOW + 1469

        def slow(row):
            self.clock += 1
            return PIN

        with patch.object(self.cloud, "protect_result", slow):
            self.tick()
        self.assertEqual(self.trial.read()["terminate"], dict(at=NOW + 1470, reason="deadline"))
        self.assertEqual(self.cloud.log.count("terminate"), 1)

    def test_g4_invalid_or_unavailable_evidence_does_not_block_protective_shutdown(self):
        self.start()
        with patch.object(self.cloud, "protect_result", return_value=True):
            self.tick(60)
            self.assertEqual(self.trial.read()["halt"], "invalid-evidence")
            self.assertNotIn("terminate", self.cloud.log)
            self.tick(1)
        self.assertEqual(self.trial.read()["terminate"]["reason"], "safety")
        self.tick()
        self.assertEqual(self.finish()["verdict"], "unconfirmed")

    def test_g2_missing_readback_blocks_ordinary_termination_until_recovery(self):
        self.start()
        self.cloud.received = True
        self.cloud.lost.add("readback")
        self.tick(1)
        self.assertNotIn("terminate", self.cloud.log)
        self.assertNotIn("terminate", self.trial.read())
        self.cloud.lost.clear()
        self.trial = self.job()
        self.tick(10)
        self.assertEqual(self.trial.read()["terminate"]["evidence"], PIN)
        self.tick()
        self.assertEqual(self.finish()["verdict"], "observed")
        for action in ("run", "terminate", "delete"):
            self.assertEqual(self.cloud.log.count(action), 1)

    def test_g4_readback_failure_cannot_delay_deadline_or_produce_confirmed_success(self):
        self.start()
        self.cloud.received = True
        self.cloud.lost.add("readback")
        self.clock = NOW + 1470
        self.tick()
        self.assertNotIn("readback", self.cloud.log)
        self.assertEqual(self.trial.read()["terminate"]["reason"], "deadline")
        self.tick(1)
        result = self.finish()
        self.assertEqual(result["verdict"], "unconfirmed")
        self.assertEqual(result["proof"]["received"], PIN)
        self.assertLess(result["finished"], result["deadline"])

    def test_g4_mismatched_post_termination_evidence_prevents_source_cleanup(self):
        self.start()
        self.cloud.received = True
        self.tick()
        self.tick(1)
        with patch.object(self.cloud, "preserve", return_value=dict(result="observed", received="d"*64, receipt=PIN)):
            self.assertEqual(self.tick(30), "hold")
        self.assertNotIn("empty", self.cloud.log)
        self.assertNotIn("delete", self.cloud.log)
        self.assertEqual(self.store.get(HOME)["busy"], JOB)

    def test_g3_recheck_ten_minute_boundary_after_inventory(self):
        self.open(mode="rehearsal")
        self.assertEqual(self.tick(), "setup")
        automation.work(self.trial, self.cloud, "setup")

        def slow_scan(row):
            self.clock += 1
            return "absent", None

        with patch.object(self.cloud, "inventory", side_effect=slow_scan):
            self.assertEqual(self.tick(599), "wait")
        row = self.trial.read()
        self.assertEqual(row["phase"], "draining")
        self.assertEqual(row["fault"], "preflight-timeout")
        self.assertNotIn("armed", row)
        self.assertNotIn("run", self.cloud.log)

    def test_g2_g4_preflight_unknown_inventory_cannot_authorize_or_delete(self):
        self.open()
        self.assertEqual(self.tick(), "setup")
        automation.work(self.trial, self.cloud, "setup")
        self.cloud.lost.add("scan")
        self.assertEqual(self.tick(56), "wait")
        self.assertEqual(self.trial.read()["lastCheck"], "inventory-unavailable")
        self.assertEqual(self.tick(545), "wait")
        self.assertEqual(self.tick(1200), "hold")
        self.assertEqual(self.trial.read()["fault"], "inventory-unavailable")
        self.assertNotIn("run", self.cloud.log)
        self.assertNotIn("delete", self.cloud.log)
        self.assertEqual(self.store.get(HOME)["busy"], JOB)

    def test_g3_ambiguous_sends_never_repeat_and_match_the_same_resources(self):
        self.cloud.lost.update(("create", "run", "terminate", "delete"))
        self.start()
        self.assertEqual(self.trial.read()["ids"], IDS)
        self.assertEqual(self.trial.read()["stack"], "unique-id")
        self.assertEqual(self.trial.book(APPROVAL)["number"], 1)
        for step in ("setup", "launch"):
            automation.work(self.trial, self.cloud, step)
        self.cloud.received = True
        self.tick()
        self.tick(10)
        self.assertNotIn("protect", self.cloud.log)
        result = self.finish()
        self.assertEqual(result["verdict"], "observed")
        self.assertEqual(result["zeros"][1] - result["zeros"][0], 30)
        self.assertEqual(
            [e for e in self.cloud.log if e != "scan"],
            [
                "quote",
                "guard",
                "create",
                "simulate",
                "assume",
                "stage",
                "guard",
                "run",
                "dry-terminate",
                "readback",
                "dry-terminate",
                "terminate",
                "protect",
                "empty",
                "verify",
                "delete",
                "history",
            ],
        )
        self.assertFalse(self.store.get(HOME)["busy"])

    def test_g3_rehearsal_visits_preflight_and_cleanup_without_run_instances(self):
        self.start(mode="rehearsal")
        row = self.finish()
        self.assertNotIn("run", self.cloud.log)
        self.assertEqual(row["verdict"], "dry-run")
        self.assertTrue(row["deleted"])

    def test_g3_dry_run_and_arming_must_be_timely(self):
        self.prepare()
        self.clock += 90
        automation.work(self.trial, self.cloud, "launch")
        self.assertFalse(self.trial.read().get("sent"))
        self.assertNotIn("stage", self.cloud.log)

    def test_g3_unknown_stack_never_releases_slot_and_cannot_be_recreated(self):
        self.cloud.lost.add("create")
        self.cloud.stack = "unknown"
        self.open()
        self.assertEqual(self.tick(), "setup")
        automation.work(self.trial, self.cloud, "setup")
        self.assertEqual(self.tick(1800), "hold")
        automation.work(self.trial, self.cloud, "setup")
        self.assertEqual(self.cloud.log.count("create"), 1)
        self.assertNotIn("delete", self.cloud.log)
        self.assertEqual(self.store.get(HOME)["busy"], JOB)
        self.cloud.stack = "ready"
        self.tick()
        self.tick()
        self.assertEqual(self.finish()["verdict"], "late")
        self.assertNotIn("run", self.cloud.log)

    def test_g3_rollback_is_deleted_only_after_identification(self):
        self.open()
        self.tick()
        automation.work(self.trial, self.cloud, "setup")
        self.cloud.stack = "rolled-back"
        self.tick(60)
        self.assertEqual(self.tick(), "done")
        self.assertEqual(self.cloud.log, ["quote", "guard", "create", "rollback-check", "delete", "history"])
        self.assertEqual(self.trial.read()["verdict"], "not-started")

    def test_g3_no_result_and_no_identity_is_never_proof_of_absence(self):
        self.prepare()
        self.cloud.lost.add("run")
        automation.work(self.trial, self.cloud, "launch")
        self.cloud.state = "absent"
        for dt in (10, 30, 60):
            self.assertEqual(self.tick(dt), "wait")
        self.assertEqual(self.tick(1800), "hold")
        self.assertFalse(self.trial.read().get("zeros"))
        self.assertNotIn("delete", self.cloud.log)

    def test_g4_failed_termination_probe_triggers_protective_recovery(self):
        self.cloud.lost.add("dry-terminate")
        self.start()
        self.assertEqual(self.trial.read()["halt"], "reclaim-check")
        self.assertNotIn("terminate", self.cloud.log)
        self.cloud.lost.clear()
        self.tick(1)
        self.assertEqual(self.trial.read()["terminate"]["reason"], "safety")

    def test_g4_unattended_deadline_and_missing_result_remain_unconfirmed(self):
        self.start()
        self.clock = NOW + 1469
        self.tick()
        self.assertNotIn("terminate", self.cloud.log)
        self.tick(1)
        self.assertEqual(self.trial.read()["terminate"]["reason"], "deadline")
        self.tick(10)
        result = self.finish()
        self.assertEqual(result["verdict"], "unconfirmed")
        self.assertTrue(result["deleted"])

    def test_g4_does_not_count_a_failed_or_nonconsecutive_observation(self):
        self.start()
        self.cloud.state = "empty"
        self.tick()
        self.cloud.state = "draining"
        self.tick(25)
        self.cloud.state = "empty"
        self.tick(10)
        self.tick(29)
        self.assertNotIn("empty", self.cloud.log)
        self.tick(1)
        self.assertIn("empty", self.cloud.log)

    def test_g4_interrupted_inventory_needs_two_new_observations(self):
        self.start()
        self.cloud.state = "empty"
        self.tick()
        self.cloud.lost.add("scan")
        self.tick(25)
        self.cloud.lost.clear()
        self.tick(10)
        self.tick(29)
        self.assertNotIn("protect", self.cloud.log)
        self.tick(1)
        self.assertEqual(self.trial.read()["zeros"], [self.clock - 30, self.clock])
        self.assertEqual(self.cloud.log.count("protect"), 1)

    def test_g4_stop_and_orphan_have_separate_bound_intents(self):
        self.start()
        self.trial.stop()
        self.tick()
        self.assertEqual(self.trial.read()["terminate"]["reason"], "stopped")
        self.cloud.state = "orphan"
        self.tick(10)
        self.cloud.state = "orphan"
        self.tick(10)
        self.assertEqual(self.cloud.log.count("removeDisk"), 1)
        self.assertEqual(self.cloud.log.count("terminate"), 1)
        self.assertNotIn("delete", self.cloud.log)

    def test_g4_revocation_does_not_block_recovery(self):
        self.start()
        revoke(self.store, APPROVAL, self.clock)
        self.tick()
        self.tick(10)
        self.assertEqual(self.finish()["terminate"]["reason"], "stopped")
        self.assertEqual(self.cloud.log.count("delete"), 1)

    def test_g4_storage_failure_does_not_prevent_vm_reclaim_or_allow_deletion(self):
        self.start()
        self.cloud.received = True
        self.cloud.lost.add("protect")
        self.tick()
        self.tick(30)
        self.assertEqual(self.tick(30), "wait")
        self.assertIn("terminate", self.cloud.log)
        self.assertNotIn("empty", self.cloud.log)
        self.assertNotIn("delete", self.cloud.log)
        self.assertEqual(self.store.get(HOME)["busy"], JOB)
        self.cloud.lost.clear()
        self.tick(10)
        self.assertEqual(self.tick(), "done")
        self.assertEqual(self.trial.read()["proof"]["result"], "observed")

    def test_g4_preserves_valid_failure_without_claiming_success(self):
        self.start()
        self.cloud.received = True
        self.cloud.status = "guest-failed"
        self.tick()
        self.tick()
        self.assertEqual(self.finish()["verdict"], "guest-failed")
        self.assertLess(self.cloud.log.index("protect"), self.cloud.log.index("empty"))

    def test_g4_inventory_disconnect_freezes_at_deadline(self):
        self.start()
        self.cloud.lost.add("scan")
        self.tick(60)
        self.assertTrue(self.trial.read()["halt"])
        self.assertEqual(self.tick(1800), "hold")
        self.assertNotIn("delete", self.cloud.log)
        self.cloud.lost.clear()
        self.tick()
        self.assertEqual(self.cloud.log.count("terminate"), 1)

    def test_g5_recovery_after_deletion_response_loss_never_resends_delete(self):
        self.start(mode="rehearsal")
        self.cloud.lost.add("delete")
        self.assertEqual(self.tick(30), "wait")
        self.cloud.closed = "failed"
        self.assertEqual(self.tick(), "hold")
        self.assertEqual(self.store.get(HOME)["busy"], JOB)
        self.cloud.closed = "complete"
        self.assertEqual(self.tick(), "done")
        self.assertEqual(self.tick(), "done")
        self.assertEqual(self.cloud.log.count("delete"), 1)
        self.assertTrue(self.trial.read()["deleted"])

    def test_g5_owner_recovery_never_launches_and_only_a_new_hold_advances_the_generation(self):
        self.open()
        self.tick()
        automation.work(self.trial, self.cloud, "setup")
        self.cloud.stack = "failed"
        self.assertEqual(self.tick(), "hold")
        event = {"action": "recover", "job": JOB}
        with patch.dict("os.environ", GUARD="guard"), patch("handlers.api") as factory:
            start = factory.return_value.start_execution
            for _ in range(2):
                handlers.admin(self.store, PIN, event)
            self.assertEqual(start.call_args_list[0], start.call_args_list[1])
            self.assertEqual(self.tick(), "hold")
            handlers.admin(self.store, PIN, event)
            self.assertNotEqual(start.call_args_list[1], start.call_args_list[2])
        self.cloud.stack = "ready"
        self.tick()
        self.tick()
        self.finish()
        self.assertNotIn("run", self.cloud.log)

    def test_g5_response_lost_when_guard_started_sync_reuses_name(self):
        with (
            patch("handlers.time.time", return_value=NOW),
            patch.dict("os.environ", GUARD="fixed"),
            patch("handlers.api") as client,
        ):
            handlers.admin(self.store, PIN, TERMS)
            sm = client.return_value
            sm.start_execution.side_effect = [TimeoutError(), {}]
            with self.assertRaises(TimeoutError):
                handlers.dispatch(self.store, PIN, REQUEST)
            again = handlers.dispatch(self.store, PIN, dict(REQUEST, action="sync"))
            self.assertEqual(again["phase"], "booked")
            self.assertEqual(sm.start_execution.call_args_list[0], sm.start_execution.call_args_list[1])
            self.assertEqual(self.store.get(HOME)["used"], 1)
            self.tick()
            handlers.dispatch(self.store, PIN, REQUEST)
            self.assertEqual(sm.start_execution.call_count, 2)


if __name__ == "__main__":
    unittest.main()
