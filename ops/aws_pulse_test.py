"""Offline checks for the monitor-to-observer boundary."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import aws_pulse as relay


def stamp(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


class PulseTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.path = self.directory/"pulse.json"
        self.key = dict(id=str(uuid4()), run=str(uuid4()))
        lease = dict(plan=dict(key=self.key), submitted=stamp(1000))
        (self.directory/"lease.json").write_text(json.dumps(lease))
        self.assertEqual(self.send(), "updated")
        self.first = self.path.read_bytes()

    def send(self, now=1100, remote=None, delay=0, **fields):
        pulse = dict(attempt=self.key["id"], run=self.key["run"], at=stamp(now), closed=False)
        pulse.update(fields)
        wire = str(remote or now)+"\n"+json.dumps(pulse)
        return relay.accept(self.directory, wire.encode(), now-delay, now)

    def test_only_later_report_from_same_run_can_close(self):
        for fields in [dict(run=str(uuid4())), dict(attempt=str(uuid4())), dict(at=stamp(1100)),
                       dict(at=stamp(1099)), dict(at=stamp(1131)), dict(extra=True)]:
            with self.subTest(fields=fields):
                self.send(1130, closed=True, **fields)
                self.assertEqual(self.path.read_bytes(), self.first)
        self.assertEqual(self.send(1130, closed=True), "closed")
        self.assertEqual(self.send(1131), "unchanged")
        self.assertIs(json.loads(self.path.read_bytes())["closed"], True)

    def test_excessive_delay_clock_difference_and_gap_do_not_reset_timeout(self):
        for kwargs in [dict(remote=1110), dict(remote=1140), dict(delay=6), dict(closed=1)]:
            self.send(1130, **kwargs)
            self.assertEqual(self.path.read_bytes(), self.first)
        self.assertEqual(self.send(1160, closed=True), "gap")
        self.assertEqual(self.send(1161), "gap")
        self.assertEqual(self.path.read_bytes(), self.first)

    def test_disconnection_timeout_and_bad_payload_preserve_last_report(self):
        for error in [subprocess.TimeoutExpired("ssh",5), subprocess.CalledProcessError(255,"ssh"),
                      OSError("not available")]:
            with patch.object(relay.sp, "check_output", side_effect=error):
                self.assertEqual(relay.pull(self.directory, []), "unreachable")
        with patch.object(relay.time, "time", return_value=1130):
            for packet in [b'1130\n{"run":1,"run":2}', b'1130\n{', b'1130\n'+b'x'*1025, b'1130\n\xff']:
                with patch.object(relay.sp, "check_output", return_value=packet):
                    self.assertNotEqual(relay.pull(self.directory, []), "updated")
        self.assertEqual(self.path.read_bytes(), self.first)
        self.assertEqual(self.send(1140), "updated")

    def test_only_exact_final_report_is_eligible_for_redelivery(self):
        self.assertEqual(self.send(1130, closed=True), "closed")
        original = self.path.read_bytes()
        self.assertEqual(self.send(1135, at=stamp(1130), closed=True), "closed")
        self.assertEqual(self.send(1135, closed=True), "unchanged")
        self.assertEqual(self.send(1190, at=stamp(1130), closed=True), "stale")
        self.assertEqual(self.path.read_bytes(), original)

    def test_receipt_waits_for_cleanup_check_and_rejects_changed_evidence(self):
        self.send(1130, closed=True)
        for code in [2, 5]:
            with patch.object(relay.sp, "run", return_value=subprocess.CompletedProcess([], code)) as invoke:
                self.assertFalse(relay.acknowledge(self.directory, "local", "b"*64))
                self.assertEqual(invoke.call_count, 1)
        def replace(*args, **kwargs):
            self.path.write_bytes(self.first)
            return subprocess.CompletedProcess([], 0)
        with patch.object(relay.sp, "run", side_effect=replace) as invoke:
            self.assertFalse(relay.acknowledge(self.directory, "local", "b"*64))
            self.assertEqual(invoke.call_count, 1)

    def test_receipt_retry_uses_same_bytes_without_changing_source(self):
        self.send(1130, closed=True)
        expected = self.path.read_bytes()
        success = subprocess.CompletedProcess([], 0)
        with patch.object(relay.sp, "run", side_effect=[success, OSError(), success, success]) as invoke:
            self.assertFalse(relay.acknowledge(self.directory, "ssh", "a"*64))
            self.assertTrue(relay.acknowledge(self.directory, "ssh", "a"*64))
            for call in invoke.call_args_list[1::2]:
                self.assertEqual(call.kwargs["input"], expected)
                self.assertIn("StrictHostKeyChecking=yes", call.args[0])
                self.assertIn("docker exec -i "+"a"*64, call.args[0][-1])

    def test_source_is_fixed_and_only_full_container_id_is_accepted(self):
        for name in ["", "alias", "a"*63, "a"*64+";"]:
            with self.assertRaises(ValueError):
                relay.command("ssh",name)
        cmd = relay.command("ssh","a"*64)
        self.assertIn("StrictHostKeyChecking=yes",cmd)
        self.assertIn("ForwardAgent=no",cmd)
        self.assertIn("docker exec "+"a"*64,cmd[-1])
        self.assertIn("/tmp/pulse.json",cmd[-1])


if __name__ == "__main__":
    unittest.main()
