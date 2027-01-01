"""A recovery warning survives losing both Web and SilverHamu during a local rehearsal."""
import hashlib
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from aws_watch_test import webhook
import dispatch_restore_test as stack
from rehearsal_alerts import (SCOPE, RequestRejected, Undelivered, alert_relay, arm, check_deadline, check_silence,
                              deliver, forward, identity, initialize, load_schedule, pinned_post, transaction, warn)
from rehearsal_monitor import monitored_rehearsal


def wait_for(condition, seconds=15):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("Expected notice was not delivered")
        time.sleep(.1)


def wait_for_schedule(config):
    def recorded():
        with transaction(config["outbox"]) as db:
            return db.execute("SELECT 1 FROM schedule").fetchone()
    wait_for(recorded)


def outage(config, submit, capacity, project, root, path, ledger, held):
    assert project == stack.source and project.startswith("dgdispatch")
    scope = {k:config[k] for k in SCOPE}
    reason = "resources-present" if scope["provider"] in ("azure","gcp") else "cleanup-failed"
    empty = dict(scope, complete=True, creationSettled=True, remaining=[])
    before = stack.api(root+"/notifications")["total"]
    secret = secrets.token_hex(32)
    with TemporaryDirectory() as folder:
        hook, pin = webhook(Path(folder), secret)
        dest = dict(port=hook.server_port, pin=pin, token=secret)
        try:
            with alert_relay(config, folder, dest) as routed:
                def delivered():
                    with transaction(routed["outbox"]) as db:
                        return db.execute("SELECT admin,hook FROM alarm WHERE reason=?", (reason,)).fetchone()
                with monitored_rehearsal(routed, submit, capacity) as (scan, state):
                    assert state == "unknown" and scan(empty) == "observing"
                    wait_for_schedule(routed)
                    stack.compose(project, "stop")
                    assert not stack.compose(project, "ps", "--status", "running", "-q")
                    assert scan(dict(empty, remaining=["Disk"])) == "blocked"
                    wait_for(lambda: hook.events)
                    assert delivered() == (0,0)
                    key, alarm = hook.events[0]
                    assert key == scope["attempt"].replace("-","")+"-"+reason
                    assert set(alarm) == set(scope) | {"reason","remaining","at","elapsedSeconds"}
                    assert all(alarm[k] == v for k,v in scope.items())
                    assert alarm["remaining"] == ["Disk"] and alarm["reason"] == reason
                    hook.status = 204
                    wait_for(lambda: delivered() == (0,1))
                    assert len(hook.events) >= 2 and all(pair == (key,alarm) for pair in hook.events)
                    sent = len(hook.events)
                    print("PASS Web and DB stopped, independent webhook retry retained key and minimal payload",flush=True)
                    stack.compose(project, "up", "--wait", "--no-build", "--wait-timeout", "75")
                    wait_for(lambda: delivered() == (1,1))
                    current = stack.api(ledger)
                    assert current["busy"] and current["balance"]["reserved"] == held
                    assert stack.api(path)["state"] == "blocked"
                    inbox = stack.api(root+"/notifications")
                    assert inbox["total"] == before+1 and inbox["items"][0]["notice"]["action"] == "recovery"
                    assert scan(dict(empty,remaining=["Disk"])) == "blocked"
                    wait_for(lambda: delivered() == (1,1))
                    assert len(hook.events) == sent and stack.api(root+"/notifications")["total"] == before+1
                    print("PASS Web and DB recovered, one administrator alert, no duplicate webhook or release",flush=True)
                    assert scan(empty) == "observing"
                    time.sleep(30.2)
                    assert scan(empty) == "closed"
                assert stack.api(path)["state"] == "pending"
                assert len(hook.events) == sent
                print("PASS two fresh empty scans after recovery, no queued completion or duplicate submission",flush=True)
        finally:
            hook.shutdown()
            hook.server_close()


