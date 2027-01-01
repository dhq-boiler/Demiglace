"""A scoped response-loss trial using an offline EC2 transport and separate client processes."""

import socket
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import boto3
from botocore.awsrequest import AWSResponse

import automation
import handlers
import machine
import recovery_drill as drill
from authority import HOME, Refused, canonical, grant, revoke
from automation_test import APPROVAL, IDS, JOB, NEXT, NOW, PIN, TERMS, Fixture, Scenario
from trial_cloud import SINGLE, Cloud

LIVE = "e" * 32
REQUEST = dict(job=LIVE, grant=NEXT, release=PIN)


class Body:
    def stream(self, *args, **kwargs):
        yield (b'<RunInstancesResponse xmlns="http://ec2.amazonaws.com/doc/2016-11-15/">'
               b'<requestId>sample</requestId><instancesSet><item><instanceId>i-00000000000000001</instanceId>'
               b'</item></instancesSet></RunInstancesResponse>')


class Transport(Fixture):
    def __init__(self):
        super().__init__()
        self.status = 200
        self.returned = 0
        self.sdk = boto3.client(
            "ec2", region_name="ap-northeast-1", config=SINGLE,
            aws_access_key_id="fixture", aws_secret_access_key="fixture",
        )
        self.sdk._endpoint.http_session.send = self.http
        self.args = dict(ImageId="ami-" + "0" * 17, MinCount=1, MaxCount=1, ClientToken="sample")

    def http(self, request):
        assert "RunInstances" in str(request.body)
        self.put("run")
        if self.status == 200:
            self.state = "live"
        return AWSResponse(request.url, self.status, {}, Body())

    def stage(self, row):
        return (self.sdk, self.args), "pin"

    def send(self, spec):
        Cloud.send(self, spec)
        self.returned += 1


