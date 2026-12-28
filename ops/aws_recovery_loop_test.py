"""Supervised cleanup with a local .NET worker and synthetic EC2 state only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import subprocess
from threading import Event
import time
import unittest

from aws_inventory import run_inventory
from aws_reclaim import DLL, Ec2Recovery, run_dispatch
from aws_reclaim_test import ReclaimFixture
from aws_reclaim_witness import head


class LoopTest(ReclaimFixture):
    def setUp(self):
        super().setUp()
        self.stop = Event()

    def loop(self):
        return run_dispatch(self.folder, self.lease, self.refresh, self.send, self.stop, witness=self.witness,
                            creation_settled=True)

    def pulse(self):
        key = self.lease["plan"]["key"]
        self.save("pulse", dict(attempt=key["id"], run=key["run"], closed=False,
                                at=datetime.now(timezone.utc).isoformat()))

    def await_start(self, task):
        end = time.monotonic()+5
        while not (self.folder/"reclaim.lock").exists():
            if task.done():
                task.result()
            self.assertLess(time.monotonic(), end)
            time.sleep(.02)

    def test_old_decision_and_duplicate_dispatcher(self):
        self.decide()
        self.pulse()
        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(self.loop)
            try:
                self.await_start(task)
                time.sleep(.8)
                with self.assertRaises(OSError):
                    self.loop()
                self.refresh.assert_not_called()
            finally:
                self.stop.set()
            self.assertEqual(task.result(), "stopped")

    def test_closure_cannot_cross_account(self):
        self.decide()
        prior = json.loads((self.folder/"journal.json").read_text())
        prior["lease"]["account"] = "111111111111"
        prior["decision"]["action"] = "Closed"
        self.save("journal", prior)
        self.pulse()
        beat = json.loads((self.folder/"pulse.json").read_text())
        self.save("pulse", dict(beat, closed=True))
        with self.assertRaises(ValueError):
            self.loop()
        self.send.assert_not_called()

    def test_stop_during_recheck(self):
        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(self.loop)
            try:
                self.await_start(task)
                self.decide()
                self.resources()
                def halt():
                    self.stop.set()
                    return ("temporary",)*3
                self.refresh.side_effect = halt
                self.pulse()
                self.assertEqual(task.result(timeout=6), "stopped")
                self.send.assert_not_called()
                self.assertFalse((self.folder/"Terminate.intent").exists())
            finally:
                self.stop.set()

    def test_live_cleanup(self):
        self.exercise_cleanup(False)

    def test_live_cleanup_with_explicit_sdk_binding(self):
        self.exercise_cleanup(True)

    def exercise_cleanup(self, sdk):
        stage = []
        checks = []
        def prepare():
            if len(stage)==2:
                self.queue("terminated")
            else:
                self.resources(gone=bool(stage))
            return ("temporary",)*3

        def recheck():
            credentials = prepare()
            method, params = (("terminate_instances", {"InstanceIds":[self.vm]}) if not stage else
                              ("delete_volume", {"VolumeId":self.disk}))
            if sdk:
                self.ec2.add_client_error(method, "DryRunOperation", http_status_code=412,
                                          response_meta={"RetryAttempts":0}, expected_params=dict(params,DryRun=True))
                prepare()
            response = dict(ResponseMetadata=dict(HTTPStatusCode=200,RetryAttempts=0))
            if not stage:
                change = dict(InstanceId=self.vm, CurrentState=dict(Name="shutting-down"))
                response["TerminatingInstances"] = [change]
            self.ec2.add_response(method, response, params)
            return credentials

        def simulate(credentials, region, method, params):
            response = getattr(self.client, method)(**params)
            stage.append(method)
            print("SDK stub accepted", method, flush=True)
            return response

        self.refresh.side_effect = recheck
        if sdk:
            self.send = Ec2Recovery(head(self.lease,"bound"))
            def observe(model, parsed, **kwargs):
                method = {"TerminateInstances":"terminate_instances","DeleteVolume":"delete_volume"}[model.name]
                if parsed.get("Error",{}).get("Code")=="DryRunOperation":
                    checks.append(method)
                else:
                    stage.append(method)
                print("SDK stub",model.name,"permission" if "Error" in parsed else "accepted",flush=True)
            for api in ("TerminateInstances","DeleteVolume"):
                self.client.meta.events.register("after-call.ec2."+api, observe)
        else:
            self.send.side_effect = simulate
        def control():
            tmp = self.folder/"heartbeat.tmp"
            tmp.write_text(json.dumps(dict(attempt=self.lease["plan"]["key"]["id"],
                           heartbeat=datetime.now(timezone.utc).isoformat(), stop=True, cleanupFailed=False)))
            tmp.replace(self.folder/"control.json")
        control()
        with ThreadPoolExecutor(2) as pool:
            dispatch = pool.submit(self.loop)
            scans = pool.submit(run_inventory, self.folder, self.lease, prepare, self.stop,
                                creation_settled=True)
            try:
                self.await_start(dispatch)
                deadline = time.monotonic()+6
                while not ((self.folder/"scan.json").exists() and
                           json.loads((self.folder/"scan.json").read_text())["complete"]):
                    self.assertLess(time.monotonic(),deadline)
                    time.sleep(.05)
                with subprocess.Popen(["dotnet", DLL, "supervise", self.folder]) as worker:
                    try:
                        deadline = time.monotonic()+160
                        while worker.poll() is None:
                            if scans.done():
                                scans.result()
                            if dispatch.done():
                                dispatch.result()
                            self.assertLess(time.monotonic(),deadline)
                            control()
                            time.sleep(2)
                        self.assertEqual(worker.returncode, 0)
                    finally:
                        if worker.poll() is None:
                            worker.kill()
                self.assertEqual(dispatch.result(timeout=5), "closed")
            finally:
                self.stop.set()
            scans.result(timeout=5)
        self.assertEqual(stage, ["terminate_instances","delete_volume"])
        if sdk:
            self.assertEqual(checks,stage)
            self.assertEqual(sorted(p.name for p in self.folder.glob("*.ack")),["DeleteDisk.ack","Terminate.ack"])
        self.assertTrue(json.loads((self.folder/"pulse.json").read_text())["closed"])
        journal = json.loads((self.folder/"journal.json").read_text())
        self.assertEqual(journal["decision"]["action"], "Closed")
        first = datetime.fromisoformat(journal["decision"]["state"]["firstEmpty"])
        self.assertGreaterEqual((datetime.fromisoformat(journal["inventoryBaseline"])-first).total_seconds(),30)
        self.assertFalse(journal["deliveries"])
        self.ec2.assert_no_pending_responses()


if __name__ == "__main__":
    unittest.main()
