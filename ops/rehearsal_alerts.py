"""C06 loopback-only delivery for a single synthetic reservation, independent of Web and SilverHamu."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import http.client
import json
from pathlib import Path
import re
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
from uuid import UUID


RESOURCE_KINDS = frozenset(("Vm", "Disk", "NetworkInterface", "Address", "Snapshot", "Unknown"))
WARNINGS = frozenset(("cleanup-failed", "resources-present", "invalid-input", "inventory-stale", "monitor-unreachable",
                      "monitor-stopped", "deadline", "deadline-unavailable"))
SCOPE = ("attempt", "run", "region", "provider")
# A loopback packet can outrun the clock difference between Windows and the Web container.
# Delay delivery of fresh samples, never adjust evidence timestamps or retry a rejected closure.
CLOCK_MARGIN_SECONDS = 0.05


class Undelivered(RuntimeError):
    pass


class RequestRejected(ValueError):
    def __init__(self, status):
        super().__init__("Monitor request rejected")
        self.status = status


def pinned_post(dest, path, data, key=None, *, challenge=False):
    if path in ("/api/projects/recovery-progress", "/api/projects/recovery-alerts") or (
            path == "/api/projects/recovery-ready" and "observation" in data):
        time.sleep(CLOCK_MARGIN_SECONDS)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    connection = http.client.HTTPSConnection("127.0.0.1", dest["port"], context=context, timeout=4)
    try:
        connection.connect()
        pin = hashlib.sha256(connection.sock.getpeercert(binary_form=True)).hexdigest()
        if pin != dest["pin"].lower():
            raise ValueError("Unexpected server certificate")
        headers = {"Authorization": "Bearer " + dest["token"], "Content-Type": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        connection.request("POST", path, json.dumps(data), headers)
        response = connection.getresponse()
        if key and 200 <= response.status < 300:
            return
        if response.status == 200 and path == "/api/projects/recovery-deadline":
            return json.load(response)
        if response.status == 200 and path == "/api/projects/recovery-ready":
            reply = json.load(response)
            if challenge:
                time.sleep(CLOCK_MARGIN_SECONDS)
            return reply if challenge else reply["reason"]
        if response.status != 204 or challenge:
            raise RequestRejected(response.status)
    finally:
        connection.close()


def identity(config, hook):
    scope = {k: config[k] for k in SCOPE}
    for field in ("attempt", "run"):
        if str(UUID(scope[field])) != scope[field] or not UUID(scope[field]).int:
            raise ValueError("Invalid rehearsal identifier")
    if scope["provider"] not in ("aws", "azure", "gcp") or not re.fullmatch("[a-z0-9-]{1,40}", scope["region"]):
        raise ValueError("Invalid rehearsal scope")
    for dest in (config, hook):
        if (type(dest["port"]) is not int or not 0 < dest["port"] <= 65535 or
                not re.fullmatch("[a-fA-F0-9]{64}", dest["pin"]) or
                not re.fullmatch("[!-~]{32,256}", dest["token"])):
            raise ValueError("Invalid loopback route")
    if (hook["token"] == config["token"] or hook["port"] == config["port"] or
            hook["pin"].lower() == config["pin"].lower()):
        raise ValueError("Independent routes required")
    return json.dumps([scope, config["pin"].lower(), hook["pin"].lower()], sort_keys=True)


@contextmanager
def transaction(path):
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def initialize(path, binding):
    with transaction(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS trial(binding TEXT PRIMARY KEY, started REAL, last REAL, closed INTEGER DEFAULT 0)")
        db.execute("""CREATE TABLE IF NOT EXISTS alarm(
                   reason TEXT PRIMARY KEY, initial TEXT, latest TEXT, admin INTEGER DEFAULT 0, hook INTEGER DEFAULT 0)""")
        db.execute("""CREATE TABLE IF NOT EXISTS schedule(
                   id INTEGER PRIMARY KEY CHECK(id=1), submitted REAL NOT NULL, deadline REAL NOT NULL)""")
        if not db.execute("SELECT 1 FROM trial").fetchone():
            db.execute("INSERT INTO trial(binding) VALUES(?)", (binding,))
        elif db.execute("SELECT binding FROM trial").fetchall() != [(binding,)]:
            raise ValueError("Wrong trial or destination")


def arm(path):
    with transaction(path) as db:
        now = time.time()
        if db.execute("UPDATE trial SET started=?,last=? WHERE started IS NULL", (now, now)).rowcount != 1:
            raise ValueError("This relay already guarded a submission")


def checked(body):
    reason = body["reason"]
    remaining = body["remaining"]
    if (reason not in WARNINGS or type(remaining) is not list or not 1 <= len(remaining) <= 6 or
            not all(isinstance(x,str) and x in RESOURCE_KINDS for x in remaining) or
            reason=="resources-present" and all(x=="Unknown" for x in remaining) or
            type(body["elapsedSeconds"]) is not int or
            not 0 <= body["elapsedSeconds"] <= 2147483647 or
            datetime.fromisoformat(body["at"]).tzinfo is None):
        raise ValueError("Invalid warning")
    # No raw scan, credentials, arbitrary identifiers or completion proof may travel via the outbox.
    return {k: body[k] for k in ("at", "reason", "elapsedSeconds", "remaining")}


def enqueue(db, body):
    value = json.dumps(checked(body))
    # The webhook gets one stable payload. Web must also invalidate empty scans after a later occurrence.
    db.execute("""INSERT INTO alarm(reason,initial,latest) VALUES(?,?,?)
                  ON CONFLICT(reason) DO UPDATE SET latest=excluded.latest,admin=0
                  WHERE json_extract(excluded.latest,'$.at') > json_extract(alarm.latest,'$.at')""",
               (body["reason"], value, value))


def warn(path, body):
    with transaction(path) as db:
        if not db.execute("SELECT 1 FROM trial WHERE started IS NOT NULL AND closed=0").fetchone():
            raise ValueError("Inactive trial")
        enqueue(db, body)
        db.execute("UPDATE trial SET last=?", (time.time(),))


def needs_schedule(db):
    return db.execute("""SELECT 1 FROM trial WHERE started IS NOT NULL AND closed=0
                         AND NOT EXISTS (SELECT 1 FROM schedule)""").fetchone() is not None


def load_schedule(config, path):
    # The initial quote and the local start time can both differ from the accepted dispatch.
    with transaction(path) as db:
        if not needs_schedule(db):
            return True
    try:
        reply = pinned_post(config, "/api/projects/recovery-deadline",
                            {k:config[k] for k in (*SCOPE, "refresh")})
        start, end = (datetime.fromisoformat(reply[k]) for k in ("submittedAt", "deadline"))
        if start.tzinfo is None or end.tzinfo is None or not 0 < (end-start).total_seconds() <= 1800:
            return False
        submitted, deadline = start.timestamp(), end.timestamp()
    except (KeyError, TypeError, OSError, OverflowError, http.client.HTTPException, ValueError):
        return False
    with transaction(path) as db:
        db.execute("""INSERT OR IGNORE INTO schedule SELECT 1,?,? FROM trial
                      WHERE started IS NOT NULL AND closed=0""", (submitted, deadline))
    return True


def check_deadline(db, now):
    active = db.execute("""SELECT started,submitted,deadline FROM trial LEFT JOIN schedule ON id=1
                           WHERE started IS NOT NULL AND closed=0""").fetchone()
    if not active:
        return
    started, submitted, deadline = active
    if deadline is None:
        if now-started < 15:
            return
        reason = "deadline-unavailable"
        submitted = started
    else:
        if now <= deadline:
            return
        reason = "deadline"
    if not db.execute("SELECT 1 FROM alarm WHERE reason=?", (reason,)).fetchone():
        enqueue(db, dict(reason=reason, at=datetime.fromtimestamp(now, timezone.utc).isoformat(),
                         remaining=["Unknown"], elapsedSeconds=max(0, int(now-submitted))))


def check_silence(db, disconnected=False):
    started, last, closed = db.execute("SELECT started,last,closed FROM trial").fetchone()
    if closed or started is None:
        return
    now = time.time()
    if disconnected or now - last >= 75:
        enqueue(db, dict(reason="monitor-stopped" if disconnected else "inventory-stale",
                         at=datetime.now(timezone.utc).isoformat(), remaining=["Unknown"],
                         elapsedSeconds=max(0, int(now-started))))
        db.execute("UPDATE trial SET last=?", (now,))


def forward(path, post, route, body):
    if route == "recovery-alerts" and body["reason"] != "closed":
        warn(path, body)
        return
    # Never let a new empty scan overtake a residual-resource warning. Never queue a release.
    until = time.monotonic() + 5
    while True:
        with transaction(path) as db:
            check_deadline(db, time.time())
            if not db.execute("SELECT 1 FROM alarm WHERE admin=0").fetchone():
                break
        if time.monotonic() >= until:
            raise Undelivered("Pending administrator warning")
        time.sleep(.1)
    try:
        post(route, body)
    except (OSError, http.client.HTTPException, ValueError):
        warn(path, dict(at=datetime.now(timezone.utc).isoformat(), reason="invalid-input",
                        remaining=["Unknown"], elapsedSeconds=body.get("elapsedSeconds", 0)))
        raise
    with transaction(path) as db:
        db.execute("UPDATE trial SET last=?,closed=?", (time.time(), route == "recovery-alerts"))


def deliver(config, path, hook, channel):
    scope = {k: config[k] for k in SCOPE}
    admin = channel == "admin"
    payload = "latest" if admin else "initial"
    with transaction(path) as db:
        rows = db.execute(f"SELECT reason,{payload} FROM alarm WHERE {channel}=0").fetchall()
    all_delivered = True
    for reason, raw in rows:
        body = checked(json.loads(raw))
        if reason != body["reason"]:
            raise ValueError("Mismatched reason")
        try:
            if admin:
                pinned_post(config, "/api/projects/recovery-alerts", {**scope, **body})
            else:
                key = UUID(scope["attempt"]).hex + "-" + reason
                pinned_post(hook, "/recovery", {**scope, **body}, key)
        except RequestRejected as exc:
            if not admin or exc.status != 409:
                return False
            # Restored Web can reject a pre-restore warning without rejecting later observations.
            all_delivered = False
            continue
        except (OSError, http.client.HTTPException, ValueError):
            return False
        with transaction(path) as db:
            db.execute(f"UPDATE alarm SET {channel}=1 WHERE reason=? AND {payload}=?", (reason, raw))
    return all_delivered


def serve(config, path, hook):
    binding = identity(config, hook)
    # A separate exclusive handle survives neither a crash nor a killed process.
    with closing(sqlite3.connect(path + ".lock", timeout=0)) as lock, ThreadPoolExecutor(3) as pool:
        lock.execute("BEGIN EXCLUSIVE")
        initialize(path, binding)
        print("ready", flush=True)
        stop = threading.Event()

        def listen():
            if sys.stdin.readline() != "stop\n":
                with transaction(path) as db:
                    check_silence(db, disconnected=True)
            stop.set()

        threading.Thread(target=listen, daemon=True).start()
        pending = {}
        retry = {"admin": 0, "hook": 0, "schedule": 0}
        while True:
            with transaction(path) as db:
                check_deadline(db, time.time())
                check_silence(db)
                need_schedule = needs_schedule(db)
            for channel in retry:
                if channel in pending and pending[channel].done():
                    if not pending.pop(channel).result():
                        retry[channel] = time.monotonic() + 2
                if channel not in pending and time.monotonic() >= retry[channel]:
                    if channel == "schedule":
                        if need_schedule:
                            pending[channel] = pool.submit(load_schedule, config, path)
                    else:
                        pending[channel] = pool.submit(deliver, config, path, hook, channel)
            if stop.is_set():
                for task in pending.values():
                    task.result()
                with transaction(path) as db:
                    return 3 if db.execute("SELECT 1 FROM alarm WHERE admin=0 OR hook=0").fetchone() else 0
            stop.wait(.2)


@contextmanager
def alert_relay(config, folder, hook):
    """The caller retains the private trial directory for resuming failed delivery."""
    identity(config, hook)
    path = str(Path(folder).resolve(strict=True) / "alarms.db")
    with subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve())],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        try:
            print(json.dumps([config, path, hook]), file=child.stdin, flush=True)
            if child.stdout.readline() != "ready\n":
                raise RuntimeError("Alert relay unavailable")
            yield dict(config, outbox=path)
        finally:
            if child.poll() is None:
                print("stop", file=child.stdin, flush=True)
                try:
                    child.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
        if child.returncode:
            raise Undelivered("Keep the trial outbox for retry")


if __name__ == "__main__":
    try:
        sys.exit(serve(*json.loads(sys.stdin.readline())))
    except Exception:
        sys.exit("Local alert delivery stopped")
