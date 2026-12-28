"""Local mTLS between the mock EC2 sender and an independently stopped reservation process."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
from threading import Event, Timer
from time import monotonic
import unittest
from uuid import uuid4

from aws_launch_monitor import ACK, HEADER, notify_unresolved, provision, reconcile, reserve, restore, run_monitor, scope
from aws_launch_recovery import UnresolvedLaunch
from aws_launch_recovery_test import LaunchFixture
from aws_reclaim import DLL
from aws_watch_test import webhook
from dispatch_witness import lookup
from handoff_transport import identity, MAX
from handoff_transport_test import certificate


class MonitorTest(LaunchFixture):
    def setUp(self):
        super().setUp()
        root = self.monitor.parent
        self.sender = root / "sender"
        self.keys = root / "receiver"
        self.control = root / "control"
        self.control.mkdir()
        self.history = self.control / "history.db"
        self.config = self.control / "launch.json"
        client = certificate(self.sender, "launcher")
        server = certificate(self.keys, "127.0.0.1")
        (self.keys / "peer.pem").write_bytes(client)
        (self.sender / "peer.pem").write_bytes(server)
        start = datetime.now(timezone.utc).replace(microsecond=0)
        key = self.lease["plan"]["key"]
        key["scope"]["zone"] = "ap-northeast-1a"
        self.data = dict(Project=key["project"], Run=key["run"], Attempt=key["id"],
                         Issued=start.isoformat(), Pause=False)
        plan = dict(self.lease["plan"], key=key, symbolDigest="pdb", imageId="ami-0123456789abcdef0",
                    quoteExpires=(start+timedelta(minutes=10)).isoformat(),
                    deadline=(start+timedelta(minutes=30)).isoformat())
        self.approved = dict(plan=plan, account="000000000000", subnet="subnet-00000001",
                             securityGroup="sg-00000002", clientToken=self.attempt)
        self.config.write_text(json.dumps(self.approved))
        provision(self.history, self.approved)
        self.pool = ThreadPoolExecutor(4)
        self.addCleanup(self.pool.shutdown)

    @staticmethod
    def stop(child):
        if child.poll() is None:
            child.kill()
        child.wait(timeout=6)
        for pipe in (child.stdin, child.stdout, child.stderr):
            if pipe:
                pipe.close()

    def spawn(self, command):
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, cwd=Path(__file__).parent, text=True)
        self.addCleanup(self.stop, child)
        return child

    def line(self, child):
        line = self.pool.submit(child.stdout.readline).result(timeout=10)
        if not line:
            child.wait(timeout=6)
            self.fail(child.stderr.read()[:800])
        return line.strip()

    def receiver(self, pause=None):
        entry = ["-m", "aws_launch_monitor"]
        if pause:
            entry = ["-c", """
from pathlib import Path
import json, sys
import aws_launch_monitor as receiver
phase, keys, inbox, history, config = sys.argv[1:]
lookup = receiver.lookup
def checkpoint(path, change=None):
    if change and phase == 'published':
        print(phase)
        input()
    result = lookup(path, change)
    if change and phase == 'committed':
        print(phase)
        input()
    return result
