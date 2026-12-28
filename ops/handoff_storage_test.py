"""C06 process loss at the atomic publication point. No cloud calls."""
from datetime import datetime, timedelta, timezone
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import handoff_transport as wire


def interrupt(stage, folder, packet, expected):
    link = os.link

    def publish(source, destination):
        if stage == "after":
            link(source, destination)
        os._exit(73)

    os.link = publish
    wire.store(folder, packet, expected)


class ReceiptStorage(unittest.TestCase):
    def setUp(self):
        now = datetime.now(timezone.utc)
        key = dict(project="project", id="attempt", run="run",
                   scope=dict(provider="Azure", region="test", accountRef="demiglace-trial"))
        self.packet = json.dumps(dict(request=dict(plan=dict(key=key, quoteId="quote")),
                                      state="Unknown", acceptedRefresh="refresh", monitorRun="run",
                                      lookupOnly=True, operation=None)).encode()
        self.expected = dict(project="project", attempt="attempt", run="run", provider="azure",
                             region="test", quote="quote", refresh="refresh", lookupOnly=True,
                             digest=hashlib.sha256(self.packet).hexdigest().upper(),
                             issuedAt=(now-timedelta(minutes=1)).isoformat(),
                             transferUntil=(now+timedelta(minutes=1)).isoformat(),
                             until=(now+timedelta(minutes=5)).isoformat())

    def crash(self, stage, folder):
        source = json.dumps([self.packet.decode(),self.expected])
        child = subprocess.run([sys.executable,"-B",__file__,"interrupt",stage,str(folder)],
                               input=source,text=True,timeout=10)
        self.assertEqual(child.returncode,73)

    def test_unpublished_bytes_cannot_be_used_to_recover(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.crash("before",folder)
            self.assertTrue(any(folder.iterdir()))
            with self.assertRaises(FileNotFoundError):
                wire.read_receipt(folder,self.expected)
            wire.store(folder,self.packet,self.expected)
            self.assertEqual(wire.read_receipt(folder,self.expected)["Digest"],self.expected["digest"])

    def test_published_receipt_survives_exit_before_ack(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.crash("after",folder)
            result = wire.read_receipt(folder,self.expected)
            self.assertEqual(base64.b64decode(result["Packet"]),self.packet)
            wire.store(folder,self.packet,self.expected)
            self.assertEqual(result,wire.read_receipt(folder,self.expected))
            self.assertEqual(len(list(folder.glob("*.receipt"))),1)

    def test_directory_is_never_treated_as_a_receipt(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            slot, _ = wire.slot(folder,self.expected)
            slot.mkdir()
            with self.assertRaises(ValueError):
                wire.read_receipt(folder,self.expected)
            with self.assertRaises((OSError,ValueError)):
                wire.store(folder,self.packet,self.expected)
            self.assertTrue(slot.is_dir())


if __name__ == "__main__":
    if len(sys.argv)==4 and sys.argv[1]=="interrupt":
        payload, config = json.load(sys.stdin)
        interrupt(sys.argv[2],Path(sys.argv[3]),payload.encode(),config)
    else:
        unittest.main()
