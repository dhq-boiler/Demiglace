"""Verify Python dispatch failures through the real watch-once journal."""
from datetime import datetime, timezone
import json
import subprocess
from threading import Event
from unittest.mock import patch
import unittest

from aws_reclaim import DLL, monitor_dispatch, run_dispatch
from aws_reclaim_test import ReclaimFixture


class NotificationTest(ReclaimFixture):
    def deliver(self):
        key = self.lease["plan"]["key"]
        self.save("control", dict(attempt=key["id"], heartbeat=datetime.now(timezone.utc).isoformat(),
                                  stop=True, cleanupFailed=False))
        result = subprocess.run(["dotnet", DLL, "watch-once", self.folder], timeout=15)
        self.assertEqual(result.returncode, 3)
        return json.loads((self.folder/"journal.json").read_text())["deliveries"]

    def process(self):
        prior = json.loads((self.folder/"journal.json").read_text())
        monitor_dispatch(self.folder, self.lease, prior, self.refresh, self.send, self.witness, lambda _: True)

    def check_alert(self, expected):
        notices = self.deliver()
        self.assertEqual([d["body"]["reason"] for d in notices], [expected])
        self.assertNotIn("private-message", json.dumps(notices))
        self.assertEqual(self.deliver(), notices)

    def test_vm_witness_unavailable(self):
        self.decide()
        self.resources()
        with patch.object(self.witness, "claim", side_effect=TimeoutError("private-message")):
            self.process()
        self.check_alert("vm-held")
        self.send.assert_not_called()

    def test_disk_recheck_denied(self):
        self.decide(True)
        self.refresh.side_effect = ValueError("private-message")
        self.process()
        self.check_alert("disk-held")
        self.send.assert_not_called()

    def test_response_unknown_no_automatic_retry(self):
        self.decide(True)
        self.resources(gone=True)
        self.send.side_effect = TimeoutError("private-message")
        self.process()
        self.process()
        self.check_alert("disk-unknown")
        self.send.assert_called_once()

    def test_restart_after_interrupt_before_confirmation(self):
        self.decide()
        (self.folder/"Terminate.intent").touch()
        stop = Event()
        stop.set()
        run_dispatch(self.folder,self.lease,self.refresh,self.send,stop,
                     witness=self.witness,creation_settled=True)
        self.check_alert("vm-unknown")
        self.send.assert_not_called()

    def test_explicit_non_submission_is_not_an_unknown_response(self):
        self.decide()
        self.resources()
        with patch("aws_reclaim.same_decision",side_effect=[True,False]):
            self.process()
        self.process()
        self.check_alert("vm-held")
        self.send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
