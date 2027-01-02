"""One interrupted VM release and one takeover, using the same disposable local provider."""
from base64 import b64decode
from contextlib import contextmanager, ExitStack, nullcontext
from datetime import datetime
from hashlib import sha256
import json
import os
import re
import subprocess

import azure_observer as primary
from azure_wpf import encode, require, unique
from handoff_supervisor import CLIENT


PENDING = ["Address", "Disk", "NetworkInterface", "Snapshot"]
TICKS = 10_000_000
WINDOW = 1800
METHOD = "process-handle-direct"
BEFORE_DELIVERY = "before-delivery"


def ticks(value):
    require(isinstance(value, str), "Expected UTC timestamp")
    # datetime alone truncates the last .NET tick at the 30-second boundary.
    match = re.fullmatch(r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.([0-9]{1,7}))?(?:Z|\+00:00)", value)
    require(match, "Expected UTC timestamp")
    whole = datetime.fromisoformat(match[1]) - datetime(1970, 1, 1)
    return (whole.days * 86400 + whole.seconds) * TICKS + int((match[2] or "").ljust(7, "0"))


def receive(channel, timeout, limit=4096):
    require(channel.poll(timeout), "Standby response missing")
    return json.loads(channel.recv_bytes(limit), object_pairs_hook=unique)


def checkpoint(ticket, binding, pin, submitted):
    require(isinstance(ticket, dict) and set(ticket) == {
        "nonce", "attempt", "run", "refresh", "submittedAt", "deadline", "vmReleasedAt",
        "recordingSha256", "pending"} and isinstance(ticket["nonce"], str) and
        re.fullmatch("[0-9a-f]{32}", ticket["nonce"]) and
        all(ticket[k] == binding[k] for k in ("attempt", "run", "refresh")) and
        ticket["recordingSha256"] == pin and ticket["pending"] == PENDING, "Wrong VM checkpoint")
    start, end = ticks(submitted["submittedAt"]), ticks(submitted["deadline"])
    require(start == ticks(ticket["submittedAt"]) and end == ticks(ticket["deadline"]) == start + WINDOW*TICKS
            and start <= ticks(ticket["vmReleasedAt"]) < end, "Changed recovery deadline")


def request_hash(fixture):
    return sha256(encode({k: v for k, v in fixture.items() if k not in ("Token", "Pin")})).hexdigest()


def verify_request(request, packet, binding, submitted, port):
    raw = b64decode(packet, validate=True)
    expected = dict(Port=port, Project=binding["project"], Attempt=binding["attempt"], Quote=binding["quote"],
                    Provider="azure", Held=submitted["heldYen"], Run=binding["run"], Kit=binding["kit"],
                    Monitor=True, WatchSilence=True, Packet=packet, Digest=sha256(raw).hexdigest().upper(),
                    LookupOnly=True, IssuedAt=submitted["heldAt"], Refresh=binding["refresh"])
    require(encode(request) == encode(expected), "Invalid primary request")


def check_release(observation, binding, ticket, claimed):
    require(all(observation[k] == binding[k] for k in ("project", "attempt", "quote", "refresh", "run")) and
            all(observation[k.lower()] == v for k, v in binding["kit"].items()) and
            observation["recordingSha256"] == ticket["recordingSha256"] and
            observation["reclaimed"] == ticket["pending"] + ["Vm"] and
            observation["foreignPreserved"] is True and observation["simulationOnly"] is True and
            ticks(claimed) <= ticks(observation["infrastructure"]["releasedAt"]) <=
            ticks(observation["firstEmpty"]) < ticks(ticket["deadline"]), "Unbound standby result")


def authorize(reply, ticket, digest, stopped, checked):
    require(isinstance(reply, dict) and set(reply) == {"claimedAt", "nonce", "digest"} and
            isinstance(digest, str) and re.fullmatch("[0-9A-F]{64}", digest) and
            reply["nonce"] == ticket["nonce"] and reply["digest"] == digest and
            ticks(ticket["vmReleasedAt"]) <= ticks(stopped) <= ticks(reply["claimedAt"]) <=
            ticks(checked) < ticks(ticket["deadline"]), "Wrong or expired standby claim")
    return (ticket["nonce"] + "|" + digest + "\n").encode("ascii")


