"""Contract boundaries for the synthetic C06 receiver, with ephemeral local peers."""
from concurrent.futures import ThreadPoolExecutor
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import socket
import subprocess
import sys
from contextlib import contextmanager
from threading import Timer

from handoff_transport_test import certificate

import handoff_transport as wire


class Boundary(unittest.TestCase):
    def setUp(self):
        self.expected = dict(project="a", attempt="b", run="c", provider="azure", region="test",
                             quote="q", refresh="f")
        scope = dict(provider="Azure", region="test", accountRef="demiglace-trial")
        key = dict(project="a", id="b", run="c", scope=scope)
        self.row = dict(request=dict(plan=dict(key=key, quoteId="q")), acceptedRefresh="f",
                        state="Unknown", operation="synthetic")
        self.packet = json.dumps(self.row).encode()
        self.expected["digest"] = self.digest(self.packet)

    @staticmethod
    def digest(packet):
        return hashlib.sha256(packet).hexdigest().upper()

    def test_no_cross_binding(self):
        self.assertEqual(wire.verify(self.packet, self.expected).hex().upper(), self.expected["digest"])
        for key in self.expected:
            with self.subTest(field=key), self.assertRaises(ValueError):
                wire.verify(self.packet, dict(self.expected, **{key:"gcp" if key=="provider" else "other"}))

    def test_ambiguous_and_invalid_packets_even_with_matching_digest(self):
        duplicate = b'{"operation":"extra",'+self.packet[1:]
        for packet in (duplicate, b"", self.packet+b" "*wire.MAX,
                       json.dumps(dict(self.row,state="Pending")).encode(),
                       json.dumps(dict(self.row,operation="")).encode(),
                       self.packet.replace(b"demiglace-trial",b"default")):
            with self.subTest(size=len(packet)), self.assertRaises(ValueError):
                wire.verify(packet, dict(self.expected,digest=self.digest(packet)))

    def test_lookup_only_needs_a_pinned_mode_and_monitored_receipt(self):
        row=dict(self.row,operation=None,monitorRun="c",lookupOnly=True,notBefore=None)
        packet=json.dumps(row).encode()
        expected=dict(self.expected,digest=self.digest(packet),lookupOnly=True)
        self.assertEqual(wire.verify(packet,expected).hex().upper(),expected["digest"])
        for change in (dict(lookupOnly=False),dict(lookupOnly=1),dict(monitorRun="different"),dict(operation="late"),
                       dict(notBefore="2029-01-01"),dict(acceptedRefresh=None),dict(state="Succeeded")):
            data=json.dumps(dict(row,**change)).encode()
            with self.subTest(change=change),self.assertRaises(ValueError):
                wire.verify(data,dict(expected,digest=self.digest(data)))
        with self.assertRaises(ValueError):
            wire.verify(packet,dict(expected,lookupOnly=False))
        with self.assertRaises(ValueError):
            wire.verify(self.packet,dict(self.expected,lookupOnly=True))

    def test_expiry(self):
        with self.assertRaises(ValueError):
            wire.live(dict(until="2000-01-01T00:00:00+00:00"))

    def retained(self):
        self.row["monitorRun"] = self.expected["run"]
        self.packet = json.dumps(self.row).encode()
        self.expected["digest"] = self.digest(self.packet)
        self.now = datetime.now(timezone.utc)
        return dict(self.expected, lookupOnly=False, issuedAt=(self.now-timedelta(seconds=5)).isoformat(),
                    transferUntil=(self.now+timedelta(seconds=30)).isoformat(),
                    until=(self.now+timedelta(minutes=10)).isoformat())

    def test_retained_receipt_outlives_transfer_but_not_monitor_permission(self):
        expected = self.retained()
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            wire.store(folder, self.packet, expected)
            with patch.object(wire, "datetime", wraps=datetime) as clock:
                clock.now.return_value = datetime.fromisoformat(expected["transferUntil"])
                with self.assertRaises(ValueError):
                    wire.live(expected)
                with self.assertRaises(ValueError):
                    wire.store(folder, self.packet, expected)
                result = wire.read_receipt(folder, expected)
                self.assertEqual(base64.b64decode(result["Packet"]), self.packet)
                clock.now.return_value = datetime.fromisoformat(expected["until"])
                with self.assertRaises(ValueError):
                    wire.read_receipt(folder, expected)

    def test_retained_slot_cannot_be_rebound_or_replaced(self):
        expected = self.retained()
        digest = wire.verify(self.packet, expected)
        self.assertNotEqual(digest, wire.verify(self.packet, self.expected))
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            wire.store(folder, self.packet, expected)
            wire.store(folder, self.packet, dict(reversed(list(expected.items()))))
            original, = folder.iterdir()
            data = original.read_bytes()
            for change in (dict(until=(self.now+timedelta(hours=6)).isoformat()),
                           dict(issuedAt=(self.now-timedelta(minutes=2)).isoformat()),
                           dict(transferUntil=(self.now+timedelta(minutes=2)).isoformat())):
                alternate = dict(expected, **change)
                self.assertNotEqual(digest, wire.verify(self.packet, alternate))
                with self.assertRaises(ValueError):
                    wire.read_receipt(folder, alternate)
                with self.assertRaises(ValueError):
                    wire.store(folder, self.packet, alternate)
            other = self.packet+b" "
            with self.assertRaises(ValueError):
                wire.store(folder, other, dict(expected, digest=self.digest(other)))
            self.assertEqual(original.read_bytes(), data)
            for broken in (data[:10], data[:-1], self.packet, data+b"x"*wire.MAX):
                original.write_bytes(broken)
                with self.assertRaises(ValueError):
                    wire.read_receipt(folder, expected)
                with self.assertRaises(ValueError):
                    wire.store(folder, self.packet, expected)
                self.assertEqual(original.read_bytes(), broken)

    def test_transfer_window_must_fit_monitor_window(self):
        expected = self.retained()
        for change in (dict(transferUntil=None), dict(transferUntil=expected["issuedAt"]),
                       dict(transferUntil="2100-01-01T00:00:00Z"), dict(issuedAt=expected["transferUntil"]),
                       dict(issuedAt="2020-01-01T00:00:00"), dict(until="bad")):
            with self.subTest(change=change), self.assertRaises((ValueError,TypeError)):
                wire.live(dict(expected, **change))

    def test_retained_operation_also_needs_the_monitored_run(self):
        expected = self.retained()
        for bad in (None, "other", ""):
            packet = json.dumps(dict(self.row,monitorRun=bad)).encode()
            with self.assertRaises(ValueError):
                wire.verify(packet,dict(expected,digest=self.digest(packet)))

    def test_only_matching_complete_receipt_confirms_transfer(self):
        with TemporaryDirectory() as tmp, ThreadPoolExecutor(1) as pool:
            sender, receiver = Path(tmp)/"sender", Path(tmp)/"receiver"
            sender_cert = certificate(sender, "sender")
            receiver_cert = certificate(receiver, "localhost")
            (receiver/"peer.pem").write_bytes(sender_cert)
            (sender/"peer.pem").write_bytes(receiver_cert)
            context, _ = wire.identity(receiver, True)
            context.minimum_version = wire.ssl.TLSVersion.TLSv1_2
            def reply(listener, receipt):
                with listener.accept()[0] as client, context.wrap_socket(client, server_side=True) as stream:
                    size = int.from_bytes(wire.read_exact(stream, 4), "big")
                    self.assertEqual(wire.read_exact(stream, size), self.packet)
                    if receipt:
                        stream.sendall(receipt)

            valid = b"stored:"+bytes.fromhex(self.expected["digest"])
            for receipt in (b"", valid[:-1], b"stored:"+bytes(32), valid):
                with self.subTest(length=len(receipt)), socket.create_server(("127.0.0.1",0)) as listener:
                    listener.settimeout(5)
                    response = pool.submit(reply, listener, receipt)
                    args = (sender, "localhost", listener.getsockname()[1],
                            dict(self.expected, until="2099-01-01T00:00:00+00:00"), self.packet)
                    if receipt==valid:
                        wire.send(*args)
                    else:
                        with self.assertRaises((EOFError, ValueError)):
                            wire.send(*args)
                    response.result(timeout=6)

    @contextmanager
    def pipe(self, tmp, expected):
        sender, receiver = Path(tmp)/"sender", Path(tmp)/"receiver"
        if not sender.exists():
            client = certificate(sender, "sender")
            server = certificate(receiver, "receiver")
            (sender/"peer.pem").write_bytes(server)
            (receiver/"peer.pem").write_bytes(client)
        (receiver/"expected.json").write_text(json.dumps(expected))
        args = [sys.executable, "-I", "-B", wire.__file__, "receive",
                "--config", receiver, "--inbox", tmp]
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as process:
            timer = Timer(10, process.kill)
            timer.start()
            try:
                yield wire.PipeTLS(sender, process.stdout, process.stdin, False), process
            finally:
                timer.cancel()
                if process.poll() is None:
                    process.kill()

    def test_pipe_partial_delivery_never_commits(self):
        with TemporaryDirectory() as tmp:
            for size, data in ((0,b""), (wire.MAX+1,b""), (len(self.packet), self.packet[:-1]),
                               (len(self.packet), b"!" + self.packet[1:])):
                with self.subTest(size=size), self.pipe(tmp, dict(self.expected, until="2099-01-01T00:00:00+00:00")) as (stream, process):
                    stream.sendall(size.to_bytes(4,"big")+data)
                    process.stdin.close()
                    self.assertEqual(process.wait(timeout=5), 1)
                    self.assertEqual(process.stderr.read().strip(), b"handoff unavailable")
                    self.assertEqual(list(Path(tmp).glob("*.packet")), [])

    def test_legacy_transfer_cannot_commit_to_retained_slot(self):
        with TemporaryDirectory() as tmp, self.pipe(tmp, self.retained()) as (stream, process):
            stream.sendall(len(self.packet).to_bytes(4,"big")+self.packet)
            process.stdin.close()
            self.assertEqual(process.wait(timeout=5), 1)
            self.assertFalse((Path(tmp)/"accepted.receipt").exists())

    def test_changed_transfer_approval_never_commits_even_before_ack(self):
        expected = self.retained()
        alternate = dict(expected,transferUntil=(self.now+timedelta(minutes=3)).isoformat())
        legacy = dict(self.expected, until=expected["until"])
        with TemporaryDirectory() as tmp:
            for destination in (alternate,legacy):
                with self.pipe(tmp,destination) as (stream,process):
                    with self.assertRaises((EOFError,OSError)):
                        wire.transmit(stream,self.packet,wire.verify(self.packet,expected),retained=True)
                    self.assertEqual(process.wait(timeout=5),1)
                    self.assertFalse((Path(tmp)/"accepted.receipt").exists())
                    self.assertEqual(list(Path(tmp).glob("*.packet")),[])

    def test_receipt_committed_before_lost_ack_survives_replacement(self):
        expected = self.retained()
        digest = wire.verify(self.packet, expected)
        with TemporaryDirectory() as tmp:
            with self.pipe(tmp,expected) as (stream,process):
                stream.sendall(wire.RETAINED+digest+len(self.packet).to_bytes(4,"big")+self.packet)
                self.assertEqual(process.wait(timeout=5),0)
            with self.pipe(tmp,expected) as (stream,process):
                wire.transmit(stream,self.packet,digest,retained=True)
                self.assertEqual(process.wait(timeout=5),0)
            result = wire.read_receipt(Path(tmp),expected)
            self.assertEqual(base64.b64decode(result["Packet"]),self.packet)
            self.assertEqual(len(list(Path(tmp).glob("*.receipt"))),1)

    def test_pipe_max_size_commit_then_missing_ack_is_idempotent(self):
        packet = self.packet.ljust(wire.MAX, b" ")
        expected = dict(self.expected, digest=self.digest(packet), until="2099-01-01T00:00:00+00:00")
        with TemporaryDirectory() as tmp:
            with self.pipe(tmp, expected) as (stream, process):
                stream.sendall(len(packet).to_bytes(4, "big")+packet)
                self.assertEqual(process.wait(timeout=5), 0)
            with self.pipe(tmp, expected) as (stream, process):
                wire.transmit(stream, packet, wire.verify(packet, expected))
                self.assertEqual(process.wait(timeout=5), 0)
            path, = Path(tmp).glob("*.packet")
            self.assertEqual(path.read_bytes(), packet)

    def test_duplicate_concurrent_delivery_and_conflict(self):
        with TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
            folder = Path(tmp)
            futures = [pool.submit(wire.store, folder, self.packet, self.expected) for _ in range(12)]
            for result in futures:
                result.result()
            path, = folder.iterdir()
            self.assertEqual(path.read_bytes(), self.packet)
            path.write_bytes(b"damaged")
            with self.assertRaises(ValueError):
                wire.store(folder, self.packet, self.expected)
            self.assertEqual(path.read_bytes(), b"damaged")


if __name__=="__main__":
    unittest.main()

