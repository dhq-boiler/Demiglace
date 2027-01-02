"""DG52 local fencing model. The service clock, provider and all identities are synthetic."""
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
import stat
from time import monotonic_ns
from uuid import uuid4

import azure_isolation as audit
from azure_isolation_policy import Hold, paths, require, timestamp, valid_receipt_digest


LEASE_MS = int(audit.MAX_HEARTBEAT.total_seconds()) * 1000
EMPTY_MS = int(audit.EMPTY_OBSERVATION_GAP.total_seconds()) * 1000
LIMIT_MS = int(audit.RECOVERY_LIMIT.total_seconds()) * 1000
TRANSPORT_LOSS = (ConnectionError, EOFError, TimeoutError)


class ReadUnavailable(Hold):
    """A missing observation that can be queried again from committed state."""


def require_inventory(matched, reason):
    if matched is None:
        raise ReadUnavailable(reason)
    require(matched, reason)


def milliseconds(stamp):
    return int(timestamp(stamp).timestamp()) * 1000


@dataclass(frozen=True)
class Worker:
    name: str
    principal: str
    job: str


@dataclass(frozen=True)
class Reaper(Worker):
    instance: str


@dataclass(frozen=True)
class Asset:
    name: str
    resource: str
    owner: str
    incarnation: str


@dataclass(frozen=True)
class Order:
    scope: str
    worker: Worker
    epoch: int
    serial: int
    operation: str
    target: Asset

    def matches(self, expected):
        return (type(self.worker) is Worker and type(self.target) is Asset
                and type(self.epoch) is int and type(self.serial) is int and self == expected)


@dataclass(frozen=True)
class Delivery:
    order: Order
    ticket: bytes = field(repr=False)

    def pin(self):
        require(type(self.ticket) is bytes and len(self.ticket) == 16, "delivery")
        return sha256(self.ticket + audit.canonical(asdict(self.order))).digest()


@dataclass(frozen=True)
class Confirmation:
    order: Order
    pin: bytes


@dataclass(frozen=True)
class Inventory:
    scope: str
    assets: tuple
    complete: bool = True
    settled: bool = True
    request: str | None = None


@dataclass(frozen=True)
class Trial:
    scope: str
    attempt: str
    kit_digest: str
    primary: Worker
    standby: Worker
    reaper: Reaper
    start: int
    deadline: int
    observed: int
    heartbeat: int
    targets: tuple
    retained: tuple
    clock_origin_ns: int | None = None

    @classmethod
    def from_snapshot(cls, plan, snapshot, now=None, *, realtime=False):
        require(type(realtime) is bool and (not realtime or now is None), "clock")
        origin = monotonic_ns() if realtime else None
        now = now or datetime.now(timezone.utc)
        audit.inspect(plan, snapshot, "synthetic", now, require_arm=True)
        monitors = snapshot["sections"]["monitors"]["value"]
        require(monitors["epoch"] == 1, "initial-generation")
        acknowledgements = monitors["window"]["acknowledgements"]
        workers = [Worker(name, acknowledgements[name]["principalId"], acknowledgements[name]["jobId"])
                   for name in ("primary", "standby")]
        job = acknowledgements["reaper"]
        reaper = Reaper("reaper", job["principalId"], job["jobId"], uuid4().hex)
        start, deadline = (milliseconds(plan["window"][k]) for k in ("start", "deadline"))
        observed = int(now.timestamp()*1000)
        heartbeat = milliseconds(monitors["observers"]["primary"]["heartbeat"])
        require(heartbeat <= observed < heartbeat + LEASE_MS, "owner-expired")
        # Fixture IDs are intentionally reusable. A second run must not accept the first run's commands.
        scope = sha256(audit.canonical([snapshot, uuid4().hex])).hexdigest()
        p = paths(plan)
        work = p["work"] + "/providers/"
        resources = (("vm", work + "Microsoft.Compute/virtualMachines/synthetic"),
                     ("disk", work + "Microsoft.Compute/disks/os"),
                     ("nic", work + "Microsoft.Network/networkInterfaces/work"),
                     *((k, p[k]) for k in ("subnet", "vnet", "nsg", "policy", "work", "net")))
        targets = tuple(Asset(name, rid, scope, uuid4().hex) for name, rid in resources)
        retained = (Asset("foreign", p["subscription"] + "/resourceGroups/unrelated", uuid4().hex, uuid4().hex),
                    Asset("evidence", p["archive"], scope, uuid4().hex),
                    Asset("monitor", p["control"], scope, uuid4().hex))
        kit_digest = sha256(audit.canonical(plan["kit"])).hexdigest()
        return cls(scope, plan["attempt"], kit_digest, *workers, reaper, start, deadline, observed, heartbeat,
                   targets, retained, origin)

    def fingerprint(self):
        return sha256(audit.canonical(asdict(self))).digest()

    def order(self, worker, epoch, index, serial):
        require(type(index) is int and 0 <= index < len(self.targets), "no-target")
        require(type(serial) is int and serial > 0, "order-serial")
        target = self.targets[index]
        digest = sha256(audit.canonical([self.scope, worker.job, epoch, serial, target.incarnation])).hexdigest()
        return Order(self.scope, worker, epoch, serial, digest, target)

    def matches(self, inventory, done):
        expected = self.targets[done:] + self.retained
        return (type(inventory) is Inventory and inventory.scope == self.scope and
                inventory.complete is True and inventory.settled is True and
                type(inventory.assets) is tuple and len(inventory.assets) == len(expected) and
                all(type(v) is Asset and v in expected for v in inventory.assets) and
                set(inventory.assets) == set(expected))


