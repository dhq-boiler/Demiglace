import json
import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from aws_desktop import EXE, WINDOW, BUTTON, replay, tunnel
from aws_total import D, ROOT, total


class Desktop(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 12, 27, tzinfo=timezone.utc)
        self.now = self.start
        self.cutoff = self.start+timedelta(minutes=25)
        self.binding = dict(account="000000000000", region="ap-northeast-1",
                            endpoint="eice-"+"a"*17, zone="ap-northeast-1a", guest_zone="ap-northeast-1a",
                            address="10.1.1.5", submitted=self.start, deadline=self.cutoff+timedelta(minutes=5))
        self.attempt = uuid4()
        self.button = dict(BUTTON, isEnabled=True, isOffscreen=False, invoke=True)
        self.event = dict(processId=42, eventId=1026, provider=".NET Runtime",
                          timeCreatedUtc=self.start.isoformat(), machineName="private",
                          message="Fixture.exe System.InvalidOperationException: Draft title is empty. "
                                  "Demiglace.Fixture.Program.SaveDraft private")
        self.results = [
            dict(sessionId=str(self.attempt), processId=42, executablePath=EXE, status="initialized"),
            dict(name=WINDOW, controlType="Window", children=[self.button]),
            dict(success=True, method="Invoke", element=self.button),
            [self.event]]
        self.calls = []

    def request(self, method, path, query):
        self.calls.append((method,path,query))
        return self.results[len(self.calls)-1]

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)

    def play(self):
        return replay(self.request, self.attempt, lambda:self.now, self.cutoff, self.advance)

    def test_one_invoke_and_no_raw_log(self):
        result = self.play()
        self.assertEqual(result["status"], "matched")
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual([(m,p) for m,p,_ in self.calls], [
            ("POST","/api/desktop/session/init"), ("GET","/api/desktop/ui-tree"),
            ("POST","/api/desktop/input/invoke"), ("GET","/api/eventlog/crashes")])
        self.assertEqual(self.calls[2][2], dict(BUTTON, sessionId=str(self.attempt), windowTitle=WINDOW))
        self.assertEqual(self.calls[0][2]["executablePath"], r"C:\Work\Demiglace\Fixture.exe")

    def test_fallback_window_or_duplicate_button_never_invoked(self):
        for change in ({"name":"Other"}, {"children":[self.button,self.button]},
                       {"children":[dict(self.button,isOffscreen=True)]}):
            self.calls.clear()
            self.results[1] = dict(name=WINDOW,controlType="Window",children=[self.button]) | change
            with self.assertRaises(ValueError):
                self.play()
            self.assertEqual(len(self.calls),2)

    def test_no_session_reuse(self):
        self.results[0]["status"]="existing"
        with self.assertRaises(ValueError):
            self.play()
        self.assertEqual(len(self.calls),1)

    def test_lost_response_has_no_retry(self):
        def lost(*args):
            value = self.request(*args)
            if len(self.calls)==3:
                raise TimeoutError()
            return value
        with self.assertRaises(TimeoutError):
            replay(lost, self.attempt, lambda:self.now, self.cutoff)
        self.assertEqual(len(self.calls),3)

    def test_unrelated_or_stale_event_is_inconclusive(self):
        for change in (dict(processId=43), dict(message="Fixture.exe"),
                       dict(timeCreatedUtc=(self.start-timedelta(seconds=1)).isoformat())):
            self.calls.clear()
            self.results[3:]=[[self.event | change]]*3
            self.assertEqual(self.play()["status"], "diagnosis-pending")

    def test_late_event_only_repeats_observation(self):
        self.results[3:]=[[], [], [self.event]]
        self.assertEqual(self.play()["status"], "matched")
        self.assertEqual(self.now, self.start+timedelta(seconds=10))
        self.assertEqual([m for m,_,_ in self.calls], ["POST","GET","POST","GET","GET","GET"])

    def test_no_wait_into_cleanup(self):
        self.now=self.cutoff-timedelta(seconds=5)
        self.results[3]=[]
        self.assertEqual(self.play()["status"], "diagnosis-pending")
        self.assertEqual(len(self.calls),4)

    def test_clock_stops_operations(self):
        self.now=self.cutoff
        with self.assertRaises(TimeoutError):
            self.play()
        self.assertFalse(self.calls)

    def test_tunnel_expires_before_recovery(self):
        for seconds in (1500,65,10,6):
            now=self.cutoff-timedelta(seconds=seconds)
            row=tunnel(**self.binding,now=now)["Statement"][0]
            self.assertEqual(row["Action"],"ec2-instance-connect:OpenTunnel")
            c=row["Condition"]
            self.assertEqual(c["IpAddress"]["ec2-instance-connect:privateIpAddress"],"10.1.1.5/32")
            self.assertEqual(c["NumericEquals"]["ec2-instance-connect:remotePort"],8443)
            ttl=c["NumericLessThanEquals"]["ec2-instance-connect:maxTunnelDuration"]
            self.assertEqual(ttl,min(60,seconds-5))
            self.assertEqual(datetime.fromisoformat(c["DateLessThan"]["aws:CurrentTime"])+
                             timedelta(seconds=ttl),self.cutoff)

    def test_reject_unscoped_tunnel(self):
        for change in (dict(address="8.8.8.8"), dict(guest_zone="ap-northeast-1b"),
                       dict(endpoint="*"), dict(deadline=self.cutoff+timedelta(minutes=6)),
                       dict(now=self.cutoff-timedelta(seconds=5))):
            with self.assertRaises(ValueError):
                tunnel(**(dict(self.binding,now=self.start) | change))

    def test_control_is_transfer_only(self):
        area=json.loads((ROOT/"aws-network.json").read_text(encoding="utf8"))["regions"]["ap-northeast-1"]
        args=(D(".04"),area,D(1),D(160),D(".1"),D(".1"),D(0))
        self.assertEqual(total(*args,D(".01"))[0]-total(*args)[0],D(".00114"))
        with self.assertRaises(ValueError):
            total(*args,D("-1"))


if __name__=="__main__":
    unittest.main()
