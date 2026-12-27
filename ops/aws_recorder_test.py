"""Windows-only external capture test, isolated trial folders and mTLS loopback."""
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import hashlib
import json
import shutil
import subprocess
import sys
import unittest

from cryptography.hazmat.primitives import hashes
from PIL import Image
import requests

from aws_guest_test import Binding, issue, serve
from aws_recorder import ROOT, AGENT as HOST, SUBJECT, FILES, check_frame, record


KEEP = False
AGENT = False


class ExternalRecording(unittest.TestCase):
    def test_overlay_and_blank_rejected(self):
        for color in ("magenta","white","black"):
            with self.assertRaises(ValueError):
                check_frame(Image.new("RGB",(100,100),color))

    def test_host_loss_closes_its_fixture(self):
        if not AGENT:
            self.skipTest("agent only")
        import ctypes
        import time
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            subject = work/"subject"
            subject.mkdir()
            for name in FILES:
                shutil.copyfile(SUBJECT/name,subject/name)
            (subject/"trial.txt").write_text(f"{uuid4()}\nOriginal\n",encoding="ascii")
            host = subprocess.Popen([HOST],cwd=work)
            pid = work/"launch.pid"
            try:
                deadline = time.monotonic()+8
                while not pid.exists() and host.poll() is None and time.monotonic()<deadline:
                    time.sleep(.025)
                self.assertTrue(pid.exists())
                handle = kernel.OpenProcess(0x00100000,False,int(pid.read_text()))
                self.assertTrue(handle)
                helper = kernel.OpenProcess(0x00100000,False,int((work/"helper.pid").read_text()))
                self.assertTrue(helper)
                try:
                    self.assertEqual(kernel.WaitForSingleObject(helper,0),258)
                    self.assertEqual(kernel.WaitForSingleObject(handle,0),258)
                    host.kill()
                    host.wait(timeout=3)
                    self.assertEqual(kernel.WaitForSingleObject(handle,3000),0)
                    self.assertEqual(kernel.WaitForSingleObject(helper,3000),0)
                    self.assertFalse((work/"agent.json").exists())
                finally:
                    kernel.CloseHandle(helper)
                    kernel.CloseHandle(handle)
            finally:
                if host.poll() is None:
                    host.kill()
                host.wait(timeout=3)

    def test_capture(self):
        with TemporaryDirectory() as tmp, requests.Session() as client:
            root = Path(tmp)
            ca = issue(root,"ca")
            issue(root,"guest",ca)
            cert,_ = issue(root,"controller",ca)
            client.trust_env = False
            client.verify = str(root/"ca")
            client.cert = (str(root/"controller"),str(root/"controller.key"))
            for variant in ("Original","Fixed","Exit"):
                with self.subTest(variant=variant):
                    attempt = uuid4()
                    binding = Binding(attempt,datetime.now(timezone.utc)+timedelta(minutes=2),
                                      cert.fingerprint(hashes.SHA256()).hex(),root)
                    callback = partial(record,attempt=attempt,variant=variant,agent=AGENT)
                    with serve(binding,callback) as url:
                        self.assertEqual(client.post(url,timeout=20,allow_redirects=False).status_code,204)
                        self.assertEqual(client.post(url,timeout=5,allow_redirects=False).status_code,409)
                    evidence = root/str(attempt)/"evidence"
                    self.assertEqual({p.name for p in evidence.iterdir()},{"capture.mp4","steps.json"})
                    data = json.loads((evidence/"steps.json").read_text())
                    self.assertEqual(data["attempt"],str(attempt))
                    self.assertEqual(data["variant"],variant)
                    self.assertGreaterEqual(data["progressUpdates"],4)
                    self.assertEqual(data["exitCode"],73 if variant=="Exit" else 0)
                    self.assertEqual(data["sha256"],hashlib.sha256((evidence/"capture.mp4").read_bytes()).hexdigest())
                    if AGENT:
                        self.assertEqual(data["agent"]["transport"],"named-pipe")
                        self.assertEqual(data["agent"]["actions"], ["ResetFixture","SaveFixture"])
                    if KEEP:
                        shutil.copytree(evidence,ROOT.parent/"artifacts/aws-recorder"/str(attempt))
                    print(variant,attempt,len(data["frameMs"]),data["progressUpdates"],data["endMs"],flush=True)


if __name__=="__main__":
    AGENT = "--agent" in sys.argv
    if AGENT:
        sys.argv.remove("--agent")
    KEEP = "--keep" in sys.argv
    if KEEP:
        sys.argv.remove("--keep")
    for action,project in [("publish","replay-poc/Fixture"),("build","aws-agent" if AGENT else "aws-recorder")]:
        subprocess.run(["dotnet",action,ROOT/project,"-c","Release","-p:NuGetAudit=false","-v:q"],check=True)
    unittest.main()