@dataclass(frozen=True)
class Observation:
    request: str
    issued: int
    received: int


@dataclass(frozen=True)
class State:
    now: int
    submitted: int | None
    epoch: int
    until: int
    previous_expiry: int | None
    changed: int | None
    receipt: str | None
    done: int
    serial: int
    proposal: str | None
    pending: Order | None
    reaper: Reaper
    scan: str | None
    first: int | None
    closed: int | None
    observations: tuple[Observation, ...]


_SCHEMA = """
CREATE TABLE trial (
 id INTEGER PRIMARY KEY CHECK (id = 1),
 fingerprint BLOB NOT NULL, start INTEGER NOT NULL, deadline INTEGER NOT NULL,
 now INTEGER NOT NULL, submitted INTEGER,
 epoch INTEGER NOT NULL CHECK (epoch IN (1, 2)), lease INTEGER NOT NULL,
 previous_expiry INTEGER, changed INTEGER, receipt TEXT,
 done INTEGER NOT NULL DEFAULT 0, serial INTEGER NOT NULL DEFAULT 0 CHECK (serial >= 0),
 proposal TEXT, pending TEXT,
 reaper TEXT NOT NULL, scan TEXT, first INTEGER, closed INTEGER
) STRICT;
CREATE TABLE operations (
 position INTEGER PRIMARY KEY, operation TEXT UNIQUE NOT NULL, epoch INTEGER NOT NULL, serial INTEGER UNIQUE NOT NULL,
 reserved INTEGER NOT NULL, confirmed INTEGER, delivery BLOB UNIQUE NOT NULL CHECK (length(delivery) = 32),
 confirmation BLOB
) STRICT;
CREATE TABLE observations (
 position INTEGER PRIMARY KEY CHECK (position IN (1, 2)), request TEXT UNIQUE NOT NULL,
 epoch INTEGER NOT NULL, reaper TEXT NOT NULL, issued INTEGER NOT NULL, received INTEGER NOT NULL
) STRICT;
"""


