"""Two local, isolated Docker peers for the C06 synthetic transfer."""
import base64
import ipaddress
from contextlib import contextmanager
import json
from pathlib import Path
from datetime import datetime, timedelta, timezone
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
import subprocess
import tempfile
import time
from uuid import uuid4

IMAGE = "python:3.12-slim-bookworm"
SCRIPT = Path(__file__).with_name("handoff_transport.py")


def docker(*args, data=None, refuse=False):
    result = subprocess.run(["docker", *args], input=data, capture_output=True, timeout=25)
    if refuse:
        if result.returncode != 1 or result.stderr.strip() != b"handoff unavailable":
            raise RuntimeError("Expected transfer refusal")
    elif result.returncode:
        raise RuntimeError("Docker " + args[0] + " failed: " + result.stderr.decode(errors="replace")[:200])
    return result.stdout


def certificate(folder, name):
    folder.mkdir(mode=0o700)
    key = ec.generate_private_key(ec.SECP256R1())
    san = x509.IPAddress(ipaddress.ip_address(name)) if name == "127.0.0.1" else x509.DNSName(name)
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().issuer_name(subject).subject_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(minutes=15))
            .add_extension(x509.SubjectAlternativeName([san]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    public = cert.public_bytes(serialization.Encoding.PEM)
    (folder/"identity.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + public)
    return public


@contextmanager
def peers():
    network = "dgwire"+uuid4().hex
    containers = []
    docker("network", "create", "--internal", network)
    try:
        for name in ("sender", "receiver"):
            cid = docker("run", "--pull=never", "--network", network, "--network-alias", name,
                         "--cap-drop=ALL", "--security-opt=no-new-privileges", "-d", IMAGE,
                         "sleep", "300").decode().strip()
            containers.append(cid)
            docker("cp", str(SCRIPT), cid+":/transfer.py")
            docker("exec", cid, "mkdir", "-m", "700", "/inbox")
        yield containers
    finally:
        try:
            if containers:
                docker("rm", "-f", *containers)
        finally:
            docker("network", "rm", network)


def expected_receipt(binding, handoff):
    expected = {k:binding[k] for k in ("project","attempt","run","provider","region","until")}
    expected.update(lookupOnly=binding.get("lookupOnly",False),
                    quote=binding["rehearsalQuote"], digest=handoff["Digest"],
                    refresh=handoff["Refresh"], issuedAt=handoff["IssuedAt"])
    return expected


def transfer(binding, handoff):
    expected = expected_receipt(binding, handoff)
    packet = base64.b64decode(handoff["Packet"], validate=True)
    with tempfile.TemporaryDirectory() as tmp, peers() as (sender, receiver):
        root = Path(tmp)
        certs = {name:certificate(root/name, name) for name in ("sender","receiver","stranger")}
        for name, peer, container in (("sender","receiver",sender), ("receiver","sender",receiver),
                                      ("stranger","receiver",sender)):
            folder = root/name
            (folder/"peer.pem").write_bytes(certs[peer])
            (folder/"expected.json").write_text(json.dumps(expected))
            docker("cp", str(folder), container+":/"+name)
        invalid = root/"invalid"
        invalid.mkdir()
        (invalid/"identity.pem").write_bytes((root/"sender"/"identity.pem").read_bytes())
        (invalid/"peer.pem").write_bytes(certs["stranger"])
        (invalid/"expected.json").write_text(json.dumps(expected))
        docker("cp", str(invalid), sender+":/invalid")
        command = ["python", "/transfer.py"]
        serve = [*command, "serve", "--config", "/receiver", "--address", "0.0.0.0", "--inbox", "/inbox"]
        read = ["exec", receiver, *command, "read", "--config", "/receiver", "--inbox", "/inbox"]
        def send(config="sender", refuse=False):
            docker("exec", "-i", sender, *command, "send", "--config", "/"+config,
                   "--address", "receiver", data=packet, refuse=refuse)
        def listen():
            docker("exec", "-d", receiver, *serve)
            for _ in range(30):
                if b":24E3 " in docker("exec", receiver, "cat", "/proc/net/tcp"):
                    return
                time.sleep(.1)
            raise RuntimeError("Listener unavailable")

        listen()
        send("stranger", True)
        send("invalid", True)
        for change in (dict(run=str(uuid4())), dict(until="2000-01-01T00:00:00+00:00")):
            (invalid/"expected.json").write_text(json.dumps(dict(expected, **change)))
            docker("cp", str(invalid/"expected.json"), receiver+":/receiver/expected.json")
            docker("restart", "-t", "0", receiver)
            listen()
            send(refuse=True)
            assert not docker("exec", receiver, "ls", "-A", "/inbox")
        docker("cp", str(root/"receiver"/"expected.json"), receiver+":/receiver/expected.json")
        docker("restart", "-t", "0", receiver)
        listen()
        docker(*read, refuse=True)
        send()
        docker("restart", "-t", "0", receiver)
        recovered = json.loads(docker(*read))
        assert recovered == handoff
        listen()
        send()
        filename = "/inbox/"+expected["digest"]+".packet"
        assert docker("exec", receiver, "ls", "/inbox").decode().splitlines()==[Path(filename).name]
        docker("exec", receiver, "truncate", "-s", "1", filename)
        docker(*read, refuse=True)
        send(refuse=True)
        assert docker("exec", receiver, "cat", filename)==packet[:1]
        print("PASS",expected["provider"],"mTLS both peers, scope, expiry, durable receipt, restart, duplicate and conflict",flush=True)
        return recovered

