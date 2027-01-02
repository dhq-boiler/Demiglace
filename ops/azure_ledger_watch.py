"""DG52 local exercise: no command channel to either monitor or the reaper after admission."""
from contextlib import ExitStack
from dataclasses import dataclass, replace
import multiprocessing as mp
from multiprocessing.connection import wait
import os
import sqlite3
from struct import Struct
import sys
from tempfile import TemporaryDirectory
from time import monotonic, monotonic_ns, sleep
from uuid import uuid4

from azure_isolation import FIXTURE_PREFIX
from azure_isolation_sample import sample
from azure_ledger import EMPTY_MS, LEASE_MS, TRANSPORT_LOSS, Hold, Ledger, ReadUnavailable, Trial, require
from azure_ledger_drill import RemoteFleet, actor, call, controller_handoff, send_request


# This bounds only the local exercise. The trial's original deadline never moves.
TIMEOUT = (LEASE_MS + EMPTY_MS) / 1000 + 50
POLL = 0.2
PRIMARY_EXIT = 52
NOTICE = Struct("!Q32s32s")


def wait_for(ledger, until, condition):
    while monotonic() < until:
        state = ledger.state()
        if condition(state):
            return state
        sleep(POLL)
    raise Hold("watch-timeout")


def forward_notice(source, binding, scope, standby_port, primary_port, armed, until):
    """A single reader validates the original receipt. Neither monitor can consume the other's copy."""
    import azure_windows as windows

    with source, standby_port, primary_port, armed:
        armed.send(("armed", os.getpid()))
        try:
            if not source.poll(max(0, until - monotonic())):
                return
        except (EOFError, OSError):
            return
        _, _, _, digest = windows.notice(source, binding)
        if digest is None:
            return
        packet = NOTICE.pack(monotonic_ns(), bytes.fromhex(scope), bytes.fromhex(digest))
        for port in (standby_port, primary_port):
            try:
                port.send_bytes(packet)
            except (EOFError, OSError):
                # An exited consumer must not cause either the upload or the notification to be retried.
                continue


def notice_ports(ctx, stack, recording, scope, until):
    if recording is None:
        return {}
    binding, source = recording
    standby_rx, standby_tx = ctx.Pipe(duplex=False)
    primary_rx, primary_tx = ctx.Pipe(duplex=False)
    ready, armed = ctx.Pipe(duplex=False)
    ports = {"standby": stack.enter_context(standby_rx), "primary": stack.enter_context(primary_rx)}
    with ready:
        with armed, standby_tx, primary_tx:
            relay = ctx.Process(target=forward_notice,
                                args=(source, binding, scope, standby_tx, primary_tx, armed, until))
            relay.start()
            stack.callback(stop, relay)
        require(receive(ready, until, "armed") == relay.pid, "not-armed")
    return ports


def pin_notice(ledger, worker, epoch, port):
    import azure_windows as windows

    state, trial = ledger.state(), ledger.trial
    if state.receipt is not None or state.serial or state.submitted is None or state.now >= trial.deadline:
        return
    # An already buffered notice may predate takeover. A new 55-second wait would delay cleanup.
    cutoff = min(trial.deadline, state.submitted + windows.NOTICE_TIMEOUT * 1000)
    try:
        if not port.poll(max(0, cutoff - state.now) / 1000):
            return
        packet = port.recv_bytes(NOTICE.size)
    except (EOFError, OSError):
        return
    if len(packet) != NOTICE.size:
        return
    received, scope, digest = NOTICE.unpack(packet)
    arrival = trial.observed + (received - trial.clock_origin_ns) // 1_000_000
    if (scope.hex() != trial.scope or not any(digest) or received > monotonic_ns()
            or not state.submitted <= arrival < cutoff):
        return
    ledger.record(worker, epoch, trial.attempt, trial.kit_digest, digest.hex())