receiver.lookup = checkpoint
receiver.serve(Path(keys), Path(inbox), Path(history), json.loads(Path(config).read_bytes()))
""", pause]
        child = self.spawn([sys.executable, "-B", "-u", *entry,
                            self.keys, self.monitor, self.history, self.config])
        self.port = int(self.line(child))
        return child

    def invoke(self, folder=None, **kwargs):
        child = self.spawn(["dotnet", DLL, "--monitored-launch-fixture", folder or self.sender])
        child.stdin.write(json.dumps(dict(self.data, Port=self.port, **kwargs))+"\n")
        child.stdin.flush()
        return child

    def result(self, child):
        result = json.loads(self.line(child))
        self.assertEqual(child.wait(timeout=8), 0)
        return result

    def test_send_then_lose_both_processes(self):
        receiver = self.receiver()
        sender = self.invoke(Pause=True)
        self.assertEqual(self.line(sender), "sent")
        self.stop(sender)
        self.stop(receiver)
        shutil.rmtree(self.sender)
        shutil.rmtree(self.keys)
        raw = self.receipt.read_bytes()
        self.assertNotIn(b"fixture-session", raw)
        self.assertEqual(lookup(self.history), sha256(raw).hexdigest().upper().encode())
        self.configure_inventory(raw)
        self.discovery(more=True)
        self.sources()
        lease = restore(self.monitor, self.history, self.approved, self.folder, self.refresh)
        self.assertEqual(lease, self.lease)
        self.sources()
        self.scan()
        self.assertEqual(self.watch(stop=True), "Terminate")
        self.assertEqual(json.loads((self.folder/"journal.json").read_bytes())["decision"]["target"],self.vm)
        self.ec2.assert_no_pending_responses()
        self.sts.assert_no_pending_responses()

    def packet(self, **kwargs):
        return json.dumps(dict(self.approved, submitted=self.data["Issued"]) | kwargs).encode()

    def held(self, sender):
        self.assertEqual(self.result(sender), dict(state="Held", Sends=0, Valid=False))

    def transmit(self, data):
        context, pin = identity(self.sender, False)
        with socket.create_connection(("127.0.0.1",self.port), timeout=4) as sock:
            with context.wrap_socket(sock, server_hostname="127.0.0.1") as stream:
                self.assertEqual(stream.getpeercert(binary_form=True), pin)
                stream.sendall(HEADER+len(data).to_bytes(4,"big")+data)
                try:
                    return stream.recv(256)
                except ConnectionResetError:
                    return b""

    def test_same_packet_is_not_a_second_grant(self):
        self.receiver()
        packet = self.packet()
        self.assertEqual(self.transmit(packet), ACK+sha256(packet).digest())
        self.assertEqual(self.transmit(packet), b"")
        self.held(self.invoke())
        self.assertEqual(self.receipt.read_bytes(), packet)

    def test_sender_folders_race_for_one_monitor_reservation(self):
        self.receiver()
        other = self.monitor.parent / "other"
        shutil.copytree(self.sender, other)
        results = [self.result(child) for child in (self.invoke(), self.invoke(other))]
        self.assertCountEqual(results, [dict(state="Reconcile", Sends=1, Valid=True),
                                        dict(state="Held", Sends=0, Valid=False)])
        self.assertEqual(lookup(self.history), sha256(self.receipt.read_bytes()).hexdigest().upper().encode())

    def test_receiver_killed_after_commit_before_reply(self):
        receiver = self.receiver("committed")
        sender = self.invoke()
        self.assertEqual(self.line(receiver), "committed")
        self.stop(receiver)
        self.held(sender)
        self.assertEqual(lookup(self.history),sha256(self.receipt.read_bytes()).hexdigest().upper().encode())
        with self.assertRaises(ValueError):
            reserve(self.monitor, self.history, self.approved, self.packet())
        self.configure_inventory(self.receipt.read_bytes())
        self.discovery([])
        with self.assertRaises(UnresolvedLaunch):
            restore(self.monitor, self.history, self.approved, self.folder, self.refresh)
        self.assertFalse((self.folder/"lease.json").exists())
        self.assertTrue((self.monitor/(self.attempt+".unresolved")).is_file())

    def test_receiver_killed_before_commit_never_acknowledges_on_restart(self):
        receiver = self.receiver("published")
        sender = self.invoke()
        self.assertEqual(self.line(receiver), "published")
        self.stop(receiver)
        self.held(sender)
        self.assertTrue(self.receipt.is_file())
        self.assertEqual(lookup(self.history),scope(self.approved))
        self.receiver()
        (self.sender / (self.attempt+".intent")).unlink()
        self.held(self.invoke())
        with self.assertRaises(ValueError):
            restore(self.monitor, self.history, self.approved, self.folder, None)
        self.assertFalse((self.folder/"lease.json").exists())

    def test_request_scope_and_freshness_before_publishing(self):
        self.receiver()
        self.held(self.invoke(Run=str(uuid4())))
        plan = deepcopy(self.approved["plan"])
        plan["key"]["scope"]["zone"] = "ap-northeast-1b"
        invalid = deepcopy(plan)
        invalid["key"]["project"] = 1
        duplicate = self.packet()[:-1]+b', "account": "000000000000"}'
        for data in [self.packet(account="111111111111"), self.packet(plan=plan), self.packet(plan=invalid),
                     self.packet(securityGroup="sg-0000000c"), self.packet(unknown=True),
                     self.packet(subnet="subnet-0000000b"), self.packet(clientToken=uuid4().hex),
                     self.packet(submitted=(datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat()),
                     b"[]", b"{", b"", b"x"*(MAX+1), duplicate]:
            with self.subTest(length=len(data)):
                self.assertEqual(self.transmit(data), b"")
                self.assertFalse(self.receipt.exists())
                self.assertEqual(lookup(self.history),scope(self.approved))
        self.assertTrue(self.transmit(self.packet()).startswith(ACK))

    def test_other_caller_and_other_peer_are_rejected(self):
        self.receiver()
        unknown = self.monitor.parent / "unknown"
        certificate(unknown, "other")
        (unknown/"peer.pem").write_bytes((self.sender/"peer.pem").read_bytes())
        self.held(self.invoke(unknown))
        (self.sender/"peer.pem").write_bytes(certificate(self.monitor.parent/"wrong", "127.0.0.1"))
        self.held(self.invoke())
        self.assertFalse(self.receipt.exists())
        self.assertEqual(lookup(self.history), scope(self.approved))

    def test_receipt_loss_cannot_regrant_or_bind(self):
        data = self.packet()
        reserve(self.monitor,self.history,self.approved,data)
        self.receipt.unlink()
        with self.assertRaises(ValueError):
            reserve(self.monitor,self.history,self.approved,data)
        with self.assertRaises(FileNotFoundError):
            restore(self.monitor,self.history,self.approved,self.folder,None)
        self.assertFalse(self.receipt.exists())

    def test_history_rollback_and_missing_history_do_not_authorize_another_send(self):
        packet = self.packet()
        backup = self.history.read_bytes()
        reserve(self.monitor, self.history, self.approved, packet)
        self.history.write_bytes(backup)
        with self.assertRaises(FileExistsError):
            reserve(self.monitor, self.history, self.approved, packet)
        self.history.unlink()
        with self.assertRaises(sqlite3.OperationalError):
            reserve(self.monitor, self.history, self.approved, packet)
        self.assertFalse(self.history.exists())

    def test_rolled_back_history_with_a_receipt_warns_before_the_quote_expires(self):
        backup = self.history.read_bytes()
        reserve(self.monitor, self.history, self.approved, self.packet())
        self.history.write_bytes(backup)
        stop = Event()
        notices = []
        def notify(folder, gap):
            notices.append(gap)
            stop.set()
            return True
        timer = Timer(4, stop.set)
        timer.start()
        try:
            run_monitor(self.monitor,self.history,self.approved,self.folder,
                        lambda: self.fail("no credentials for a conflicting history"),stop,notify)
        finally:
            timer.cancel()
            timer.join()
        self.assertEqual(len(notices),1)
        self.assertIsNone(notices[0]["submitted"])
        self.assertFalse((self.folder/"lease.json").exists())

    def test_late_delivery_never_consumes_the_approved_slot(self):
        start = datetime.now(timezone.utc)-timedelta(seconds=31)
        self.approved["plan"]["deadline"] = (start+timedelta(minutes=30)).isoformat()
        history = self.control/"older.db"
        provision(history, self.approved)
        with self.assertRaises(ValueError):
            reserve(self.monitor, history, self.approved, self.packet(submitted=start.isoformat()))
        self.assertEqual(lookup(history),scope(self.approved))
        self.assertFalse(self.receipt.exists())

    def routes(self):
        routes = {}
        receivers = []
        for name in ("admin", "webhook"):
            folder = self.control / name
            folder.mkdir()
            secret = uuid4().hex
            server, pin = webhook(folder, secret)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            routes[name] = dict(url=f"https://127.0.0.1:{server.server_port}/{name}",
                                token=secret, certificateSha256=pin)
            receivers.append(server)
        self.save("routes",routes)
        return receivers

    def test_unknown_then_discovered_during_notice_retry(self):
        self.receiver()
        self.assertEqual(self.result(self.invoke()), dict(state="Reconcile", Sends=1, Valid=True))
        self.configure_inventory(self.receipt.read_bytes())
        admin, hook = self.routes()
        admin.status = 204
        self.discovery([])
        self.discovery()
        self.sources()
        stop = Event()
        timeout = Timer(38,stop.set)
        timeout.start()
        try:
            lease = reconcile(self.monitor,self.history,self.approved,self.folder,self.refresh,stop,notify_unresolved)
        finally:
            timeout.cancel()
            timeout.join()
        self.assertEqual(lease, self.lease)
        self.assertEqual(self.refresh.call_count, 2)
        self.assertEqual(admin.events, hook.events)
        self.assertEqual(len(hook.events), 1)
        original = hook.events[0]
        self.assertEqual(original[1]["reason"], "creation-unknown")
        self.assertEqual(original[1]["remaining"], ["Unknown"])
        self.assertNotIn(self.vm, str(original))
        self.assertNotIn("fixture", str(original))
        hook.status = 204
        self.sources()
        self.scan()
        self.assertEqual(self.watch(stop=True), "Terminate")
        self.assertEqual(self.watch(stop=True), "Terminate")
        self.assertEqual(admin.events, [original])
        self.assertEqual(hook.events, [original,original])
        self.ec2.assert_no_pending_responses()
        self.sts.assert_no_pending_responses()

    def test_damaged_receipt_uses_only_the_approved_identity_for_warning(self):
        self.receiver()
        self.assertEqual(self.result(self.invoke())["Sends"], 1)
        self.receipt.write_bytes(b"not an approved identity")
        admin, hook = self.routes()
        admin.status = hook.status = 204
        stop = Event()
        def notify(folder, gap):
            self.assertEqual(gap, dict(run=self.data["Run"], attempt=self.data["Attempt"], region="ap-northeast-1",
                                       submitted=None))
            stop.set()
            return notify_unresolved(folder,gap)
        result = reconcile(self.monitor,self.history,self.approved,self.folder,
                           lambda: self.fail("must not query"),stop,notify)
        self.assertIsNone(result)
        self.assertTrue(stop.is_set())
        self.assertEqual(admin.events,hook.events)
        self.assertEqual(len(admin.events),1)
        self.assertEqual(admin.events[0][1]["elapsedSeconds"],0)
        self.assertNotIn("not an approved identity", str(admin.events))
        self.assertFalse((self.folder/"lease.json").exists())

    def test_monitor_waits_before_send_and_restarts_without_launcher_or_transport(self):
        receiver = self.receiver()
        stop = Event()
        sender_ready = Event()
        notices = []
        def credentials():
            if not sender_ready.wait(8):
                raise TimeoutError()
            return self.refresh()
        def start():
            return self.pool.submit(run_monitor, self.monitor, self.history, self.approved,
                                    self.folder, credentials, stop, lambda *args: notices.append(True))
        def wait(task, condition):
            until = monotonic()+12
            while not condition():
                if task.done():
                    task.result()
                    self.fail("monitor exited before publication")
                self.assertLess(monotonic(), until)
                stop.wait(.05)
        def scanned():
            try:
                scan = json.loads((self.folder/"scan.json").read_bytes())
                return scan["complete"] and scan["creationSettled"] and len(scan["resources"]) == 3
            except FileNotFoundError:
                return False
        for restart in (False,True):
            if restart:
                self.stop(receiver)
                shutil.rmtree(self.sender)
                shutil.rmtree(self.keys)
                (self.folder/"scan.json").unlink()
                self.sources()
            stop.clear()
            task = start()
            try:
                if not restart:
                    wait(task, (self.folder/"launch-monitor.lock").exists)
                    with self.assertRaises(OSError):
                        start().result(timeout=3)
                    self.assertFalse((self.folder/"lease.json").exists())
                    self.assertEqual(self.result(self.invoke())["Sends"],1)
                    self.configure_inventory(self.receipt.read_bytes())
                    self.discovery()
                    self.sources()
                    self.sources()
                    sender_ready.set()
                wait(task, scanned)
                self.assertEqual(self.watch(stop=True),"Terminate")
            finally:
                stop.set()
                task.result(timeout=12)
            self.assertFalse(notices)
            self.ec2.assert_no_pending_responses()
            self.sts.assert_no_pending_responses()
        self.assertEqual(self.refresh.call_count,3)

    def test_compromised_or_stale_receipt_does_not_request_credentials(self):
        packet = self.packet()
        reserve(self.monitor, self.history, self.approved, packet)
        def never():
            self.fail("No SDK access for a conflicting scope")
        with self.assertRaises(ValueError):
            restore(self.monitor, self.history, dict(self.approved, account="111111111111"), self.folder, never)
        self.receipt.write_bytes(packet+b" ")
        with self.assertRaises(ValueError):
            restore(self.monitor, self.history, self.approved, self.folder, never)
        self.assertFalse((self.folder/"lease.json").exists())


if __name__ == "__main__":
    unittest.main()
