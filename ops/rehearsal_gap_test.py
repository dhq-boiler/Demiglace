"""Synthetic loopback observation timing without cloud credentials or host clock changes."""
from contextlib import redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

from rehearsal_monitor import observe_inventory


class InventoryContinuity(unittest.TestCase):
    def test_invalid_scan_cannot_confirm_or_forward_untrusted_values(self):
        scope = dict(attempt="trial",run="run",region="test",provider="azure")
        clean = dict(scope,complete=True,creationSettled=True,remaining=[])
        sample = json.dumps(clean)
        damaged = [json.dumps(dict(clean,remaining=x)) for x in
                   (None,"Disk",["private-id"],[{}],["Disk"]*7)]
        damaged += [json.dumps({k:v for k,v in clean.items() if k!="remaining"}),
                    "null","{",sample[:-1]+', "remaining":["Disk"], "remaining":[]}']
        for bad in damaged:
            with self.subTest(bad=bad):
                alerts = []
                output = StringIO()
                with patch("rehearsal_monitor.time.monotonic", return_value=0) as clock, redirect_stdout(output):
                    def inventory():
                        for tick,line in [(0,sample),(30,bad),(31,sample),(61,sample)]:
                            clock.return_value = tick
                            yield line
                    observe_inventory(scope, inventory(),lambda _,a: alerts.append(a))
                self.assertEqual(output.getvalue().splitlines(),["observing","uncertain","observing","closed"])
                self.assertEqual([(a["reason"],a["remaining"]) for a in alerts],
                                 [("invalid-input",["Unknown"]),("closed",[])])

    def test_disconnected_pipe_reports_unknown_before_exiting(self):
        alerts=[]
        with self.assertRaisesRegex(ValueError,"Input stopped"):
            observe_inventory({},iter([]),lambda _,a: alerts.append(a))
        self.assertEqual([(a["reason"],a["remaining"]) for a in alerts],[("invalid-input",["Unknown"])])

    def scans(self, ticks):
        scope = dict(attempt="trial", run="run", region="test", provider="azure")
        sample = json.dumps(dict(scope, complete=True, creationSettled=True, remaining=[]))
        alerts = []
        output = StringIO()
        with patch("rehearsal_monitor.time.monotonic", return_value=0) as clock, redirect_stdout(output):
            def inventory():
                for tick in ticks:
                    clock.return_value = tick
                    yield sample
            observe_inventory(scope, inventory(), lambda _, alert: alerts.append(alert))
        return [(a["reason"],a["elapsedSeconds"]) for a in alerts], output.getvalue().splitlines()

    def test_first_scan_timeout_requires_two_subsequent_empty_scans(self):
        for delay in (60,61,300):
            with self.subTest(delay=delay):
                alerts, replies = self.scans([delay,delay+1,delay+30,delay+31])
                self.assertEqual(alerts, [("inventory-stale",delay),("closed",delay+31)])
                self.assertEqual(replies, ["uncertain","observing","observing","closed"])

    def test_first_scan_before_timeout_starts_clean_sequence(self):
        self.assertEqual(self.scans([59.5,89.5])[0], [("closed",89)])

    def test_stale_interval_requires_new_empty_pair(self):
        for gap in (60,61,300):
            with self.subTest(gap=gap):
                alerts, replies = self.scans([1,1+gap,2+gap,31+gap,32+gap])
                self.assertEqual(alerts, [("inventory-stale",1+gap),("closed",32+gap)])
                self.assertEqual(replies, ["observing","uncertain","observing","observing","closed"])

    def test_fresh_pair_can_close(self):
        for gap in (30,59.99):
            self.assertEqual(self.scans([0,gap])[0], [("closed",int(gap))])

    def test_short_intervals_do_not_reset_first_empty(self):
        self.assertEqual(self.scans([0,12,24,30])[1], ["observing"]*3+["closed"])


if __name__=="__main__":
    unittest.main()
