"""Local-only DG52 controller disconnection and stale-owner drills. No network clients."""
from contextlib import contextmanager, ExitStack
from dataclasses import replace
from functools import partial
import multiprocessing as mp
import os
import sqlite3
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Lock
from time import monotonic
from uuid import uuid4

from azure_isolation import FIXTURE_PREFIX
from azure_isolation_sample import sample
from azure_isolation_policy import timestamp
from azure_ledger import Confirmation, EMPTY_MS, LEASE_MS, Hold, Inventory, Ledger, Trial, require


CASES = ("primary-renewed", "delayed-command", "delayed-delivery", "lost-response", "interrupted-scan")


class Fleet:
    """Independent synthetic inventory. It survives the loss of the reaper process."""
    def __init__(self, ledger):
        self.trial = ledger.trial
        self.verify = ledger.verify_delivery
        self.lock = Lock()
        self.assets = list(self.trial.targets + self.trial.retained)
        self.arrivals = 0
        self.calls = []
        self.history = {}
        self.lookups = []

    def inventory(self, request=None):
        with self.lock:
            return Inventory(self.trial.scope, tuple(self.assets), request=request)

    def delete(self, message):
        with self.lock:
            self.arrivals += 1
            done, order = self.verify(message)
            require(order.operation not in self.history, "duplicate-delivery")
            # A resource can change after the sender's last snapshot, including under the same name.
            require(done == len(self.history) and
                    self.trial.matches(Inventory(self.trial.scope, tuple(self.assets)), done), "delivery-inventory")
            receipt = Confirmation(order, message.pin())
            self.assets.remove(order.target)
            self.history[order.operation] = receipt
            self.calls.append(order)

    def lookup(self, operation):
        with self.lock:
            self.lookups.append(operation)
            return self.history.get(operation)


class RemoteFleet:
    def __init__(self, port):
        self.port = port

    def inventory(self, request):
        return call(self.port, "inventory", request)

    def delete(self, message):
        return send_request(self.port, "delete", message)

    def lookup(self, operation):
        return call(self.port, "lookup", operation)


def call(port, method, *args):
    receive = send_request(port, method, *args)
    return receive()


def send_request(port, method, *args):
    request = uuid4().hex
    deadline = monotonic() + 15
    port.send((request, method, args))
    return partial(read_reply, port, request, deadline)


def read_reply(port, request, deadline):
    while True:
        remaining = deadline - monotonic()
        if remaining <= 0 or not port.poll(remaining):
            raise TimeoutError("actor-timeout")
        result = port.recv()
        require(type(result) is tuple and len(result) == 3, "actor-reply")
        response, status, value = result
        if response != request:
            continue
        if status == "hold":
            raise Hold(value)
        require(status == "ok", "actor-reply")
        return value


def serve(port, ledger, actor, fleet_port, executor):
    trial = ledger.trial
    with port, ExitStack() as stack:
        if actor == "inventory":
            fleet = Fleet(ledger)
            queued = []

            def deliver_queued(alter=False):
                require(len(queued) == 1, "missing-delivery")
                message = queued[0]
                if alter:
                    message = replace(message, order=replace(message.order, target=trial.retained[0]))
                fleet.delete(message)

            def counts():
                require(fleet.assets == list(trial.retained) and
                        [order.target for order in fleet.calls] == list(trial.targets) and
                        len(fleet.calls) == len(fleet.history) and
                        fleet.arrivals == len(fleet.calls) + (2 if queued else 0), "inventory-history")
                return len(fleet.calls), len(fleet.lookups)

            methods = dict(inventory=fleet.inventory, lookup=fleet.lookup, delete=fleet.delete, counts=counts,
                           deliver=deliver_queued)
        elif actor == "reaper":
            provider = RemoteFleet(stack.enter_context(fleet_port))
            methods = dict(delete=lambda order: ledger.execute(executor, order, provider),
                           lookup=lambda: ledger.reconcile(executor, provider),
                           scan=lambda: ledger.observe(executor, provider))
        else:
            require(actor in ("primary", "standby"), "role")
            worker = trial.primary if actor == "primary" else trial.standby
            methods = dict(renew=lambda epoch: ledger.heartbeat(worker, epoch),
                           record=lambda epoch, *args: ledger.record(worker, epoch, *args),
                           propose=lambda epoch: ledger.propose(worker, epoch),
                           claim=lambda epoch: ledger.takeover(worker, epoch))
        port.send(("armed", os.getpid()))
        while True:
            try:
                request, action, args = port.recv()
            except EOFError:
                return
            if action == "queue-delete" and actor == "inventory":
                queued.append(args[0])
                continue
            drop = action == "drop-delete-ack" and actor == "inventory"
            if drop:
                action = "delete"
            if action in ("lose-worker", "defer-worker") and actor == "reaper":
                fault = "queue-delete" if action == "defer-worker" else "drop-delete-ack"

                def lost(message):
                    fleet_port.send((uuid4().hex, fault, (message,)))
                    raise SystemExit(52)
                provider.delete = lost
                action = "delete"
            if action == "lose-scan" and actor == "reaper":
                def unread(query):
                    fleet_port.send((uuid4().hex, "inventory", (query,)))
                    require(fleet_port.poll(15), "no-reply-to-delay")
                    raise SystemExit(52)
                provider.inventory = unread
                action = "scan"
            try:
                require(action in methods, "wrong-role")
                reply = methods[action](*args)
            except Hold as exc:
                if not drop:
                    port.send((request, "hold", str(exc)))
            else:
                if not drop:
                    port.send((request, "ok", reply))


