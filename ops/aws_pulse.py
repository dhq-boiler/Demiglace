"""Pull synthetic monitor reports into the independent observer's local directory."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import subprocess as sp
import tempfile
import time

SSH = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
       "-o", "ConnectTimeout=5", "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes",
       "-p", "2222", "boiler@192.168.3.17"]
control = os.environ.get("DG_OBSERVER_SOCKET")
if control:
    if not re.fullmatch(r"/tmp/dgobserver\.[a-zA-Z0-9]{8}/socket", control):
        raise ValueError("Invalid observer socket")
    SSH = ["wsl", "-d", "Ubuntu", "--exec", "ssh", "-S", control,
           "-o", "ProxyCommand=false", *SSH[1:]]
ENGINES = {"local": ["docker"], "wsl": ["wsl", "-d", "Ubuntu", "--", "podman"],
           "ssh": [*SSH, "docker"]}
MAX_AGE = 60
MAX_SKEW = 5


def engine_command(target, container, script, writable=False):
    if not re.fullmatch(r"[0-9a-f]{64}", container):
        raise ValueError("Expected the full container ID")
    args = ["exec", *(["-i"] if writable else []), container, "sh", "-ec", script]
    if target == "ssh":
        return [*SSH, shlex.join(["docker", *args])]
    return [*ENGINES[target], *args]


def command(target, container):
    return engine_command(target, container, "date +%s; head -c 1025 /tmp/pulse.json")


def acknowledge(directory, target, container):
    app = Path(__file__).resolve().parents[1]/"experiments/aws-poc/bin/Release/net10.0/AwsPoc.dll"
    try:
        payload = (directory/"pulse.json").read_bytes()
        attempt = json.loads(payload, object_pairs_hook=unique)["attempt"]
        check = sp.run(["dotnet", app, "cleanup-check", directory, attempt],
                       stdin=sp.DEVNULL, capture_output=True, timeout=5)
        if check.returncode or (directory/"pulse.json").read_bytes() != payload:
            return False
        cmd = engine_command(target, container,
            "cat > /tmp/pulse.ack.tmp && mv /tmp/pulse.ack.tmp /tmp/pulse.ack", True)
        sp.run(cmd, input=payload, check=True, capture_output=True, timeout=5)
        return True
    except (sp.SubprocessError, OSError, ValueError, KeyError, TypeError):
        return False


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate fields")
    return obj


def timestamp(value):
    if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,7})?(?:Z|\+00:00)", value):
        raise ValueError("Expected UTC")
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def accept(directory, wire, started, received):
    clock, _, payload = wire.partition(b"\n")
    if (not clock.isdigit() or len(clock) > 12 or len(payload) > 1024 or
            not 0 <= received-started <= MAX_SKEW or
            not started-MAX_SKEW <= int(clock) <= received+MAX_SKEW):
        return "clock-or-size"
    pulse = json.loads(payload.decode("utf8"), object_pairs_hook=unique)
    if (type(pulse) is not dict or set(pulse) != {"attempt", "run", "at", "closed"}
            or type(pulse["closed"]) is not bool):
        return "schema"
    lease = json.loads((directory/"lease.json").read_bytes())
    key = lease["plan"]["key"]
    if pulse["attempt"] != key["id"] or pulse["run"] != key["run"]:
        return "wrong-run"
    at = timestamp(pulse["at"])
    if not (timestamp(lease["submitted"]) < at <= min(received, int(clock)+1)
            and received-at < MAX_AGE):
        return "stale"
    path = directory/"pulse.json"
    if path.exists():
        saved = path.read_bytes()
        # After a relay restart the same final report may still need a receipt.
        if pulse["closed"] and saved == payload:
            return "closed"
        previous = json.loads(saved, object_pairs_hook=unique)
        last = timestamp(previous["at"])
        if (previous["attempt"] != key["id"] or previous["run"] != key["run"]
                or previous["closed"] is not False or at <= last):
            return "unchanged"
        # A late recovery must not erase an outage between two observer ticks.
        if received-last >= MAX_AGE:
            return "gap"
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
        tmp = Path(f.name)
        f.write(payload)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return "closed" if pulse["closed"] else "updated"


def pull(directory, cmd):
    start = time.time()
    try:
        data = sp.check_output(cmd, timeout=5, stdin=sp.DEVNULL, stderr=sp.DEVNULL)
        return accept(directory, data, start, time.time())
    except (sp.SubprocessError, OSError):
        return "unreachable"
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return "invalid"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("target", choices=ENGINES)
    parser.add_argument("container")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    cmd = command(args.target, args.container)
    previous = None
    while True:
        status = pull(args.directory, cmd)
        if status != previous:
            print(datetime.now(timezone.utc).isoformat(), status, flush=True)
            previous = status
        if status == "closed" and acknowledge(args.directory, args.target, args.container):
            print("receipt delivered", flush=True)
            return
        time.sleep(5)


if __name__ == "__main__":
    main()