class Drill(Scenario):
    def setUp(self):
        super().setUp()
        self.start(mode="rehearsal", count=1, budget=100)
        dry = self.finish()
        self.assertNotIn("run", self.cloud.log)
        self.assertNotIn("drill", handlers.result(dry))
        revoke(self.store, APPROVAL, self.clock)
        self.terms = dict(
            TERMS, id=NEXT, start=self.clock, count=1, budget=100,
            recoveryDrill=dict(job=LIVE, rehearsal=JOB, receipt=dry["proof"]["receipt"]),
        )

    def register(self):
        grant(self.store, PIN, self.terms, self.clock)

    def send(self, cloud):
        self.register()
        self.trial = self.job(LIVE)
        self.cloud = cloud
        self.trial.book(NEXT, drill=True)
        self.assertEqual(self.tick(), "setup")
        automation.work(self.trial, cloud, "setup")
        self.assertEqual(self.tick(15), "launch")
        automation.work(self.trial, cloud, "launch")

    def test_g1_only_a_dedicated_one_shot_after_a_matching_rehearsal(self):
        scope = self.terms["recoveryDrill"]
        for change in (
            dict(count=2), dict(mode="rehearsal"), dict(budget=101), dict(recoveryDrill=None),
            dict(recoveryDrill=dict(scope, receipt="f" * 64)),
            dict(recoveryDrill=dict(scope, job=JOB)), dict(recoveryDrill=dict(scope, job=NEXT)),
            dict(recoveryDrill=dict(scope, rehearsal=NEXT)),
            dict(recoveryDrill=dict(scope, script="no")),
        ):
            with self.subTest(change=change), self.assertRaises(Refused):
                grant(self.store, PIN, dict(self.terms, **change), self.clock)
        dry = self.store.rows["trial/" + JOB]
        for change in (
            dict(phase="deleting"), dict(release="f" * 64), dict(sent=NOW), dict(hold="late"),
            dict(resolvedHold="late"), dict(zeros=[NOW, NOW + 29]), dict(deleted=NOW),
            dict(number=2), dict(cancelled=NOW), dict(finished=NOW + 1800), dict(proof={}),
        ):
            with self.subTest(change=change), patch.dict(dry, change), self.assertRaises(Refused):
                self.register()
        self.assertNotIn("grant/" + NEXT, self.store.rows)

    def test_g1_machine_cannot_enable_or_bypass_the_drill_or_switch_job(self):
        self.register()
        state = deepcopy(self.store.rows)
        with patch("authority.time.time", return_value=self.clock), patch("handlers.start_guardian") as start:
            window = handlers.dispatch(self.store, PIN, dict(action="window", release=PIN))
            self.assertEqual(window, dict(mode="wpf", grant=NEXT, release=PIN, drillJob=LIVE))
            for change in (
                dict(action="submit"), dict(job="f" * 32), dict(grant=APPROVAL),
                dict(recoveryDrill=True), dict(mode="wpf"),
            ):
                with self.subTest(change=change), self.assertRaises(Refused):
                    handlers.dispatch(self.store, PIN, {**REQUEST, "action": "submit-drill", **change})
            self.assertEqual(state, self.store.rows)
            start.assert_not_called()
            request = dict(REQUEST, action="submit-drill")
            booked = handlers.dispatch(self.store, PIN, request)
            self.assertEqual(handlers.dispatch(self.store, PIN, request), booked)
            self.assertEqual(self.store.get(HOME)["used"], 1)
            self.assertEqual(self.store.get(HOME)["committed"], 200)

    def test_g2_revocation_between_preflight_and_send_prevents_launch(self):
        self.register()
        self.trial = self.job(LIVE)
        self.trial.book(NEXT, drill=True)
        self.cloud = Transport()
        self.assertEqual(self.tick(), "setup")
        automation.work(self.trial, self.cloud, "setup")
        self.assertEqual(self.tick(15), "launch")
        revoke(self.store, NEXT, self.clock)
        automation.work(self.trial, self.cloud, "launch")
        self.assertNotIn("run", self.cloud.log)
        self.assertNotIn("sent", self.trial.read())
        self.assertNotIn("discarded", self.trial.read())

    def test_g2_only_http_success_is_discarded_and_the_hook_does_not_survive_the_send(self):
        cloud = Transport()
        self.send(cloud)
        row = self.trial.read()
        self.assertEqual((row["discarded"], cloud.returned), (self.clock, 0))
        self.assertNotIn("ids", row)
        for _ in range(2):
            automation.work(self.trial, cloud, "launch")
        self.assertEqual(cloud.log.count("run"), 1)
        cloud.send(cloud.stage(row)[0])
        self.assertEqual(cloud.returned, 1)

    def test_g2_failed_or_missing_responses_cannot_prove_injected_loss(self):
        for status in (403, 500, 503, None):
            with self.subTest(status=status), patch.dict(self.store.rows, deepcopy(self.store.rows)):
                cloud = Transport()
                cloud.status = status
                if status is None:
                    cloud.lost.add("run")
                self.send(cloud)
                self.assertEqual(cloud.log.count("run"), 1)
                self.assertNotIn("discarded", self.trial.read())

    def test_g2_no_injection_for_unbounded_requests(self):
        for change in (dict(MaxCount=2), dict(MinCount=0), dict(DryRun=True)):
            cloud = Transport()
            cloud.args.update(change)
            with self.subTest(change=change), self.assertRaises(Refused), automation.response_loss(cloud.stage({})[0]):
                self.fail("must reject before recording send intent")
        cloud = Transport()
        with patch.object(cloud.sdk.meta.config, "retries", {"total_max_attempts": 2}):
            self.send(cloud)
        self.assertNotIn("sent", self.trial.read())
        self.assertNotIn("run", cloud.log)

    def test_g3_g4_g5_guardian_finds_assets_without_the_reply_and_reclaims_only_once(self):
        self.send(Transport())
        self.assertEqual(self.tick(15), "wait")
        info = handlers.result(self.trial.read())
        self.assertEqual(set(info["drill"]), {"discarded", "bound", "verified", "binding", "abnormal"})
        for resource in IDS.values():
            self.assertNotIn(resource, canonical(info))
        self.assertEqual(handlers.dispatch(self.store, PIN, dict(REQUEST, action="sync")), info)
        with patch("authority.time.time", return_value=self.clock):
            handlers.dispatch(self.store, PIN, dict(REQUEST, action="stop"))
        self.assertEqual(self.tick(1), "wait")
        self.assertEqual(self.tick(3), "wait")
        self.assertEqual(self.tick(29), "wait")
        self.assertNotIn("delete", self.cloud.log)
        self.tick(1)
        self.assertEqual(self.tick(1), "done")
        row = handlers.result(self.trial.read())
        self.assertEqual(row["drill"]["binding"], info["drill"]["binding"])
        self.assertEqual(row["drill"]["reason"], "stopped")
        self.assertEqual(row["zeros"][1] - row["zeros"][0], 30)
        self.assertEqual(row["verdict"], "unconfirmed")
        self.assertIn("応答を破棄", machine.note(row))
        self.assertFalse(self.store.get(HOME)["busy"])
        self.assertEqual(self.tick(), "done")
        for call in ("run", "terminate", "delete"):
            self.assertEqual(self.cloud.log.count(call), 1)

    def test_g4_ordinary_window_cannot_be_used_as_a_drill(self):
        terms = self.terms.copy()
        terms.pop("recoveryDrill")
        grant(self.store, PIN, terms, self.clock)
        self.trial = self.job(LIVE)
        with self.assertRaises(Refused):
            self.trial.book(NEXT, drill=True)
        self.trial.book(NEXT)
        self.cloud = Transport()
        self.tick()
        automation.work(self.trial, self.cloud, "setup")
        self.tick(15)
        automation.work(self.trial, self.cloud, "launch")
        self.assertEqual(self.cloud.returned, 1)
        self.assertNotIn("drill", handlers.result(self.trial.read()))

    def test_g4_guardian_still_reclaims_when_no_controller_returns(self):
        self.send(Transport())
        self.tick(15)
        self.clock = self.trial.read()["deadline"] - automation.STOP_EARLY - 1
        self.tick()
        self.assertNotIn("terminate", self.cloud.log)
        self.tick(1)
        self.assertEqual(handlers.result(self.trial.read())["drill"]["reason"], "deadline")
        self.assertEqual(self.cloud.log.count("terminate"), 1)