@contextmanager
def actor(ctx, ledger, role, fleet_port=None, *, crash=False):
    executor = ledger.restart_reaper(ledger.state().reaper) if role == "reaper" else None
    client, worker = ctx.Pipe()
    child = ctx.Process(target=serve, args=(worker, ledger, role, fleet_port, executor))
    with client, worker:
        child.start()
        worker.close()
        try:
            require(client.poll(15) and client.recv() == ("armed", child.pid), "not-armed")
            yield client
        finally:
            client.close()
            child.join(15)
            if child.is_alive():
                child.kill()
                child.join(5)
        require(child.exitcode == (52 if crash else 0), "actor-exit")


def control_pc(socket, scope):
    with socket:
        # A killed controller cannot run TemporaryDirectory cleanup after a broken send.
        with TemporaryFile(prefix="dg52-control-") as local:
            local.write(scope.encode("ascii"))
            local.seek(0)
            request = local.read()
        socket.send_bytes(request)


def disconnect(ctx, ledger):
    incoming, outgoing = ctx.Pipe(duplex=False)
    with incoming, outgoing:
        pc = ctx.Process(target=control_pc, args=(outgoing, ledger.trial.scope))
        pc.start()
        outgoing.close()
        try:
            require(incoming.poll(15), "controller-timeout")
            ledger.submit(incoming.recv_bytes(64).decode("ascii"))
        finally:
            incoming.close()
            pc.join(10)
            if pc.is_alive():
                pc.kill()
                pc.join(5)
            exitcode = pc.exitcode
            pc.close()
        require(exitcode == 0, "controller-disconnect-unproven")


@contextmanager
def controller_handoff(ctx, ledger):
    require(ledger.state().submitted is None, "dispatch")
    failed = False
    try:
        disconnect(ctx, ledger)
    except (EOFError, OSError, sqlite3.Error, ValueError):
        # A lost reply after commit is not a cancellation. Only the ledger can authorize recovery.
        failed = True
        try:
            submitted = ledger.state().submitted
        except (OSError, sqlite3.Error):
            # Keep the independent readers alive if this observer cannot confirm the commit.
            pass
        else:
            require(submitted is not None, "controller-not-admitted")
    yield
    require(not failed, "controller-failed")


def denied(port, code, action, *args):
    try:
        call(port, action, *args)
    except Hold as exc:
        require(str(exc) == code, "wrong-denial")
        return
    raise Hold("missing-denial")


def choose_owner(ledger, primary, standby, reaper, order, case):
    ledger.advance(LEASE_MS - 1)
    denied(standby, "takeover", "claim", 1)
    if case == "primary-renewed":
        call(primary, "renew", 1)
    ledger.advance(1)
    if case == "primary-renewed":
        denied(standby, "takeover", "claim", 1)
        return primary, 1
    require(call(standby, "claim", 1) == 2, "did-not-take-over")
    denied(standby, "takeover", "claim", 1)
    denied(primary, "fenced", "renew", 1)
    denied(primary, "fenced", "propose", 2)
    denied(reaper, "fenced", "delete", order)
    return standby, 2


def remove_targets(ledger, owner, epoch, reaper):
    for _ in ledger.trial.targets[ledger.state().done:]:
        command = call(owner, "propose", epoch)
        call(reaper, "delete", command)
        ledger.advance(1000)


