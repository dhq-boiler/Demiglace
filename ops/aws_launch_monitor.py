"""Single-trial AWS reservation receiver. The sender cannot provision or reset its own slot."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from time import monotonic
from uuid import UUID

from aws_inventory import require, run_inventory, writer
from aws_launch_recovery import UnresolvedLaunch, bind_launch, decode_intent, publish_bytes_once, read_intent
from aws_reclaim import DLL
from dispatch_witness import ZERO, initialize, lookup
from handoff_transport import MAX, contents, identity, read_exact, unique

HEADER = b"DG-AWS-reserve-v1\0"
ACK = b"reserved:"


def scope(approved):
    require(set(approved) == {"plan", "account", "securityGroup", "subnet", "clientToken"})
    raw = json.dumps(approved, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return sha256(HEADER + raw).hexdigest().upper().encode("ascii")


def provision(history, approved):
    """Once per trial on the control side, using independently approved conditions."""
    initial = scope(approved)
    initialize(history)
    require(lookup(history, ZERO.encode() + initial) == initial)


def fresh(record):
    now = datetime.now(timezone.utc)
    submitted = datetime.fromisoformat(record["submitted"])
    plan = record["plan"]
    require(timedelta(0) <= now-submitted < timedelta(seconds=30) and
            now < datetime.fromisoformat(plan["quoteExpires"]) and
            now+timedelta(minutes=5) < datetime.fromisoformat(plan["deadline"]))


def fixed(record):
    return scope({k: v for k, v in record.items() if k != "submitted"})


def reserve(inbox, history, approved, packet):
    attempt = UUID(approved["clientToken"])
    require(0 < len(packet) <= MAX)
    record = decode_intent(packet, attempt)
    initial = scope(approved)
    require(fixed(record) == initial == lookup(history))
    fresh(record)
    path = inbox / (attempt.hex + ".monitor")
    # A repeated packet must not authorize a second send, even if the first reply was lost.
    publish_bytes_once(path, packet)
    digest = sha256(packet).hexdigest().upper().encode("ascii")
    require(contents(path, MAX) == packet and lookup(history, initial + digest) == digest)
    fresh(record)
    return digest


def confirmed(inbox, history, approved):
    attempt = UUID(approved["clientToken"])
    digest = lookup(history).decode("ascii")
    record = read_intent(inbox / (attempt.hex + ".monitor"), attempt, digest)
    require(fixed(record) == scope(approved))
    return attempt, digest, record["submitted"]


def restore(inbox, history, approved, folder, refresh):
    """A lookup remains necessary after launch expiry. No sender or transport key is needed."""
    attempt, digest, _ = confirmed(inbox, history, approved)
    return bind_launch(inbox, folder, attempt, digest, refresh)


def notify_unresolved(folder, gap):
    """Only the watcher's preconfigured routes receive the minimal incident record."""
    result = subprocess.run(["dotnet", DLL, "notify-creation", folder], text=True, timeout=15,
                            input=json.dumps(gap), capture_output=True)
    return result.returncode == 0


def reconcile(inbox, history, approved, folder, refresh, stop, notify):
    """After an uncertain send, retry lookups only. The supervisor supplies both credentials and delivery."""
    key = approved["plan"]["key"]
    attempt = UUID(approved["clientToken"])
    require(attempt == UUID(key["id"]) and attempt.int and UUID(key["run"]).int)
    while not stop.is_set():
        started = monotonic()
        submitted = None
        try:
            _, digest, submitted = confirmed(inbox, history, approved)
            return bind_launch(inbox, folder, attempt, digest, refresh)
        except (UnresolvedLaunch, OSError, ValueError, TypeError, KeyError, OverflowError, sqlite3.Error):
            # A failed or missing receipt cannot be trusted for the destination or incident identity.
            try:
                warning = dict(attempt=str(attempt), run=key["run"], region=key["scope"]["region"],
                               submitted=submitted)
                if not notify(folder, warning):
                    print("launch warning pending", flush=True)
            except (OSError, subprocess.SubprocessError):
                print("launch warning unavailable", flush=True)
        stop.wait(max(1, 15-(monotonic()-started)))
    return None


def run_monitor(inbox, history, approved, folder, refresh, stop, notify):
    """Start before the sender, or restart using only control-side storage and authority."""
    initial = scope(approved)
    plan = approved["plan"]
    receipt = inbox / (UUID(approved["clientToken"]).hex + ".monitor")
    cutoff = min(datetime.fromisoformat(plan["quoteExpires"]),
                 datetime.fromisoformat(plan["deadline"])-timedelta(minutes=5))
    with writer(folder, "launch-monitor.lock"):
        publishing = False
        while not stop.is_set():
            try:
                if lookup(history) != initial or datetime.now(timezone.utc) >= cutoff:
                    break
                # Publication precedes the history commit. Recheck once before flagging a torn handoff.
                if publishing:
                    break
                publishing = receipt.exists()
            except (OSError, sqlite3.Error, ValueError, TypeError):
                break
            stop.wait(1)
        lease = reconcile(inbox, history, approved, folder, refresh, stop, notify)
        if lease is not None:
            run_inventory(folder, lease, refresh, stop, creation_settled=True)


def receive(stream, inbox, history, approved):
    require(read_exact(stream, len(HEADER)) == HEADER)
    size = int.from_bytes(read_exact(stream, 4), "big")
    require(0 < size <= MAX)
    digest = reserve(inbox, history, approved, read_exact(stream, size))
    stream.sendall(ACK + bytes.fromhex(digest.decode("ascii")))


def serve(keys, inbox, history, approved, address="127.0.0.1", port=0):
    context, peer = identity(keys, True)
    require(lookup(history) == scope(approved))
    with socket.create_server((address, port)) as listener:
        print(listener.getsockname()[1], flush=True)
        while True:
            sock, _ = listener.accept()
            with sock:
                sock.settimeout(4)
                try:
                    with context.wrap_socket(sock, server_side=True) as stream:
                        require(stream.getpeercert(binary_form=True) == peer)
                        receive(stream, inbox, history, approved)
                except (EOFError, OSError, ValueError, TypeError, KeyError, OverflowError,
                        RecursionError, sqlite3.Error):
                    continue


if __name__ == "__main__":
    keys, inbox, history, config = map(Path, sys.argv[1:])
    serve(keys, inbox, history, json.loads(contents(config, MAX), object_pairs_hook=unique))