def primary(ledger, until, interrupted, recording, *, lose_primary=False):
    wait_for(ledger, until, lambda s: s.submitted is not None)
    worker = ledger.trial.primary
    ledger.heartbeat(worker, 1)
    if recording is not None:
        pin_notice(ledger, worker, 1, recording)
        ledger.heartbeat(worker, 1)
    if not interrupted:
        return monitor(ledger, until, worker, 1)
    order = ledger.propose(worker, 1)
    if lose_primary:
        # The old job disappears without returning its proposal or signalling its replacement.
        wait_for(ledger, until, lambda s: s.pending == order)
        raise SystemExit(PRIMARY_EXIT)
    # The old job remains alive but stops renewing its lease, with no failure notice.
    wait_for(ledger, until, lambda s: s.epoch == 2)
    for command in (ledger.heartbeat, ledger.propose):
        try:
            command(worker, 1)
        except Hold as exc:
            require(str(exc) == "fenced", "old-owner")
        else:
            raise Hold("old-owner")
    return order.operation


def standby(ledger, until, recording=None):
    worker = ledger.trial.standby
    expired = wait_for(ledger, until, lambda s: s.closed is not None or
                       (s.submitted is not None and s.now >= s.until))
    if expired.closed is not None:
        return 0
    epoch = ledger.takeover(worker, expired.epoch)
    if recording is not None:
        pin_notice(ledger, worker, epoch, recording)
    return monitor(ledger, until, worker, epoch)


def monitor(ledger, until, worker, epoch):
    proposed = 0
    while monotonic() < until:
        state = ledger.state()
        if state.closed is not None:
            return proposed
        if state.until - state.now < LEASE_MS * 2 // 3:
            try:
                ledger.heartbeat(worker, epoch)
            except Hold as exc:
                # The reaper may have completed the second scan since the last read.
                if str(exc) == "fenced" and ledger.state().closed is not None:
                    return proposed
                raise
        if state.proposal is None and state.pending is None and state.done < len(ledger.trial.targets):
            ledger.propose(worker, epoch)
            proposed += 1
        sleep(POLL)
    raise Hold("monitor-timeout")


class DelayedFleet(RemoteFleet):
    def __init__(self, port, ledger, until):
        super().__init__(port)
        self.ledger = ledger
        self.until = until
        self.delayed = None
        self.lost = None

    def inventory(self, request):
        inventory = super().inventory(request)
        if self.delayed is None:
            state = self.ledger.state()
            if state.pending is not None and state.epoch == 1:
                self.delayed = state.pending.operation
                # Hold the final read past expiry. The sender must recheck authority when this returns.
                wait_for(self.ledger, self.until, lambda s: s.epoch == 2)
        return inventory

    def delete(self, message):
        if self.lost is None:
            self.lost = message.order.operation
            send_request(self.port, "drop-delete-ack", message)
            return lost_reply
        return super().delete(message)


def lost_reply():
    raise TimeoutError


class ReadLossFleet(DelayedFleet):
    """Drop responses on the receiving side, after the inventory actor has processed the requests."""
    def __init__(self, port, ledger, until):
        super().__init__(port, ledger, until)
        self.missed = set()
        self.scans = 0
        self.disk_lookups = 0

    def inventory(self, request):
        result = super().inventory(request)
        state = self.ledger.state()
        if state.done == 1:
            if state.proposal is not None:
                phase = "initial"
            elif self.disk_lookups:
                phase = "confirmation"
            else:
                phase = "final"
            if phase not in self.missed:
                self.missed.add(phase)
                raise EOFError
        if state.scan is not None:
            self.scans += 1
            # Lose the first scan, then the reply that would have confirmed closure.
            if self.scans in (1, 3):
                raise TimeoutError
        return result

    def lookup(self, operation):
        result = super().lookup(operation)
        if self.ledger.state().done == 1:
            self.disk_lookups += 1
            if self.disk_lookups == 1:
                raise ConnectionResetError
            if self.disk_lookups == 2:
                return None
        return result