def wait_for_exit(process, earliest, deadline, abort, report):
    import _winapi
    require(_winapi.WaitForSingleObject(process, 0) == _winapi.WAIT_TIMEOUT, "Early primary exit")
    blocked = primary.now()
    require(ticks(earliest) <= ticks(blocked) < ticks(deadline) and
            not abort.is_set(), "Standby checkpoint unavailable")
    report.send_bytes(encode("blocked"))
    require(_winapi.WaitForSingleObject(process, 15000) == _winapi.WAIT_OBJECT_0, "Primary still active")
    stopped = primary.now()
    require(ticks(blocked) <= ticks(stopped) < ticks(deadline) and not abort.is_set(),
            "Standby takeover cancelled")
    return blocked, stopped


def continue_once(process, challenge, binding, abort, restore, incoming, outgoing, report):
    ticket = json.loads(incoming.readline(2048), object_pairs_hook=unique)
    checkpoint(ticket, binding, challenge["recording"], challenge["submitted"])
    blocked, stopped = wait_for_exit(process, ticket["vmReleasedAt"], ticket["deadline"], abort, report)
    fixture = restore()
    require(fixture is not None and request_hash(fixture) == challenge["requestHash"],
            "Standby recovered a different request")
    claim = dict(claimedAt=primary.now(), digest=fixture["Digest"], nonce=ticket["nonce"])
    continuation = authorize(claim, ticket, challenge["digest"], stopped, primary.now())
    require(not abort.is_set(), "Standby takeover cancelled")
    # A lost response must never cause a second write. EOF seals the single request.
    with outgoing:
        require(outgoing.write(continuation) == len(continuation), "Incomplete standby request")
    observation = json.loads(incoming.readline(4096), object_pairs_hook=unique)
    require(incoming.readline(32) in (b"confirmed\n", b"confirmed\r\n") and not incoming.read(1),
            "No unique standby confirmation")
    check_release(observation, binding, ticket, claim["claimedAt"])
    takeover = dict(vmReleasedAt=ticket["vmReleasedAt"], primaryStoppedAt=stopped, claimedAt=claim["claimedAt"],
                    deadline=ticket["deadline"], pending=ticket["pending"], blockedWhileActive=True,
                    method=METHOD, blockedAt=blocked)
    report.send_bytes(encode(dict(observation=observation, takeover=takeover)))


def pipe_end(duplicate, mode):
    import _winapi
    import msvcrt
    handle = duplicate.detach()
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_BINARY | (os.O_RDONLY if mode == "rb" else os.O_WRONLY))
    except BaseException:
        _winapi.CloseHandle(handle)
        raise
    return os.fdopen(fd, mode)


def collect_staged(process, challenge, binding, port, abort, restore, stage, report):
    vm, delivery, (staged, resume), staging = stage
    issued = challenge["submitted"]
    deadline = issued["deadline"]
    require(ticks(deadline) == ticks(issued["submittedAt"]) + WINDOW*TICKS, "Changed recovery deadline")
    require(staged.wait(55) and not resume.is_set() and primary.staging_id(vm) == staging,
            "Guest not awaiting transfer")
    blocked, stopped = wait_for_exit(process, issued["submittedAt"], deadline, abort, report)
    fixture = restore()
    require(fixture is not None and request_hash(fixture) == challenge["requestHash"],
            "Standby recovered a different request")
    request = {k: v for k, v in fixture.items() if k not in ("Token", "Pin")}
    verify_request(request, fixture["Packet"], binding, issued, port)
    # The duration alone would allow both endpoints to be shifted after the controller died.
    window = primary.read_window(fixture)
    require(all(ticks(issued[k]) == ticks(window[k]) for k in ("submittedAt", "deadline")),
            "Changed recovery deadline")
    claimed = primary.now()
    require(ticks(stopped) <= ticks(claimed) < ticks(deadline) and not abort.is_set() and
            primary.staging_id(vm) == staging and not resume.is_set(), "Expired or cancelled transfer")
    resume.set()
    record = primary.finish_guest(fixture, binding, delivery, vm, None, windows=True, staging=staging)
    check_release(record["observation"], binding, dict(deadline=deadline, recordingSha256=record["recording"],
                                                     pending=PENDING), claimed)
    record["takeover"] = dict(method=BEFORE_DELIVERY, blockedAt=blocked, blockedWhileActive=True,
                              primaryStoppedAt=stopped, claimedAt=claimed, deadline=deadline)
    report.send_bytes(encode(record))