class LocalEndpoint:
    """Keep the remote state alive across a real process exit; no SDK or credentials."""

    info = {"Release": PIN}

    def __init__(self, folder, scenario):
        self.folder = folder
        self.scenario = scenario

    def invoke(self, event):
        action = event["action"]
        with (self.folder / "actions").open("a", encoding="ascii") as stream:
            print(action, file=stream)
        if action == "window":
            return dict(mode="wpf", grant=NEXT, release=PIN, drillJob=JOB if self.scenario == "wrong" else LIVE)
        assert event == dict(REQUEST, action=action)
        row = dict(
            REQUEST, mode="wpf", number=1, charge=100, monthTotal=200, estimate=80,
            start=NOW, deadline=NOW + 1800, phase="watching", sent=NOW + 60,
            operation="unconfirmed", receipt=None,
            drill=dict(discarded=NOW + 61, bound=NOW + 65, verified=NOW + 66, binding="1" * 64, abnormal=False),
        )
        if self.scenario == "replaced":
            row["drill"]["binding"] = "2" * 64
        if self.scenario == "missing":
            del row["drill"]["discarded"]
        stopped = self.folder / "stopped"
        if action == "stop":
            stopped.touch(exist_ok=False)
            row.update(cancelled=NOW + 70)
        elif stopped.exists():
            row["drill"].update(at=NOW + 78, reason="stopped")
            row.update(phase="closed", cancelled=NOW + 70, zeros=[NOW + 100, NOW + 138],
                       finished=NOW + 170, deleted=NOW + 170, verdict="unconfirmed", receipt=PIN)
        if self.scenario == "lost" and action in ("submit-drill", "stop"):
            raise TimeoutError()
        return row


def child(folder, action, scenario):
    def offline(*args, **kwargs):
        raise AssertionError("no network")

    def record(note):
        (folder / "note").touch(exist_ok=False)

    with patch.object(socket.socket, "connect", offline), patch.object(machine, "record", record), \
            patch("time.time", return_value=NOW + 200):
        try:
            drill.run(LocalEndpoint(folder, scenario), folder, REQUEST, action, wait=lambda _: None)
        except Refused:
            sys.exit(2)