@dataclass(frozen=True)
class Recovery:
    stale: str | None
    lost: str | None
    observed_gap_ns: int
    cancelled: int
    unconfirmed: int
    reset_scans: int
    primary_exit_at: int | None = None


def reap(ledger, until, port, interrupted, read_loss=False):
    if read_loss:
        provider = ReadLossFleet(port, ledger, until)
    else:
        provider = DelayedFleet(port, ledger, until) if interrupted else RemoteFleet(port)
    result = recover(ledger, until, provider, ledger.trial.reaper)
    if interrupted:
        require((result.stale, result.lost) == (provider.delayed, provider.lost), "fault-order")
    if read_loss:
        require(provider.missed == {"initial", "final", "confirmation"} and
                provider.disk_lookups == 4 and provider.scans == 5, "missing-fault")
    return result


def recover(ledger, until, provider, executor):
    """Recover from the journal without knowing which failures the exercise will inject."""
    trial = ledger.trial
    stale = lost = first_reply = None
    cancelled = unconfirmed = reset_scans = 0
    delay = POLL
    while monotonic() < until:
        state = ledger.state()
        require(state.reaper == executor, "not-reaper")
        order = None
        try:
            if state.pending is not None:
                ledger.reconcile(executor, provider)
            elif state.proposal is not None:
                worker = trial.primary if state.epoch == 1 else trial.standby
                order = trial.order(worker, state.epoch, state.done, state.serial)
                ledger.execute(executor, order, provider)
            elif state.done == len(trial.targets):
                if state.first is None:
                    require(ledger.observe(executor, provider, expected_epoch=state.epoch) == "waiting", "first-empty")
                    first_reply = monotonic_ns()
                else:
                    require(first_reply is not None, "missing-first-reply")
                    gap = monotonic_ns() - first_reply
                    if gap >= EMPTY_MS * 1_000_000:
                        require(ledger.observe(executor, provider, expected_epoch=state.epoch) == "closed", "late")
                        return Recovery(stale, lost, gap, cancelled, unconfirmed, reset_scans)
            else:
                sleep(POLL)
                continue
            delay = POLL
        except ReadUnavailable:
            # Re-enter through committed state. Repeating execute() here could send the same delete twice.
            current = ledger.state()
            if state.done == len(trial.targets):
                require(current.reaper == executor and current.scan is None and current.first is None,
                        "scan-not-reset")
                first_reply = None
                reset_scans += 1
            elif current.pending is not None:
                require(current.pending == (state.pending or order), "intent-lost")
                unconfirmed += 1
            else:
                require(order is not None and current.done == state.done and current.proposal != order.operation,
                        "intent-lost")
                cancelled += 1
            delay = min(4, delay * 2)
        except TRANSPORT_LOSS:
            require(order is not None and ledger.state().pending == order, "intent-lost")
            lost = order.operation
        except Hold as exc:
            if str(exc) != "fenced" or order is None or state.epoch != 1:
                raise
            current = ledger.state()
            # Expiry can precede the standby's claim. Only that claim allows fresh work.
            require(stale is None and current.reaper == executor and current.pending is None
                    and current.done == state.done and current.closed is None
                    and (current.epoch == 2 or current.now >= current.until), "stale-order")
            if current.epoch == 1:
                wait_for(ledger, until, lambda s: s.epoch == 2 or s.reaper != executor)
            stale = order.operation
        sleep(min(delay, max(0, until - monotonic())))
    raise Hold("reaper-timeout")


def run_role(ledger, role, report, fleet, interrupted, recording, until, read_loss, *, lose_primary=False):
    with report, ExitStack() as stack:
        try:
            require(ledger.state().submitted is None, "late-start")
            if role == "reaper":
                stack.enter_context(fleet)
            if recording is not None:
                stack.enter_context(recording)
            report.send(("armed", os.getpid()))
            if role == "reaper":
                result = reap(ledger, until, fleet, interrupted, read_loss)
            elif role == "primary":
                result = primary(ledger, until, interrupted, recording, lose_primary=lose_primary)
            else:
                require(role == "standby", "role")
                result = standby(ledger, until, recording)
            report.send(("finished", result))
        except (Hold, sqlite3.Error, EOFError, OSError):
            report.send(("hold", role))