@dataclass(frozen=True)
class Ledger:
    file: Path
    trial: Trial
    identity: tuple

    @classmethod
    def create(cls, folder, trial):
        folder, info = audit.local_info(folder)
        require(stat.S_ISDIR(info.st_mode), "storage")
        file = folder / "monitor.sqlite"
        with file.open("xb"):
            pass
        obj = cls(file, trial, cls._identity(file))
        with closing(obj._open()) as db:
            db.executescript(_SCHEMA)
            db.execute("INSERT INTO trial (id,fingerprint,start,deadline,now,submitted,epoch,lease,reaper) "
                       "VALUES (1, ?, ?, ?, ?, NULL, 1, ?, ?)",
                       (trial.fingerprint(), trial.start, trial.deadline, trial.observed, trial.heartbeat + LEASE_MS,
                        trial.reaper.instance))
        return obj

    @staticmethod
    def _identity(path):
        _, info = audit.local_info(path)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_ino, "storage")
        return info.st_dev, info.st_ino

    def _open(self, *, readonly=False):
        require(self.identity == self._identity(self.file), "ledger-replaced")
        mode = "ro" if readonly else "rw"
        db = sqlite3.connect(self.file.as_uri() + "?mode=" + mode, uri=True, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        if not readonly:
            db.execute("PRAGMA synchronous=FULL")
        return db

    def _read(self, db):
        row = db.execute("SELECT * FROM trial WHERE id=1").fetchone()
        t = self.trial
        require(row and (row["fingerprint"], row["start"], row["deadline"]) == (t.fingerprint(), t.start, t.deadline)
                and row["deadline"] - row["start"] == LIMIT_MS, "wrong-trial")
        now, epoch, until = row["now"], row["epoch"], row["lease"]
        require(t.observed <= now and t.heartbeat + LEASE_MS <= until <= now + LEASE_MS, "clock")
        submitted, expiry, changed = row["submitted"], row["previous_expiry"], row["changed"]
        require(submitted is None or (t.observed <= submitted <= now and
                submitted < t.heartbeat + LEASE_MS and submitted + EMPTY_MS < t.deadline), "dispatch-time")
        if epoch == 1:
            require(expiry is None and changed is None, "takeover-record")
        else:
            require(submitted is not None and expiry is not None and changed is not None and
                    t.heartbeat + LEASE_MS <= expiry <= changed <= now and
                    changed + LEASE_MS <= until, "takeover-record")
        done, pending, previous, generation, last_serial = 0, None, submitted, 1, 0
        for item in db.execute("SELECT * FROM operations ORDER BY position"):
            require(submitted is not None and pending is None and done == item["position"] and
                    last_serial < item["serial"] <= row["serial"] and
                    generation <= item["epoch"] <= epoch and previous <= item["reserved"] <= now, "journal")
            generation = item["epoch"]
            last_serial = item["serial"]
            if generation == 1:
                require(item["reserved"] < (expiry if expiry is not None else until), "old-owner")
            else:
                require(changed <= item["reserved"] < until, "premature-takeover")
            order = t.order(t.primary if generation == 1 else t.standby, generation, done, last_serial)
            require(item["operation"] == order.operation, "operation")
            if item["confirmed"] is None:
                require(item["confirmation"] is None, "confirmation")
                pending = order
            else:
                previous = item["confirmed"]
                require(item["reserved"] <= previous <= now and
                        item["confirmation"] == item["delivery"], "confirmation")
                done += 1
        # A missing final intent would otherwise look exactly like a safe opportunity to retry.
        require(row["done"] == done and row["pending"] == (pending.operation if pending else None)
                and (not pending or pending.serial == row["serial"]),
                "incomplete-journal")
        proposal, first, closed = row["proposal"], row["first"], row["closed"]
        if proposal is not None:
            worker = t.primary if epoch == 1 else t.standby
            require(submitted is not None and not pending and last_serial < row["serial"]
                    and proposal == t.order(worker, epoch, done, row["serial"]).operation, "proposal")
        require(re.fullmatch("[a-f0-9]{32}", row["reaper"]), "reaper-instance")
        reaper = replace(t.reaper, instance=row["reaper"])
        scan = row["scan"]
        require(scan is None or (re.fullmatch("[a-f0-9]{32}", scan) and done == len(t.targets)
                                and first is None and closed is None), "active-scan")
        require(first is None or (done == len(t.targets) and previous <= first <= now
                                 and (changed is None or changed <= first)), "first-scan")
        require(closed is None or (first is not None and first + EMPTY_MS <= closed <= now), "closure")
        observations = []
        for entry in db.execute("SELECT * FROM observations ORDER BY position"):
            require(entry["position"] == len(observations) + 1 and re.fullmatch("[a-f0-9]{32}", entry["request"])
                    and entry["epoch"] == epoch and entry["reaper"] == reaper.instance
                    and submitted is not None and previous <= entry["issued"] <= entry["received"] <= now
                    and (changed is None or changed <= entry["issued"]), "scan-proof")
            observations.append(Observation(entry["request"], entry["issued"], entry["received"]))
            previous = entry["received"] + EMPTY_MS
        require([item.received for item in observations] == [v for v in (first, closed) if v is not None],
                "scan-proof")
        receipt = row["receipt"]
        require(receipt is None or (submitted is not None and valid_receipt_digest(receipt)), "receipt")
        return State(now, submitted, epoch, until, expiry, changed, receipt, done, row["serial"], proposal, pending,
                     reaper, scan, first, closed, tuple(observations))

    @contextmanager
    def _transaction(self, *, write=True):
        with closing(self._open(readonly=not write)) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            state = self._read(db)
            origin = self.trial.clock_origin_ns
            if origin is not None:
                # Never rely on the disconnected controller to advance a lease or on a client timestamp.
                now = self.trial.observed + (monotonic_ns() - origin) // 1_000_000
                require(now >= state.now, "clock")
                state = replace(state, now=now)
                if write:
                    db.execute("UPDATE trial SET now=?", (now,))
            yield db, state

    def state(self):
        with self._transaction(write=False) as (_, state):
            return state

    def advance(self, milliseconds):
        # Only the local fault harness moves the service clock. Requests carry no client timestamp.
        require(self.trial.clock_origin_ns is None and type(milliseconds) is int and milliseconds >= 0, "clock")
        with self._transaction() as (db, _):
            db.execute("UPDATE trial SET now=now+?", (milliseconds,))

    def submit(self, scope):
        with self._transaction() as (db, s):
            require(scope == self.trial.scope and s.submitted is None and s.epoch == 1, "dispatch")
            require(s.now < s.until and s.now + EMPTY_MS < self.trial.deadline, "dispatch-expired")
            db.execute("UPDATE trial SET submitted=now")

    def _owner(self, s, worker, epoch):
        require(s.submitted is not None and s.closed is None and type(epoch) is int and epoch == s.epoch and
                worker == (self.trial.primary if s.epoch == 1 else self.trial.standby) and
                s.now < s.until, "fenced")

    def heartbeat(self, worker, epoch):
        with self._transaction() as (db, s):
            self._owner(s, worker, epoch)
            db.execute("UPDATE trial SET lease=?", (s.now + LEASE_MS,))

    def takeover(self, worker, expected):
        with self._transaction() as (db, s):
            require(worker == self.trial.standby and type(expected) is int and expected == s.epoch == 1 and
                    s.submitted is not None and s.closed is None and s.now >= s.until, "takeover")
            db.execute("UPDATE trial SET epoch=2, previous_expiry=lease, changed=now, lease=?, "
                       "proposal=NULL, first=NULL, scan=NULL "
                       "WHERE epoch=1", (s.now + LEASE_MS,))
            db.execute("DELETE FROM observations")
            return 2

    def restart_reaper(self, previous):
        with self._transaction() as (db, s):
            require(s.closed is None and previous == s.reaper, "not-reaper")
            current = replace(previous, instance=uuid4().hex)
            db.execute("UPDATE trial SET reaper=?, proposal=NULL, first=NULL, scan=NULL", (current.instance,))
            db.execute("DELETE FROM observations")
            return current

    def record(self, worker, epoch, attempt, kit_digest, receipt):
        # This pins the collector's observation, including withheld delivery. It never certifies playback.
        with self._transaction() as (db, s):
            self._owner(s, worker, epoch)
            require(not s.done and not s.pending and s.receipt is None and attempt == self.trial.attempt and
                    kit_digest == self.trial.kit_digest and valid_receipt_digest(receipt), "receipt")
            db.execute("UPDATE trial SET receipt=?", (receipt,))

    def propose(self, worker, epoch):
        with self._transaction() as (db, s):
            self._owner(s, worker, epoch)
            require(s.pending is None, "lookup-only")
            # A cancelled proposal can have exactly the same owner, generation and target as its replacement.
            serial = s.serial if s.proposal else s.serial + 1
            order = self.trial.order(worker, epoch, s.done, serial)
            db.execute("UPDATE trial SET proposal=?, serial=?", (order.operation, serial))
            return order

    def _validate(self, s, executor, order):
        require(executor == s.reaper, "not-reaper")
        require(type(order) is Order and type(order.worker) is Worker and type(order.target) is Asset, "wrong-order")
        self._owner(s, order.worker, order.epoch)
        require(order == self.trial.order(order.worker, order.epoch, s.done, order.serial), "wrong-order")

    def _proposal(self, s, executor, order):
        self._validate(s, executor, order)
        require(s.pending is None, "lookup-only")
        require(s.proposal == order.operation, "not-proposed")

    def _matches_inventory(self, provider, done, request) -> bool | None:
        try:
            inventory = provider.inventory(request)
        except TRANSPORT_LOSS:
            # A live sender must clear its unsent intent before exposing a retryable read failure.
            return None
        except (OSError, TypeError, ValueError):
            return False
        return (type(inventory) is Inventory and inventory.request == request
                and self.trial.matches(inventory, done))

    def verify_delivery(self, message):
        # A proposal or a pending row alone cannot prove the final send check passed.
        require(type(message) is Delivery and type(message.order) is Order, "delivery")
        try:
            with closing(self._open(readonly=True)) as db, db:
                # The sender may still hold its write lock. Only the committed reservation counts.
                db.execute("BEGIN")
                s = self._read(db)
                require(message.order.matches(s.pending), "delivery")
                row = db.execute("SELECT delivery FROM operations WHERE position=? AND confirmed IS NULL",
                                 (s.done,)).fetchone()
                require(row and row["delivery"] == message.pin(), "delivery")
                return s.done, s.pending
        except (OSError, sqlite3.Error) as exc:
            raise Hold("delivery-ledger") from exc

    def execute(self, executor, order, provider):
        before = self.state()
        self._proposal(before, executor, order)
        ready = self._matches_inventory(provider, before.done, uuid4().hex)
        message = Delivery(order, uuid4().bytes)
        # Persist uncertainty first. A crash here cannot make a second submitter eligible.
        with self._transaction() as (db, s):
            self._proposal(s, executor, order)
            db.execute("UPDATE trial SET proposal=NULL, pending=?", (order.operation if ready else None,))
            if ready:
                db.execute("INSERT INTO operations (position, operation, epoch, serial, reserved, delivery) "
                           "VALUES (?, ?, ?, ?, ?, ?)",
                           (s.done, order.operation, order.epoch, order.serial, s.now, message.pin()))
        require_inventory(ready, "inventory")
        # Waiting for a slow read must not block a heartbeat or takeover. Only the send is serialized.
        ready = self._matches_inventory(provider, before.done, uuid4().hex)
        refused = None
        with self._transaction() as (db, s):
            require(s.pending == order, "wrong-intent")
            try:
                self._validate(s, executor, order)
                require_inventory(ready, "inventory")
            except Hold as exc:
                # Only this live invocation can prove no send. A restart must leave the intent intact.
                db.execute("DELETE FROM operations WHERE operation=? AND confirmed IS NULL", (order.operation,))
                db.execute("UPDATE trial SET pending=NULL")
                refused = exc
            else:
                receive = provider.delete(message)
        if refused:
            raise refused
        if receive is not None:
            receive()
        self.reconcile(executor, provider)

    def reconcile(self, executor, provider):
        with self._transaction(write=False) as (db, before):
            require(executor == before.reaper and before.pending is not None, "no-pending")
            expected = db.execute("SELECT delivery FROM operations WHERE position=? AND confirmed IS NULL",
                                  (before.done,)).fetchone()["delivery"]
            require(type(expected) is bytes and len(expected) == 32 and expected != bytes(32), "unresolved")
        try:
            receipt = provider.lookup(before.pending.operation)
        except TRANSPORT_LOSS as exc:
            raise ReadUnavailable("unresolved") from exc
        if receipt is None:
            raise ReadUnavailable("unresolved")
        # A later timeout must not turn a conflicting receipt into a retryable lookup.
        require(type(receipt) is Confirmation and type(receipt.order) is Order and
                receipt.order.matches(before.pending) and type(receipt.pin) is bytes and receipt.pin == expected,
                "unresolved")
        require_inventory(self._matches_inventory(provider, before.done + 1, uuid4().hex), "unresolved")
        with self._transaction() as (db, s):
            require(executor == s.reaper and s.pending == before.pending, "no-pending")
            # The reservation can change while the inventory and operation history are in flight.
            changed = db.execute("UPDATE operations SET confirmed=?, confirmation=? "
                                 "WHERE position=? AND confirmed IS NULL AND delivery=?",
                                 (s.now, receipt.pin, s.done, receipt.pin))
            require(changed.rowcount == 1, "unresolved")
            db.execute("UPDATE trial SET done=done+1, pending=NULL")

    @staticmethod
    def _scan_epoch(state, expected):
        require(type(expected) is int, "stale-scan")
        # Only a monitor handoff with no competing reader permits starting the pair over.
        if expected == 1 and state.epoch == 2 and state.scan is None and state.first is None:
            raise ReadUnavailable("stale-scan")
        require(state.epoch == expected, "stale-scan")

    def observe(self, executor, provider, *, expected_epoch=None):
        request = uuid4().hex
        # A killed reader cannot roll back the invalidation and reuse an earlier empty result.
        with self._transaction() as (db, before):
            require(executor == before.reaper and before.submitted is not None and before.closed is None, "not-open")
            require(before.done == len(self.trial.targets) and before.pending is None, "incomplete-scan")
            if expected_epoch is not None:
                self._scan_epoch(before, expected_epoch)
            db.execute("UPDATE trial SET first=NULL, scan=?", (request,))
            db.execute("DELETE FROM observations")
        clear = self._matches_inventory(provider, before.done, request)
        with self._transaction() as (db, s):
            require(executor == s.reaper, "stale-scan")
            if s.epoch != before.epoch:
                require(clear is not False, "incomplete-scan")
                self._scan_epoch(s, before.epoch)
            require(s.scan == request, "stale-scan")
            db.execute("UPDATE trial SET scan=NULL")
            if clear:
                # A slow reply must not turn two closely spaced requests into a valid observation gap.
                observations = before.observations
                if before.first is None or before.now - before.first >= EMPTY_MS:
                    observations += (Observation(request, before.now, s.now),)
                db.executemany("INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?)",
                               ((i, o.request, s.epoch, executor.instance, o.issued, o.received)
                                for i, o in enumerate(observations, start=1)))
                db.execute("UPDATE trial SET first=?, closed=?",
                           (observations[0].received, s.now if len(observations) == 2 else None))
                if len(observations) == 2:
                    return "late" if s.now >= self.trial.deadline else "closed"
                return "waiting"
        require_inventory(clear, "incomplete-scan")