class Delivery(unittest.TestCase):
    admin_certificate = b"synthetic admin certificate"
    hook_certificate = b"synthetic webhook certificate"

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "alarms.db"
        self.admin = dict(attempt=str(uuid4()), run=str(uuid4()), refresh=str(uuid4()), region="test", provider="gcp",
                          port=10001, pin=hashlib.sha256(self.admin_certificate).hexdigest(),
                          token=secrets.token_hex(32))
        self.hook = dict(port=10002, pin=hashlib.sha256(self.hook_certificate).hexdigest(),
                         token=secrets.token_hex(32))
        self.binding = identity(self.admin, self.hook)
        initialize(self.path, self.binding)
        self.body = dict(reason="cleanup-failed", at="2026-12-28T10:00:00+00:00",
                         remaining=["Disk"], elapsedSeconds=5)

    def test_loopback_clock_skew_keeps_original_samples_and_never_retries_a_rejected_closure(self):
        connection = Mock()
        connection.sock.getpeercert.return_value = self.admin_certificate
        clock = [0]
        sent = []
        connection.request.side_effect = lambda *args: sent.append((clock[0], json.loads(args[2])))
        def advance(seconds):
            clock[0] += seconds
        with patch("rehearsal_alerts.http.client.HTTPSConnection", return_value=connection), \
             patch("rehearsal_alerts.time.sleep", side_effect=advance):
            reply = {"issued": self.body["at"], "challenge": "synthetic"}
            connection.getresponse.return_value = Mock(status=200, read=lambda: json.dumps(reply))
            self.assertEqual(reply, pinned_post(self.admin, "/api/projects/recovery-ready", {}, challenge=True))
            self.assertEqual(sent, [(0, {})])
            self.assertGreaterEqual(clock[0], .008)
            stamp = self.body["at"]
            for route, body in (("ready", {"observation":{"observed":stamp}}),
                                ("progress", {"observed":stamp}),
                                ("alerts", dict(self.body, reason="closed", observed=stamp, remaining=[]))):
                before = clock[0]
                previous = len(sent)
                path = "/api/projects/recovery-" + route
                original = json.loads(json.dumps(body))
                if route == "alerts":
                    connection.getresponse.return_value = Mock(status=409)
                    with self.assertRaises(RequestRejected) as rejected:
                        pinned_post(self.admin, path, body)
                    self.assertEqual(409, rejected.exception.status)
                else:
                    connection.getresponse.return_value = Mock(status=204)
                    pinned_post(self.admin, path, body)
                self.assertEqual(previous+1, len(sent))
                self.assertEqual(original, sent[-1][1])
                self.assertTrue(.008 <= sent[-1][0]-before <= .1)

    def test_resource_presence_requires_a_known_kind_before_delivery(self):
        arm(self.path)
        for remaining in ([],["Unknown"],["private-id"],[{}]):
            with self.subTest(remaining=remaining),self.assertRaises(ValueError):
                warn(self.path,dict(self.body,reason="resources-present",remaining=remaining))
        with transaction(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM alarm").fetchone(),(0,))
        event = dict(self.body,reason="resources-present",remaining=["Disk","Unknown"])
        warn(self.path,event)
        with patch("rehearsal_alerts.pinned_post") as post:
            self.assertTrue(deliver(self.admin,self.path,self.hook,"admin"))
            post.assert_called_once_with(self.admin,"/api/projects/recovery-alerts",
                {**{k:self.admin[k] for k in SCOPE},**event})

    def test_restarted_relay_uses_only_accepted_deadline_despite_recent_progress(self):
        times = dict(submittedAt="1970-01-01T00:01:40+00:00", deadline="1970-01-01T00:02:14+00:00")
        with patch("rehearsal_alerts.pinned_post", return_value=times) as post:
            load_schedule(self.admin, self.path)
            post.assert_not_called()
            arm(self.path)
            self.assertTrue(load_schedule(self.admin, self.path))
            initialize(self.path, self.binding)
            self.assertTrue(load_schedule(self.admin, self.path))
            post.assert_called_once_with(self.admin, "/api/projects/recovery-deadline",
                                         {k:self.admin[k] for k in (*SCOPE, "refresh")})
        with transaction(self.path) as db:
            db.execute("UPDATE trial SET last=133")
            check_deadline(db, 133.999)
            self.assertIsNone(db.execute("SELECT 1 FROM alarm").fetchone())
            check_deadline(db, 134.001)
            db.execute("UPDATE alarm SET admin=1,hook=1")
            check_deadline(db, 201)
            record, = db.execute("SELECT initial,latest,admin,hook FROM alarm").fetchall()
            self.assertEqual(record[0], record[1])
            self.assertEqual(record[2:], (1, 1))
            alarm = json.loads(record[0])
            self.assertEqual((alarm["reason"], alarm["elapsedSeconds"]), ("deadline", 34))

    def test_missing_schedule_warns_once_without_guessing_or_releasing(self):
        with patch("rehearsal_alerts.time.time", return_value=100):
            arm(self.path)
        start = "1970-01-01T00:01:40+00:00"
        for end in (None, start, "1970-01-01T00:31:41Z", "1970-01-01T00:02:14"):
            with patch("rehearsal_alerts.pinned_post", return_value=dict(submittedAt=start, deadline=end)):
                self.assertFalse(load_schedule(self.admin, self.path))
        with transaction(self.path) as db:
            check_deadline(db, 114.99)
            self.assertIsNone(db.execute("SELECT 1 FROM alarm").fetchone())
            check_deadline(db, 115)
            check_deadline(db, 200)
            self.assertEqual(db.execute("SELECT reason FROM alarm").fetchall(), [("deadline-unavailable",)])
            self.assertEqual(db.execute("SELECT closed FROM trial").fetchone(), (0,))
            self.assertIsNone(db.execute("SELECT 1 FROM schedule").fetchone())

    def test_closed_before_deadline_does_not_warn_on_restart(self):
        arm(self.path)
        with transaction(self.path) as db:
            db.execute("INSERT INTO schedule VALUES (1,100,134)")
            db.execute("UPDATE trial SET closed=1")
        initialize(self.path, self.binding)
        with transaction(self.path) as db:
            check_deadline(db, 201)
            self.assertIsNone(db.execute("SELECT 1 FROM alarm").fetchone())

    def test_reopening_keeps_channel_receipts_and_rejects_a_different_trial(self):
        arm(self.path)
        warn(self.path, dict(self.body, raw="private-fixture"))
        with patch("rehearsal_alerts.pinned_post", side_effect=[OSError(), None]) as post:
            self.assertFalse(deliver(self.admin, self.path, self.hook, "admin"))
            self.assertTrue(deliver(self.admin, self.path, self.hook, "hook"))
            self.assertEqual(post.call_count, 2)
        initialize(self.path, self.binding)
        with self.assertRaises(ValueError):
            initialize(self.path, identity(dict(self.admin, run=str(uuid4())), self.hook))
        with self.assertRaises(ValueError):
            arm(self.path)
        with patch("rehearsal_alerts.pinned_post") as post:
            for channel in ("hook","admin"):
                self.assertTrue(deliver(self.admin, self.path, self.hook, channel))
            post.assert_called_once()
            self.assertEqual(post.call_args.args[1], "/api/projects/recovery-alerts")
        data = self.path.read_bytes()
        for private in ("private-fixture",self.admin["token"],self.hook["token"]):
            self.assertNotIn(private.encode(), data)

    def test_warning_during_delivery_keeps_the_latest_event_for_web(self):
        arm(self.path)
        warn(self.path, self.body)
        later = dict(self.body, at="2026-12-28T10:00:02+00:00", remaining=["Vm"])
        with patch("rehearsal_alerts.pinned_post", side_effect=lambda *args: warn(self.path,later)):
            deliver(self.admin,self.path,self.hook,"admin")
        with patch("rehearsal_alerts.pinned_post") as post:
            for _ in range(2):
                for channel in ("admin","hook"):
                    deliver(self.admin,self.path,self.hook,channel)
            self.assertEqual([c.args[2]["remaining"] for c in post.call_args_list], [["Vm"],["Disk"]])

    def test_admin_conflict_keeps_the_warning_and_delivers_the_later_alarm_once(self):
        arm(self.path)
        warn(self.path, self.body)
        with patch("rehearsal_alerts.pinned_post", side_effect=ConnectionRefusedError):
            self.assertFalse(deliver(self.admin, self.path, self.hook, "admin"))
        initialize(self.path, self.binding)
        warn(self.path, dict(self.body, at="2026-12-28T10:00:02+00:00",
                             reason="inventory-stale", remaining=["Unknown"]))
        connection = Mock()
        connection.sock.getpeercert.return_value = self.admin_certificate

        def response():
            reason = json.loads(connection.request.call_args.args[2])["reason"]
            return Mock(status=409 if reason == "cleanup-failed" else 204)

        connection.getresponse.side_effect = response
        with patch("rehearsal_alerts.http.client.HTTPSConnection", return_value=connection):
            self.assertFalse(deliver(self.admin, self.path, self.hook, "admin"))
            initialize(self.path, self.binding)
            self.assertFalse(deliver(self.admin, self.path, self.hook, "admin"))
        reasons = [json.loads(request.args[2])["reason"] for request in connection.request.call_args_list]
        self.assertEqual(reasons, ["cleanup-failed", "inventory-stale", "cleanup-failed"])
        with transaction(self.path) as db:
            self.assertCountEqual(db.execute("SELECT reason,admin FROM alarm").fetchall(),
                                  [("cleanup-failed", 0), ("inventory-stale", 1)])
        post = Mock()
        for route, body in (("recovery-progress", {"observed": self.body["at"]}),
                            ("recovery-alerts", {"reason": "closed"})):
            with self.subTest(route=route):
                with patch("rehearsal_alerts.time.monotonic", side_effect=[0, 6]):
                    with self.assertRaises(Undelivered):
                        forward(self.path, post, route, body)
        post.assert_not_called()
        with transaction(self.path) as db:
            self.assertEqual(db.execute("SELECT closed FROM trial").fetchone(), (0,))

    def test_admin_unavailable_and_webhook_conflicts_stop_the_current_pass(self):
        arm(self.path)
        warn(self.path, self.body)
        warn(self.path, dict(self.body, at="2026-12-28T10:00:02+00:00",
                             reason="inventory-stale", remaining=["Unknown"]))
        for channel, certificate, status in (("admin", self.admin_certificate, 403),
                                             ("admin", self.admin_certificate, 503),
                                             ("hook", self.hook_certificate, 409)):
            with self.subTest(channel=channel, status=status):
                connection = Mock()
                connection.sock.getpeercert.return_value = certificate
                connection.getresponse.return_value.status = status
                with patch("rehearsal_alerts.http.client.HTTPSConnection", return_value=connection):
                    self.assertFalse(deliver(self.admin, self.path, self.hook, channel))
                connection.request.assert_called_once()
        with patch("rehearsal_alerts.pinned_post", side_effect=ConnectionRefusedError) as post:
            self.assertFalse(deliver(self.admin, self.path, self.hook, "admin"))
            post.assert_called_once()
        with transaction(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM alarm WHERE admin=0 AND hook=0").fetchone(), (2,))

    def test_silence_only_warns_after_submission_and_never_queues_a_release(self):
        with transaction(self.path) as db:
            check_silence(db, disconnected=True)
            self.assertEqual(db.execute("SELECT count(*) FROM alarm").fetchone(),(0,))
        with patch("rehearsal_alerts.time.time", return_value=100):
            arm(self.path)
        for tick, expected in ((174,0),(175,1),(250,1)):
            with transaction(self.path) as db, patch("rehearsal_alerts.time.time",return_value=tick):
                check_silence(db)
                self.assertEqual(db.execute("SELECT reason FROM alarm").fetchall(),[("inventory-stale",)]*expected)
        with self.assertRaises(ValueError):
            warn(self.path,dict(self.body,reason="closed",remaining=[]))
        for field in ("port","token","pin"):
            with self.assertRaises(ValueError):
                identity(self.admin,dict(self.hook,**{field:self.admin[field]}))


if __name__ == "__main__":
    unittest.main()
