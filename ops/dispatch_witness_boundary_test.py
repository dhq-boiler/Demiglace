"""An authenticated but lost response must not make a predecessor reusable."""
import http.client
from pathlib import Path
import socket
import ssl
import tempfile
import time
import unittest

from dispatch_witness import ZERO, initialize, lookup
from dispatch_witness_test import serve
from handoff_transport_test import certificate


class ReceiptTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        folder=root/"server"
        public=certificate(folder,"localhost")
        (folder/"peer.pem").write_bytes(certificate(root/"web","client"))
        certificate(root/"other","client")
        self.database=folder/"history.db"
        initialize(self.database)
        self.port=self.enterContext(serve(folder))

        def connect(name):
            context=ssl.create_default_context(cadata=public.decode("ascii"))
            context.load_cert_chain(root/name/"identity.pem")
            raw=socket.create_connection(("127.0.0.1",self.port),timeout=4)
            return context.wrap_socket(raw,server_hostname="localhost")
        self.connect=connect

    def post(self, packet, name="web", drop=False):
        request=b"POST /v1/advance HTTP/1.1\r\nHost: localhost\r\nContent-Length: "+str(len(packet)).encode()+b"\r\n\r\n"
        with self.connect(name) as client:
            client.sendall(request+packet)
            if drop:
                deadline=time.monotonic()+4
                while time.monotonic()<deadline and lookup(self.database)==ZERO.encode():
                    time.sleep(.05)
                return
            with http.client.HTTPResponse(client) as result:
                result.begin()
                return result.status,result.read()

    def test_untrusted_peer_and_bad_payloads_leave_witness_unchanged(self):
        with self.assertRaises((ssl.SSLError,ConnectionError,http.client.RemoteDisconnected)):
            self.post((ZERO+"1"*64).encode(),name="other")
        for bad in (b"0"*127, b"A"*129, b"X"*128):
            self.assertEqual(self.post(bad),(400,b""))
        self.assertEqual(lookup(self.database),ZERO.encode())
        with self.assertRaises(FileExistsError):
            initialize(self.database)

    def test_lost_receipt_and_restart(self):
        first=(ZERO+"A"*64).encode()
        self.post(first,drop=True)
        self.assertEqual(lookup(self.database),b"A"*64)
        with serve(self.database.parent) as port:
            self.port=port
            self.assertEqual(self.post(first),(409,b""))
            self.assertEqual(self.post((ZERO+"B"*64).encode()),(409,b""))
            self.assertEqual(self.post(b"A"*64+b"B"*64),(201,b"B"*64))


if __name__=="__main__":
    unittest.main()

