"""Pre-armed observers for the local Azure crash fixture. No Azure SDK or VM creation."""
from base64 import b64decode
from contextlib import ExitStack, nullcontext
from datetime import datetime, timezone
from hashlib import sha256
import json
import multiprocessing as mp
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

import azure_wpf as wpf
import azure_windows as windows_fixture
from azure_wpf import encode, require
from handoff_supervisor import CLIENT, recover


def now():
    return datetime.now(timezone.utc).isoformat()


def restore_monitor(store, monitor, binding, token, port, pin, held, abort):
    expected = dict(monitor, lookupOnly=True, kit=binding["kit"])
    # The controller can die after committing the journal but before signalling the crash fixture.
    deadline = monotonic() + 60
    while (handoff := recover(store, expected)) is None:
        if abort.wait(.15) or monotonic() >= deadline:
            return None
    for changed in (dict(expected, run=str(uuid4())), dict(expected, lookupOnly=False),
                    dict(expected, kit=dict(binding["kit"], Symbols="0"*64))):
        require(recover(store, changed) is None, "Wrong recovery context")
    require(handoff["Refresh"] == binding["refresh"] and recover(store, expected) == handoff,
            "No stable lookup-only receipt")
    raw = b64decode(handoff["Packet"], validate=True)
    entry = json.loads(raw)
    plan = entry["request"]["plan"]
    require(entry["lookupOnly"] is True and entry["operation"] is None and entry["monitorRun"] == binding["run"]
            and token.encode() not in raw and b"Bearer " not in raw
            and plan["artifactDigest"] == binding["kit"]["Artifact"] and plan["symbolDigest"] == binding["kit"]["Symbols"]
            and plan["recipeDigest"] == binding["kit"]["Recipe"], "Wrong kit or operation in handoff")
    return dict(Port=port, Pin=pin, Token=token, Project=binding["project"], Attempt=binding["attempt"],
                Quote=binding["quote"], Provider="azure", Held=held, Run=binding["run"], Kit=binding["kit"],
                Monitor=True, WatchSilence=True, **handoff)


def loopback(data, timeout=65):
    result = subprocess.run(CLIENT + ["--dispatch-loopback"], input=encode(data) + b"\n",
                            capture_output=True, timeout=timeout)
    if result.returncode:
        # Raw exception messages can contain identifiers, headers or machine-specific paths.
        message = result.stderr.decode(errors="replace")
        status = re.search(r"^LOOPBACK (?:progress|alerts) HTTP [1-5][0-9]{2}(?=\r?$)", message, re.M)
        detail = status[0] if status else f"exit {result.returncode:08X}"
        raise RuntimeError("Local recovery failed: " + detail)
    return result.stdout.decode().splitlines()


def read_window(fixture):
    receipt, status = loopback(dict(fixture, WindowOnly=True), timeout=20)
    timing = json.loads(receipt, object_pairs_hook=wpf.unique)
    require(status == "confirmed" and isinstance(timing, dict) and set(timing) == {"submittedAt", "deadline"},
            "Unverified recovery window")
    return timing


def reclaim(fixture):
    for wrong in (dict(fixture, Attempt=str(uuid4())), dict(fixture, Digest="0"*64),
                  dict(fixture, Kit=dict(fixture["Kit"], Artifact="0"*64))):
        require(loopback(wrong) == ["rejected"], "Foreign handoff accepted")
    receipt, status = loopback(fixture)
    require(status == "confirmed", "Recovery unconfirmed")
    return json.loads(receipt)


def guest(committed, vm, archive, binding, withhold, abort, delivery):
    with delivery:
        deadline = monotonic() + 75
        while not committed.wait(.1):
            if abort.is_set() or monotonic() >= deadline:
                return
        pin = wpf.protect(vm/"out", vm/"work", archive, binding, withhold=withhold)
        delivery.send_bytes(encode(pin))


def receive_recording(delivery, archive, binding):
    try:
        if not delivery.poll(55):
            return None, None, "timeout"
        pin = json.loads(delivery.recv_bytes(128), object_pairs_hook=wpf.unique)
        if pin is None and not archive.exists():
            return None, None, "withheld"
        require(isinstance(pin, str) and re.fullmatch("[0-9a-f]{64}", pin), "Invalid delivery")
        wpf.read_archive(archive, binding, pin, decode=False)
        return pin, now(), "stored"
    except (EOFError, KeyError, OSError, RecursionError, TypeError, ValueError):
        # Bad, partial or missing evidence must never keep the disposable guest alive.
        return None, None, "failed"


def validate_monitor(monitor, binding, token):
    require(sha256(token.encode()).hexdigest() == monitor["tokenHash"] and
            monitor["provider"] == binding["provider"] == "azure" and monitor["region"] == "test" and
            all(monitor[k] == binding[k] for k in ("attempt", "run", "project")) and
            monitor["rehearsalQuote"] == binding["quote"], "Unbound observer")


def staging_id(vm):
    info = vm.lstat()
    require(stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) &
            stat.FILE_ATTRIBUTE_REPARSE_POINT and info.st_ino, "Invalid guest staging")
    return info.st_dev, info.st_ino


def finish_guest(fixture, binding, delivery, vm, archive, *, windows, defer_recovery=False, staging=None):
    digest = removed = observation = None
    try:
        if windows:
            digest, protected, state, proof = windows_fixture.notice(delivery, binding)
        else:
            digest, protected, state = receive_recording(delivery, archive, binding)
        try:
            require(staging is None or staging_id(vm) == staging, "Guest staging changed")
            shutil.rmtree(vm)
        except OSError:
            raise RuntimeError("Guest staging removal failed") from None
        require(not vm.exists(), "Guest staging survived removal")
        removed = now()
    finally:
        # Only a verified lookup grants recovery. Local I/O errors must not skip it or produce a pass.
        if not defer_recovery or removed is None:
            observation = reclaim(dict(fixture, RecordingSha256=digest))
    record = dict(removed=removed, protected=protected, recording=digest, delivery=state,
                  observation=observation, packet=fixture["Packet"])
    if windows:
        record["windowsSha256"] = proof
    return record