def standby(handle, source, sink, command, report, store, monitor, binding, token, port, pin, held, abort, stage):
    import _winapi
    with command, report, ExitStack() as stack:
        process = handle.detach()
        stack.callback(_winapi.CloseHandle, process)
        if stage is None:
            incoming = stack.enter_context(pipe_end(source, "rb"))
            outgoing = stack.enter_context(pipe_end(sink, "wb"))
        else:
            stack.enter_context(stage[1])
        primary.validate_monitor(monitor, binding, token)
        # A PID may be reused. Only the original wait-only handle attests that this primary is gone.
        require(_winapi.WaitForSingleObject(process, 0) == _winapi.WAIT_TIMEOUT, "Missing primary")
        report.send_bytes(encode(primary.now()))
        challenge = receive(command, 230)
        command.close()

        def lookup():
            return primary.restore_monitor(store, monitor, binding, token, port, pin, held, abort)

        if stage is not None:
            collect_staged(process, challenge, binding, port, abort, lookup, stage, report)
        else:
            continue_once(process, challenge, binding, abort, lookup, incoming, outgoing, report)


@contextmanager
def arm(ctx, observer, *args, stage=None):
    import _winapi
    import msvcrt
    from multiprocessing.reduction import DupHandle
    command, sender = ctx.Pipe(duplex=False)
    receiver, report = ctx.Pipe(duplex=False)
    # Before delivery no recovery operation exists yet. Starting a second provider would hide a replay.
    with command, sender, receiver, report, (nullcontext() if stage is not None else subprocess.Popen(
            CLIENT + ["--dispatch-loopback"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL)) as provider:
        backup = None
        try:
            process = DupHandle(observer.sentinel, _winapi.SYNCHRONIZE)
            source = sink = None
            if provider is not None:
                source = DupHandle(msvcrt.get_osfhandle(provider.stdout.fileno()), _winapi.GENERIC_READ)
                sink = DupHandle(msvcrt.get_osfhandle(provider.stdin.fileno()), _winapi.GENERIC_WRITE)
            backup = ctx.Process(target=standby, args=(process, source, sink, command, report, *args, stage))
            backup.start()
            command.close()
            report.close()
            if provider is not None:
                provider.stdout.close()
            armed = receive(receiver, 20)
            require(backup.is_alive() and observer.is_alive(), "Observer pair unavailable")
            yield sender, receiver, armed, provider
        finally:
            sender.close()
            receiver.close()
            if provider is not None and provider.poll() is None:
                provider.kill()
            if backup is not None and backup.pid is not None:
                backup.join(20)
                if backup.is_alive():
                    backup.kill()
                    backup.join(10)
        require(backup.exitcode == 0, "Standby did not finish")


def interrupt_primary(receiver, observer, timeout):
    require(receive(receiver, timeout) == "blocked" and observer.is_alive(), "No live primary exclusion")
    observer.kill()
    observer.join(10)
    require(observer.exitcode not in (None, 0), "Primary stop unconfirmed")


def transfer_staged(observer, backup, record, submitted):
    sender, receiver, armed, provider = backup
    require(provider is None and set(record) == {"armed", "lookup", "requestHash"}, "Unexpected primary result")
    timing = {k: submitted[k] for k in ("submittedAt", "deadline", "heldAt", "heldYen")}
    with sender:
        sender.send_bytes(encode(dict(submitted=timing, requestHash=record.pop("requestHash"))))
    interrupt_primary(receiver, observer, 65)
    result = receive(receiver, 150, 65536)
    require(set(result) == {"removed", "protected", "recording", "delivery", "observation", "packet",
                            "windowsSha256", "takeover"}, "Unexpected early standby report")
    record.update(result)
    record["takeover"]["armedAt"] = armed


def transfer(observer, backup, record, submitted, binding, token, port, pin):
    sender, receiver, armed, provider = backup
    request = record.pop("request")
    verify_request(request, record["packet"], binding, submitted, port)
    fixture = dict(request, Token=token, Pin=pin, RecordingSha256=record["recording"], Standby=True)
    timing = {k: submitted[k] for k in ("submittedAt", "deadline")}
    with sender:
        sender.send_bytes(encode(dict(submitted=timing, recording=record["recording"], digest=request["Digest"],
                                      requestHash=request_hash(request))))
    with provider.stdin:
        provider.stdin.write(encode(fixture) + b"\n")
    interrupt_primary(receiver, observer, 25)
    require(provider.wait(timeout=90) == 0, "Standby cleanup unconfirmed")
    result = receive(receiver, 10)
    require(set(result) == {"takeover", "observation"}, "Unexpected standby report")
    record["observation"] = result["observation"]
    record["takeover"] = dict(result["takeover"], armedAt=armed)
