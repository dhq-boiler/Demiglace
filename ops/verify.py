"""Run from the repository root. Only the random test project is removed."""
import json
from access_test import exercise
import os
import socket
import ssl
import subprocess
import urllib.request
import uuid

with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
project = "dgtest" + (uuid.UUID(os.environ["DG_TEST_UUID"]).hex if "DG_TEST_UUID" in os.environ else uuid.uuid4().hex)
env = dict(os.environ, DEMIGLACE_PORT=str(port), RETAINED_BYTES="67108864")

def compose(*args, failure=False, stdin=None):
    result = subprocess.run(["docker", "compose", "-p", project, *args],
                            env=env, stdout=subprocess.PIPE, text=True, input=stdin)
    if (result.returncode != 0) != failure:
        raise RuntimeError((args, result.stdout))
    return result.stdout.strip()

def fingerprint():
    return compose("exec", "-T", "worker", "sha256sum", "/evidence/check.bin", "/keys/token")

def verify():
    with urllib.request.urlopen(f"https://127.0.0.1:{port}/api/status", timeout=10, context=tls) as response:
        status = json.load(response)
    assert status["worker"] and not status["warning"] and status["limitBytes"] == 67108864, status
    assert fingerprint() == original

try:
    compose("build")
    compose("up", "--wait", "silverhamu")
    compose("exec", "-T", "silverhamu", "sh", "-ec",
            "echo 012345678901234567890123456789012345 >/tmp/bad; silverhamu-server --healthcheck --token-file /tmp/bad", failure=True)
    compose("run", "--rm", "--no-deps", "worker", "bootstrap-v1")
    original = compose("run", "--rm", "--no-deps", "--entrypoint", "sha256sum",
                       "worker", "/evidence/check.bin", "/keys/token")
    compose("up", "--wait", "--wait-timeout", "60")
    tls = ssl.create_default_context(cadata=compose("exec","-T","web","cat","/vault/server.pem"))
    verify()
    print("PASS authentication, v1 to v2, retention and worker", flush=True)
    persisted = exercise(compose, port, tls)
    compose("kill", "-s", "SIGKILL", "silverhamu")
    compose("down")
    compose("up", "--wait", "--wait-timeout", "60")
    verify()
    persisted()
    assert "Applied migration" not in compose("logs", "web")
    print("PASS crash recovery, credentials and evidence", flush=True)
    compose("exec", "-T", "worker", "sh", "-ec", "echo corrupt >/evidence/check.bin")
    compose("restart", "worker")
    import time
    for _ in range(15):
        if "Evidence checksum mismatch" in compose("logs", "worker"):
            break
        time.sleep(1)
    else:
        raise RuntimeError("Corruption undetected")
    print("PASS corruption detection")
finally:
    compose("down", "-v", "--rmi", "local")