def observe(store, monitor, binding, token, port, pin, held, out, archive, abort, committed, delivery, report,
            *, failover=False, windows=False, shared_root=None):
    validate_monitor(monitor, binding, token)
    with report, delivery:
        # The primary may die with a recording still staged. The harness owns that directory's lifetime.
        with (nullcontext(shared_root) if shared_root else TemporaryDirectory(prefix="dg52-observer-")) as root:
            vm = Path(root)/"guest"
            shutil.copytree(out, vm/"out", symlinks=True)
            require((vm/"out/Guest.exe").is_file() and wpf.identify(vm/"out") == binding["kit"],
                    "Staged guest changed")
            armed = now()
            report.send((os.getpid(), vm))
            fixture = restore_monitor(store, monitor, binding, token, port, pin, held, abort)
            if fixture is None:
                return
            looked_up = now()
            committed.set()
            if shared_root:
                import azure_standby
                report.send(dict(armed=armed, lookup=looked_up, requestHash=azure_standby.request_hash(fixture)))
                # If the guest never reaches the handoff, the live primary still owns cleanup.
                report.poll(120)
                finish_guest(fixture, binding, delivery, vm, archive, windows=True)
                raise RuntimeError("Primary was not interrupted before delivery")
            record = finish_guest(fixture, binding, delivery, vm, archive, windows=windows, defer_recovery=failover)
        record.update(armed=armed, lookup=looked_up)
        if failover:
            record["request"] = {k: v for k, v in fixture.items() if k not in ("Token", "Pin")}
        report.send(record)
        if failover:
            report.poll(120)
            raise RuntimeError("Primary was not interrupted after VM release")


def exercise(store, monitor, binding, token, port, pin, held, out, archive, withhold, send, *,
             failover=False, windows=False, lose_ack=None, before_delivery=False):
    require(not before_delivery or (failover and windows), "Early failover requires a Windows transfer")
    # Always spawn: an inherited copy of the test Web owner's session would defeat the separation.
    ctx = mp.get_context("spawn")
    abort, committed = ctx.Event(), ctx.Event()
    receiver, delivery = ctx.Pipe(duplex=False)
    result, report = ctx.Pipe(duplex=failover)
    gate = (ctx.Event(), ctx.Event()) if before_delivery else None
    preparer = worker = collector = None
    with result, report, receiver, delivery, ExitStack() as guards:
        shared = guards.enter_context(TemporaryDirectory(prefix="dg52-staged-")) if before_delivery else None
        observer = ctx.Process(target=observe, args=(store, monitor, binding, token, port, pin, held,
                                                    out, None if windows else archive, abort, committed, receiver, report),
                               kwargs={"failover": failover, "windows": windows, "shared_root": shared})
        observer.start()
        report.close()
        try:
            require(result.poll(60), "Observer failed to arm")
            pid, vm = result.recv()
            require(pid == observer.pid and pid != os.getpid() and observer.is_alive(), "Observer unavailable")
            if before_delivery:
                require(vm == Path(shared)/"guest", "Different staging directory")
            if failover:
                import azure_standby
                stage = (vm, receiver, gate, staging_id(vm)) if before_delivery else None
                standby = guards.enter_context(azure_standby.arm(ctx, observer, store, monitor, binding,
                                                                  token, port, pin, held, abort, stage=stage))
            receiver.close()
            if windows:
                writer, reader = ctx.Pipe()
                released, signal = ctx.Pipe(duplex=False)
                with writer, reader, released, signal:
                    collector = ctx.Process(target=windows_fixture.collector,
                                            args=(reader, archive, binding, withhold, lose_ack, delivery),
                                            kwargs={"before_delivery": before_delivery})
                    collector.start()
                    reader.close()
                    preparer = ctx.Process(target=windows_fixture.preparer,
                                           args=(committed, vm, binding, abort, signal))
                    preparer.start()
                    signal.close()
                    worker = ctx.Process(target=windows_fixture.guest,
                                         args=(released, vm, binding, withhold, abort, writer), kwargs={"gate": gate})
                    worker.start()
            else:
                worker = ctx.Process(target=guest, args=(committed, vm, archive, binding, withhold, abort, delivery))
                worker.start()
            delivery.close()
            submitted, stopped = send()
            require(result.poll(230), "Recovery timed out")
            try:
                record = result.recv()
            except EOFError:
                raise RuntimeError("Independent observer exited without a closure report") from None
            if before_delivery:
                azure_standby.transfer_staged(observer, standby, record, submitted)
            elif failover:
                azure_standby.transfer(observer, standby, record, submitted, binding, token, port, pin)
        finally:
            abort.set()
            result.close()
            for child in (preparer, worker, collector):
                if child is not None and child.pid is not None:
                    child.join(100)
                    if child.is_alive():
                        child.kill()
                        child.join(10)
            observer.join(230)
        require(observer.exitcode is not None and (observer.exitcode != 0) == failover and
                not vm.exists(), "Independent recovery failed")
        require(all(child is None or child.exitcode == 0 for child in (preparer, worker, collector)) and
                record["delivery"] == ("withheld" if withhold else "stored"),
                "Guest failed, independent cleanup reported")
        return submitted, stopped, record
