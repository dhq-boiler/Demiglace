"""Synthetic loopback observation timing without cloud credentials or host clock changes."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from subprocess import Popen, TimeoutExpired
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from rehearsal_monitor import ReportedStop, monitored_rehearsal, observe_inventory, watch_observer


class ProducerExit(unittest.TestCase):
    def test_idle_heartbeat_keeps_healthy_observer_until_clean_exit(self):
        child=Mock()
        child.wait.side_effect=[TimeoutExpired('observer',60),0]
        with patch('rehearsal_monitor.recovery_client') as client, \
             patch('rehearsal_monitor.time.monotonic',side_effect=[0,60]):
            watch_observer(child,{},0,Mock(side_effect=[0,50]))
        client.assert_not_called()
        child.poll.assert_not_called()
        self.assertEqual(child.wait.call_count,2)

    def test_observer_deadline_follows_last_heartbeat_and_reports_once(self):
        for last in (0, 50):
            with self.subTest(last=last), patch('rehearsal_monitor.recovery_client') as client:
                child=Mock()
                child.poll.return_value=None
                clock=[0]
                waits=[]
                def wait(timeout):
                    waits.append(timeout)
                    clock[0]+=timeout
                    raise TimeoutExpired("observer",timeout)
                child.wait.side_effect=wait
                post=Mock()
                client.return_value=({},post)
                with patch('rehearsal_monitor.time.monotonic',side_effect=lambda:clock[0]):
                    watch_observer(child,{},0,lambda:min(clock[0],last))
                self.assertEqual(waits,[60,50] if last else [60])
                post.assert_called_once()
                self.assertEqual(post.call_args.args[1]['elapsedSeconds'],last+60)
                child.kill.assert_not_called()

    def test_only_unreported_monitor_death_sends_one_fallback_alert(self):
        for code in (0,ReportedStop.exit_code,1,-9):
            with self.subTest(code=code), patch('rehearsal_monitor.recovery_client') as client:
                child=Mock()
                child.wait.return_value=code
                post=Mock()
                client.return_value=({},post)
                with patch('rehearsal_monitor.time.monotonic',return_value=47):
                    watch_observer(child,{},42,lambda:42)
                if code in (0,ReportedStop.exit_code):
                    client.assert_not_called()
                    continue
                post.assert_called_once()
                route,body=post.call_args.args
                self.assertEqual(route,'recovery-alerts')
                self.assertEqual(body['reason'],'monitor-unreachable')
                self.assertEqual(body['remaining'],['Unknown'])
                self.assertEqual(body['elapsedSeconds'],5)

    def test_interruption_preserves_error_and_reports_incomplete_inventory(self):
        child_code="""
from pathlib import Path
import json,sys
sys.path.insert(0,sys.argv[1])
from rehearsal_monitor import ReportedStop, observe_inventory
next(sys.stdin)
print('{}',flush=True)
next(sys.stdin)
print('ready',flush=True)
print('heartbeat',flush=True)
def record(route,body):
    with Path(sys.argv[2]).open('a',encoding='utf-8') as out:
        print(json.dumps([route,body['reason'],body['remaining']]),file=out)
try:
    observe_inventory({},sys.stdin,record)
except ReportedStop:
    sys.exit(ReportedStop.exit_code)
"""
        for phase in ('submit','before_scan','after_scan','return_without_closure'):
            with self.subTest(phase=phase),TemporaryDirectory() as tmp:
                log=Path(tmp)/'alerts'
                def observer(command,**options):
                    return Popen([sys.executable,'-I','-c',child_code,str(Path(__file__).parent),str(log)],**options)
                submissions=[]
                def submit():
                    submissions.append(1)
                    if phase=='submit':
                        raise ValueError('submission interrupted')
                expected={
                    'submit':(ValueError,'submission interrupted'),
                    'return_without_closure':(RuntimeError,'Monitor did not confirm closure')
                }.get(phase,(InterruptedError,'producer stopped'))
                with patch('rehearsal_monitor.subprocess.Popen',side_effect=observer):
                    with self.assertRaisesRegex(*expected):
                        with monitored_rehearsal({},submit,lambda scope:{}) as (scan,state):
                            if phase=='after_scan':
                                self.assertEqual(scan(dict(remaining=[],complete=True,creationSettled=True)),'observing')
                            if phase!='return_without_closure':
                                raise InterruptedError('producer stopped')
                self.assertEqual(submissions,[1])
                self.assertTrue(log.exists(),'monitor did not receive EOF')
                self.assertEqual(json.loads(log.read_text()),['recovery-alerts','invalid-input',['Unknown']])


class InventoryContinuity(unittest.TestCase):
    def test_residual_observation_and_unknown_inventory_are_distinct(self):
        for provider,reason in (("aws","cleanup-failed"),("azure","resources-present"),("gcp","resources-present")):
            with self.subTest(provider=provider):
                scope = dict(attempt="trial",run="run",region="test",provider=provider)
                clean = dict(scope,complete=True,creationSettled=True,remaining=[])
                alerts = []
                output = StringIO()
                unknown = "cleanup-failed" if provider=="aws" else "invalid-input"
                with patch("rehearsal_monitor.time.monotonic",return_value=0) as clock, redirect_stdout(output):
                    def inventory():
                        for tick,remaining in [(0,[]),(30,["Disk"]),(31,["Unknown"]),(32,[]),(61,[]),(62,[])]:
                            clock.return_value = tick
                            yield json.dumps(dict(clean,remaining=remaining))
                    observe_inventory(scope,inventory(),lambda _,a:alerts.append(a))
                self.assertEqual([(a["reason"],a["remaining"],a["elapsedSeconds"]) for a in alerts],
                                 [(reason,["Disk"],30),(unknown,["Unknown"],31),("closed",[],62)])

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