def receive(port, until, phase):
    remaining = until - monotonic()
    require(remaining > 0 and port.poll(remaining), "no-report")
    status, result = port.recv()
    require(status == phase, "worker-failed")
    return result


def finish_primary(ledger, port, child, until, lose_primary):
    try:
        reply = receive(port, until, "finished")
    except (EOFError, BrokenPipeError):
        # A broken result pipe alone proves neither the exit nor the point at which it happened.
        child.join(5)
        require(lose_primary and child.exitcode == PRIMARY_EXIT, "primary-exit")
        state = ledger.state()
        trial = ledger.trial
        first = trial.order(trial.primary, 1, 0, 1)
        require(state.submitted is not None and state.epoch == 1 and state.now < state.until
                and state.done == 0 and state.pending == first and state.reaper == trial.reaper,
                "primary-exit-phase")
        return first.operation, state.now
    child.join(5)
    require(not lose_primary and child.exitcode == 0, "primary-exit")
    return reply, None


def stop(child):
    if child.is_alive():
        child.kill()
        child.join(5)
    child.close()


def exercise(*, interrupted, read_loss=False, lose_primary=False):
    plan, snapshot = sample(with_arm=True, attempt=FIXTURE_PREFIX + uuid4().hex[-12:])
    trial = Trial.from_snapshot(plan, snapshot, realtime=True)
    with TemporaryDirectory(prefix="dg52-watch-") as root:
        return run(Ledger.create(root, trial), interrupted=interrupted, read_loss=read_loss,
                   lose_primary=lose_primary)