class ControllerRestart(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def client(self, action, expected, scenario="normal"):
        proc = subprocess.run(
            [sys.executable, "-E", "-s", "-B", "-X", "utf8", str(Path(__file__).resolve()),
             "child", str(self.folder), action, scenario],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=25, check=False,
        )
        self.assertEqual(proc.returncode, expected, proc.stderr[-400:])

    def actions(self):
        return (self.folder / "actions").read_text(encoding="ascii").splitlines()

    def read(self, extension):
        return machine.load(self.folder / (LIVE + extension))

    def test_g3_g4_exit_resume_and_replay_are_bound_to_the_first_submit(self):
        self.client("begin", drill.RESTART)
        self.client("begin", 2)
        self.client("resume", 2, "replaced")
        self.assertNotIn("stop", self.actions())
        self.client("resume", 0)
        self.client("resume", 2)
        self.client("observe", 0)
        self.client("verify", 0)
        self.assertEqual(self.actions(), ["window", "submit-drill", "sync", "sync", "stop", "sync", "sync"])
        self.assertNotEqual(self.read(".restart-at")["process"], self.read(".stop-once")["process"])
        self.assertTrue((self.folder / "note").exists())

    def test_g3_wrong_window_never_writes_a_submit_marker(self):
        self.client("begin", 2, "wrong")
        self.assertEqual(self.actions(), ["window"])
        self.assertFalse(list(self.folder.glob(LIVE + "*")))

    def test_g5_offline_verification_needs_only_the_original_job_folder(self):
        root = self.folder
        self.folder = root / "jobs"
        self.folder.mkdir()
        self.client("check", 0)
        self.assertFalse(list(self.folder.glob(LIVE + "*")))
        self.client("begin", drill.RESTART)
        self.client("resume", 0)
        for key, expected in ((NEXT, 0), (APPROVAL, 2)):
            proc = subprocess.run(
                [sys.executable, "-E", "-s", "-B", str(Path(drill.__file__).resolve()),
                 "verify", LIVE, "--grant", key, "--folder", str(root)],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=25, check=False,
            )
            self.assertEqual(proc.returncode, expected, proc.stderr[-400:])
            self.assertEqual(b"PASS recovery drill" in proc.stdout, expected == 0)

    def test_g4_ambiguous_submit_and_stop_are_only_followed_by_sync(self):
        self.client("begin", drill.RESTART, "lost")
        self.client("resume", 0, "lost")
        self.assertEqual(self.actions(), ["window", "submit-drill", "sync", "sync", "stop", "sync"])

    def test_g4_missing_loss_marker_stops_protectively_without_passing(self):
        self.client("begin", 2, "missing")
        self.assertEqual(self.actions(), ["window", "submit-drill", "stop", "sync"])
        self.assertEqual(self.read(".outcome.json")["phase"], "closed")
        self.assertFalse((self.folder / (LIVE + ".restart-at")).exists())

    def test_g5_unrelated_expired_or_incomplete_records_never_pass(self):
        self.client("begin", drill.RESTART)
        self.client("resume", 0)
        row = self.read(".outcome.json")
        before, after = self.read(".restart-at"), self.read(".stop-once")
        for change in (
            dict(estimate=0), dict(estimate=101), dict(number=2), dict(job=JOB), dict(monthTotal=201),
            dict(cancelled=None), dict(hold="uncertain"), dict(receipt=None), dict(operation="observed"),
            dict(verdict="late"), dict(finished=row["deadline"]), dict(deleted=row["zeros"][1] - 1),
            dict(zeros=[NOW + 100, NOW + 129]),
        ):
            with self.subTest(change=change), self.assertRaises(Refused):
                drill.verify(REQUEST, dict(row, **change), before, after)
        for change in (
            dict(binding="0" * 64), dict(reason="deadline"), dict(abnormal=True), dict(discarded=None),
            dict(verified=NOW + 90), dict(at=NOW + 111), dict(extra="secret"),
        ):
            with self.subTest(change=change), self.assertRaises(Refused):
                drill.verify(REQUEST, dict(row, drill=dict(row["drill"], **change)), before, after)
        with self.assertRaises(Refused):
            drill.verify(REQUEST, row, before, dict(after, process=before["process"]))
        drill.verify(REQUEST, dict(row, zeros=[NOW + 100, NOW + 130], finished=NOW + 1799), before, after)


if __name__ == "__main__":
    if sys.argv[1:2] == ["child"]:
        child(Path(sys.argv[2]), sys.argv[3], sys.argv[4])
    else:
        unittest.main()