def finish(ledger, owner, epoch, reaper, fleet, order):
    remove_targets(ledger, owner, epoch, reaper)
    denied(reaper, "fenced" if epoch == 2 else "no-target", "delete", order)
    require(call(reaper, "scan") == "waiting", "first-empty")
    ledger.advance(EMPTY_MS - 1)
    require(call(reaper, "scan") == "waiting", "short-gap")
    ledger.advance(1)
    require(call(reaper, "scan") == "closed", "unclosed")
    calls, reads = call(fleet, "counts")
    result = ledger.state()
    require(result.epoch == epoch and result.closed < ledger.trial.deadline and result.pending is None and
            result.closed - result.first == EMPTY_MS and result.done == calls == reads == len(ledger.trial.targets),
            "no-closure")
    return calls, result.closed - ledger.trial.start


def recover(ledger, primary, standby, reaper, fleet, order, case):
    owner, epoch = choose_owner(ledger, primary, standby, reaper, order, case)
    if case in ("lost-response", "delayed-delivery"):
        denied(standby, "lookup-only", "propose", 2)
        if case == "delayed-delivery":
            denied(fleet, "delivery", "deliver", True)
            require(ledger.trial.matches(call(fleet, "inventory"), 0), "premature-deletion")
            call(fleet, "deliver")
            denied(fleet, "duplicate-delivery", "deliver")
            denied(standby, "lookup-only", "propose", 2)
        call(reaper, "lookup")
    return finish(ledger, owner, epoch, reaper, fleet, order)


def lose_worker(ledger, reaper, order, *, defer=False):
    try:
        call(reaper, "defer-worker" if defer else "lose-worker", order)
    except (EOFError, BrokenPipeError):
        require(ledger.state().pending == order, "lost-intent")
    else:
        raise Hold("expected-disconnection")


def interrupt_scan(ledger, owner, epoch, reaper, fleet):
    remove_targets(ledger, owner, epoch, reaper)
    require(call(reaper, "scan") == "waiting" and ledger.state().first is not None, "missing-first")
    ledger.advance(EMPTY_MS)
    try:
        call(reaper, "lose-scan")
    except (EOFError, BrokenPipeError):
        state = ledger.state()
        require(state.first is None and state.scan and state.closed is None and fleet.poll(1), "missing-interruption")
    else:
        raise Hold("expected-interruption")


def drill(case):
    require(case in CASES, "unsupported-drill")
    lost = case in ("delayed-delivery", "lost-response", "interrupted-scan")
    ctx = mp.get_context("spawn")
    plan, snapshot = sample(with_arm=True, attempt=FIXTURE_PREFIX + uuid4().hex[-12:])
    trial = Trial.from_snapshot(plan, snapshot, timestamp(snapshot["finishedAt"]))
    with TemporaryDirectory(prefix="dg52-host-") as root, ExitStack() as stack:
        ledger = Ledger.create(root, trial)
        fleet = stack.enter_context(actor(ctx, ledger, "inventory"))
        primary = stack.enter_context(actor(ctx, ledger, "primary"))
        standby = stack.enter_context(actor(ctx, ledger, "standby"))
        with actor(ctx, ledger, "reaper", fleet, crash=lost) as original:
            stack.enter_context(controller_handoff(ctx, ledger))
            order = call(primary, "propose", 1)
            denied(primary, "wrong-role", "delete", order)
            if not lost:
                return recover(ledger, primary, standby, original, fleet, order, case)
            if case == "interrupted-scan":
                owner, epoch = choose_owner(ledger, primary, standby, original, order, case)
                interrupt_scan(ledger, owner, epoch, original, fleet)
            else:
                lose_worker(ledger, original, order, defer=case == "delayed-delivery")
        with actor(ctx, ledger, "reaper", fleet) as reaper:
            if case == "interrupted-scan":
                call(owner, "renew", epoch)
                require(ledger.state().scan is None, "interrupted-scan")
                return finish(ledger, owner, epoch, reaper, fleet, order)
            return recover(ledger, primary, standby, reaper, fleet, order, case)


def main():
    try:
        for case in CASES:
            calls, elapsed = drill(case)
            exclusion = "standby blocked" if case == "primary-renewed" else "old owner fenced"
            print(f"PASS DG52 LEDGER {case} | controller disconnected | {exclusion} | "
                  f"{calls} single deletions | empty gap {EMPTY_MS} ms | virtual elapsed {elapsed} ms")
    except (Hold, OSError, sqlite3.Error, EOFError, ValueError, TypeError):
        print("HOLD DG52 LEDGER | incomplete simulation | NO LAUNCH", file=sys.stderr)
        return 2
    print("PASS DG52 LEDGER | simulation only | billing pending | live acceptance unverified | NO LAUNCH")
    return 0


if __name__ == "__main__":
    sys.exit(main())