def run(ledger, *, interrupted, recording=None, read_loss=False, lose_primary=False):
    ctx = mp.get_context("spawn")
    trial = ledger.trial
    require(trial.clock_origin_ns is not None, "clock")
    require(all(type(flag) is bool for flag in (interrupted, read_loss, lose_primary))
            and (interrupted or not (read_loss or lose_primary)), "fault-scenario")
    timeout = TIMEOUT + (EMPTY_MS / 1000 if read_loss else 0)
    if recording is not None:
        import azure_windows as windows
        binding, notice = recording
        require(binding["attempt"] == trial.attempt and windows.identity(binding["kit"]) == trial.kit_digest
                and binding["provider"] == "azure" and notice.readable and not notice.writable, "recording")
        # The last heartbeat may occur after the full receipt wait, even with no movie.
        timeout += windows.NOTICE_TIMEOUT
    with ExitStack() as stack:
        fleet = stack.enter_context(actor(ctx, ledger, "inventory"))
        actors = {}
        until = monotonic() + timeout
        ports = notice_ports(ctx, stack, recording, trial.scope, until)
        for role in ("primary", "standby", "reaper"):
            # The supervisor has only the receiving ends. It cannot tell a worker to claim or delete.
            rx, tx = ctx.Pipe(duplex=False)
            stack.enter_context(rx)
            with tx:
                child = ctx.Process(target=run_role, args=(ledger, role, tx, fleet if role == "reaper" else None,
                                                          interrupted if role != "standby" else None,
                                                          ports.get(role), until,
                                                          role == "reaper" and read_loss),
                                    kwargs={"lose_primary": True} if role == "primary" and lose_primary else {})
                child.start()
                stack.callback(stop, child)
            if role in ports:
                ports[role].close()
            require(receive(rx, until, "armed") == child.pid, "not-armed")
            actors[rx] = role, child
        stack.enter_context(controller_handoff(ctx, ledger))
        detached = trial.observed + (monotonic_ns() - trial.clock_origin_ns) // 1_000_000
        reports = {}
        primary_exit_at = None
        while actors:
            ready = wait(list(actors), timeout=max(0, until - monotonic()))
            require(ready, "no-report")
            for rx in ready:
                role, child = actors.pop(rx)
                try:
                    if role == "primary":
                        reports[role], primary_exit_at = finish_primary(ledger, rx, child, until, lose_primary)
                    else:
                        reports[role] = receive(rx, until, "finished")
                        child.join(5)
                        require(child.exitcode == 0, "worker-exit")
                except (EOFError, OSError, ValueError, TypeError, sqlite3.Error):
                    # Losing either monitor's report must not tear down the other monitor and reaper.
                    if role == "reaper":
                        raise
                    reports[role] = None
        state = ledger.state()
        calls, reads = call(fleet, "counts")
        require(reports["primary"] is not None, "primary-failed")
        require(reports["standby"] is not None, "standby-failed")
        proof = reports["reaper"]
        expected = (2, 3, 2) if read_loss else (0, 0, 0)
        require((proof.cancelled, proof.unconfirmed, proof.reset_scans) == expected, "unexpected-read-loss")
        require(state.submitted <= detached < state.first < state.closed < trial.deadline
                and state.pending is None and state.done == calls == len(trial.targets)
                and reads == calls + proof.unconfirmed, "recovery")
        if interrupted:
            require(state.epoch == 2 and detached < state.previous_expiry <= state.changed < state.first
                    and state.previous_expiry >= state.submitted + LEASE_MS
                    and state.serial == calls + proof.cancelled + 1 and reports["standby"] == calls + proof.cancelled
                    and proof.stale == reports["primary"] and proof.lost and proof.lost != proof.stale, "takeover")
        else:
            require(state.epoch == 1 and state.changed is None and state.until >= state.submitted + LEASE_MS * 4 // 3
                    and state.serial == calls == reports["primary"] and reports["standby"] == 0
                    and proof.lost is None and proof.stale is None, "primary")
        first, last = state.observations
        require(last.issued - first.received >= EMPTY_MS and proof.observed_gap_ns >= EMPTY_MS * 1_000_000,
                "short-gap")
        if lose_primary:
            require(primary_exit_at is not None and detached <= primary_exit_at < state.previous_expiry
                    and state.reaper == trial.reaper, "primary-exit-phase")
            proof = replace(proof, primary_exit_at=primary_exit_at)
        return state, proof


def main():
    try:
        require(sys.argv[1:] in ([], ["--read-loss"], ["--primary-exit"]), "arguments")
        read_loss = "--read-loss" in sys.argv[1:]
        lose_primary = "--primary-exit" in sys.argv[1:]
        for interrupted in ((True,) if read_loss or lose_primary else (False, True)):
            state, proof = exercise(interrupted=interrupted, read_loss=read_loss, lose_primary=lose_primary)
            outcome = (f"takeover after {state.changed - state.submitted} ms | stale order refused"
                       " | lost response reconciled" if interrupted else "primary renewed | standby blocked")
            if lose_primary:
                outcome = f"primary exit observed after {proof.primary_exit_at - state.submitted} ms | " + outcome
            if read_loss:
                outcome += (f" | unsent cancelled {proof.cancelled} | lookup only {proof.unconfirmed}"
                            f" | empty scans reset {proof.reset_scans}")
            print(f"PASS DG52 WATCH | controller exited | {outcome} | {state.done} single deletions"
                  f" | measured empty gap {proof.observed_gap_ns // 1_000_000} ms"
                  f" | closed after {state.closed - state.submitted} ms", flush=True)
        print("PASS DG52 WATCH | simulation only | billing pending | live acceptance unverified | NO LAUNCH")
    except (Hold, sqlite3.Error, OSError, EOFError, ValueError, TypeError):
        print("HOLD DG52 WATCH | incomplete simulation | NO LAUNCH", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
