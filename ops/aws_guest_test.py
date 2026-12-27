"""Ephemeral controller, client certificates and guest on Windows loopback."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from uuid import uuid4
import hashlib
import json
import sys
import shutil
import subprocess
import unittest

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
import requests

from aws_guest import Binding, GUEST, relay


def issue(root, name, issuer=None):
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,name)])
    cert = (x509.CertificateBuilder().subject_name(subject)
            .issuer_name(issuer[0].subject if issuer else subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(hours=1))
            .add_extension(x509.BasicConstraints(ca=issuer is None,path_length=None),True)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]),False)
            .sign(issuer[1] if issuer else key,hashes.SHA256()))
    (root/name).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (root/(name+".key")).write_bytes(key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    return cert,key


@contextmanager
def serve(binding, recorder=None, *, inspect_tls=False):
    root = binding.root
    with relay(binding,root/"guest",root/"guest.key",root/"ca", recorder=recorder) as server:
        thread = Thread(target=server.serve_forever, args=(.05,),daemon=True)
        thread.start()
        try:
            url = f"https://127.0.0.1:{server.server_port}/attempts/{binding.attempt}/replay"
            yield (url,server) if inspect_tls else url
        finally:
            server.shutdown()
            thread.join()


KEEP = "--keep" in sys.argv


class GuestTest(unittest.TestCase):
    def test_synthetic_trial(self):
        with TemporaryDirectory() as tmp, requests.Session() as client:
            root = Path(tmp)
            ca = issue(root,"ca")
            issue(root,"guest",ca)
            issue(root,"other",ca)
            cert,_ = issue(root,"controller",ca)
            binding = Binding(uuid4(),datetime.now(timezone.utc)+timedelta(minutes=2),
                              cert.fingerprint(hashes.SHA256()).hex(),root)
            client.trust_env = False
            client.verify = str(root/"ca")
            def post(url, name="controller", data=None):
                keys=(str(root/name),str(root/(name+".key"))) if name else None
                return client.post(url,cert=keys,data=data,timeout=20,allow_redirects=False).status_code
            path = root/str(binding.attempt)
            with serve(replace(binding,cutoff=datetime.now(timezone.utc))) as url:
                self.assertEqual(post(url),410)
            with serve(binding,inspect_tls=True) as (url,server):
                # TLS 1.3 can surface the rejected handshake as a transport close.
                with self.assertRaises(requests.exceptions.ConnectionError):
                    post(url,None)
                self.assertEqual(post(url,"other"),403)
                self.assertEqual(server.missing_certificates,1)
                self.assertEqual(post(url+"?path=other"),404)
                self.assertEqual(post(url.replace(str(binding.attempt),str(uuid4()))),404)
                self.assertEqual(post(url,data=b"unexpected"),400)
                self.assertFalse(path.exists())
                self.assertEqual(post(url),204)
                self.assertEqual(post(url),409)
            with serve(binding) as url:
                self.assertEqual(post(url),409)
            evidence = path/"evidence"
            self.assertEqual({p.name for p in evidence.iterdir()},{"steps.json","capture.mp4"})
            print("PASS mTLS, binding, fixed request, duplicate after restart")
            print("PASS WPF, overlay, target loss, exception, H.264", (evidence/"capture.mp4").stat().st_size,
                  json.loads((evidence/"steps.json").read_text()))
            failed = replace(binding,attempt=uuid4())
            with patch("aws_guest.record",side_effect=ValueError("capture")),serve(failed) as url:
                self.assertEqual(post(url),500)
                self.assertEqual(post(url),409)
                self.assertFalse((root/str(failed.attempt)/"evidence").exists())
            if KEEP:
                output = GUEST.parents[5]/"artifacts"/"aws-guest"/str(binding.attempt)
                shutil.copytree(evidence, output)
                print("Evidence", output)


if __name__=="__main__":
    source = GUEST.parents[4]/"agent-poc/Fixture/Program.cs"
    if hashlib.sha256(source.read_bytes()).hexdigest()!="cf0db4ff4db9d9c057f35d92754c98f4594c0ece91bad1f6f9b1a402a85b8296":
        raise RuntimeError("Fixture changed")
    subprocess.run(["dotnet","build",GUEST.parents[3]/"Guest.csproj","-c","Release","-p:NuGetAudit=false"],check=True)
    if KEEP:
        sys.argv.remove("--keep")
    unittest.main()
