"""Admission ledger for #50. A trial, its charge and the single execution slot commit together."""

import json
import re
import time
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from botocore.exceptions import ClientError

JST = timezone(timedelta(hours=9))
WINDOW = 1800
HOME = "control"
ID = r"[0-9a-f]{32}"
SHA = r"[0-9a-f]{64}"


class Refused(Exception):
    """Only stable, non-sensitive reason codes cross the worker boundary."""


class Contended(Refused):
    def __init__(self):
        super().__init__("changed")


def require(test, reason):
    if not test:
        raise Refused(reason)


def fields(row, *names):
    require(type(row) is dict and set(row) == set(names), "fields")


def number(value, low, high):
    require(type(value) is int and low <= value <= high, "range")
    return value


def identifier(value):
    require(type(value) is str and re.fullmatch(ID, value), "identifier")
    return value


def month(at):
    return datetime.fromtimestamp(at, JST).strftime("%Y-%m")


def canonical(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False)


def digest(obj):
    return sha256(canonical(obj).encode("ascii")).hexdigest()


class Dynamo:
    """One consistent snapshot per key. No retries after an ambiguous transaction response."""

    def __init__(self, client, table):
        self.db = client
        self.table = table

    def get(self, key):
        row = self.db.get_item(TableName=self.table, Key={"k": {"S": key}}, ConsistentRead=True).get("Item")
        if row is None:
            return {"version": 0}
        return dict(json.loads(row["body"]["S"]), version=int(row["v"]["N"]))

    def save(self, changes, checks=None):
        operations = []
        for rows, mode in ((changes, "Put"), (checks or {}, "ConditionCheck")):
            for k, row in rows.items():
                key = {"k": {"S": k}}
                args = {"TableName": self.table, "ConditionExpression": "attribute_not_exists(k)"}
                v = row["version"]
                if v:
                    args.update(
                        ConditionExpression="v = :expected",
                        ExpressionAttributeValues={":expected": {"N": str(v)}},
                    )
                if mode == "Put":
                    body = canonical({n: x for n, x in row.items() if n != "version"})
                    args["Item"] = dict(key, v={"N": str(v + 1)}, body={"S": body})
                else:
                    args["Key"] = key
                operations.append({mode: args})
        try:
            self.db.transact_write_items(TransactItems=operations)
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "TransactionCanceledException":
                raise Contended() from None
            raise


def active(store, home, now):
    auth = home.get("grant")
    require(auth and not home.get("revoked"), "not-authorized")
    # Only the owner can write either row. The slot and counters are shared with the runtime.
    require(
        store.get("grant/" + identifier(auth["id"])).get("terms") == auth
        and not store.get("revoked/" + auth["id"])["version"],
        "authority-changed",
    )
    require(auth["start"] <= now < auth["end"] and month(now) == home["month"], "period")
    require(auth["asOf"] <= now < auth["through"], "stale-budget")
    return auth


def check_rehearsal(store, home, request, now):
    scope = request["recoveryDrill"]
    fields(scope, "job", "rehearsal", "receipt")
    job = identifier(scope["job"])
    prior = identifier(scope["rehearsal"])
    require(
        request["mode"] == "wpf" and request["count"] == 1 and request["perAttempt"] == request["budget"]
        and len({request["id"], job, prior}) == 3 and not store.get("trial/" + job)["version"],
        "drill-scope",
    )
    # A previous release or an earlier window must not qualify a newly installed controller.
    previous = home.get("grant", {})
    dry = store.get("trial/" + prior)
    require(
        previous.get("mode") == "rehearsal" and dry.get("grant") == previous["id"]
        and dry.get("job") == prior and dry.get("release") == request["release"] == previous["release"]
        and dry.get("number") == home["used"] and dry.get("mode") == "rehearsal"
        and dry.get("phase") == "closed" and dry.get("dry") is True and dry.get("verdict") == "dry-run"
        and not any(dry.get(k) for k in ("sent", "ids", "hold", "resolvedHold", "cancelled", "fault", "recovery"))
        and isinstance(scope["receipt"], str) and re.fullmatch(SHA, scope["receipt"])
        and dry.get("proof", {}).get("receipt") == scope["receipt"],
        "drill-rehearsal",
    )
    zeros = dry.get("zeros")
    require(
        type(zeros) is list and len(zeros) == 2 and all(type(n) is int for n in zeros)
        and dry["start"] <= zeros[0] <= zeros[1] - 30
        and zeros[1] <= dry.get("deleted", 0) <= dry["finished"] <= min(now, request["start"])
        and dry["finished"] < dry["deadline"] == dry["start"] + WINDOW,
        "drill-cleanup",
    )


def grant(store, pin, request, now):
    optional = ("recoveryDrill",) if "recoveryDrill" in request else ()
    fields(
        request,
        "action",
        "id",
        "release",
        "start",
        "end",
        "count",
        "budget",
        "perAttempt",
        "asOf",
        "through",
        "otherYen",
        "reservedExclusively",
        "mode",
        *optional,
    )
    key = identifier(request["id"])
    require(request["action"] == "grant" and request["release"] == pin, "release")
    require(request["mode"] in ("rehearsal", "wpf"), "mode")
    require(request["reservedExclusively"] is True, "other-trials")
    number(request["asOf"], now - 899, now)
    start = number(request["start"], now - 899, now + 31 * 86400)
    end = number(request["end"], max(start, now) + WINDOW, now + 32 * 86400)
    number(request["through"], end, now + 32 * 86400)
    require(month(request["asOf"]) == month(now) == month(start) == month(end), "month")
    number(request["count"], 1, 3000)
    limit = number(request["budget"], 1, 3000)
    number(request["perAttempt"], 1, min(500, limit))
    other = number(request["otherYen"], 0, 3000)
    home = store.get(HOME)
    require(not home.get("busy"), "busy")
    require(not home.get("grant") or home.get("revoked") or now >= home["grant"]["end"], "active-grant")
    if "recoveryDrill" in request:
        check_rehearsal(store, home, request, now)
    # A new approval cannot erase unsettled trials or a previously reserved external ceiling.
    spent = 0
    if home.get("month") == month(now):
        spent = home["committed"]
        other = max(home["other"], other)
    require(other + spent + limit <= 3000, "month-budget")
    home.update(
        month=month(now), other=other, committed=spent, grant=request, revoked=False, used=0, held=0, busy=""
    )
    store.save({HOME: home, "grant/" + key: {"version": 0, "terms": request, "registered": now}})
    return {"grant": key, "month": home["month"], "reserved": limit, "previous": other + spent}


def revoke(store, key, now):
    home = store.get(HOME)
    require(home.get("grant", {}).get("id") == identifier(key), "wrong-grant")
    if not home.get("revoked"):
        home["revoked"] = True
        store.save({HOME: home, "revoked/" + key: {"version": 0, "at": now}})
    return {"revoked": key, "busy": home["busy"]}


class Trial:
    def __init__(self, store, job, pin, clock=lambda: int(time.time())):
        self.store = store
        self.job = identifier(job)
        self.key = "trial/" + job
        self.pin = pin
        self.now = clock

    def book(self, grant_id, *, drill=False):
        grant_id = identifier(grant_id)
        old = self.store.get(self.key)
        if old["version"]:
            require(old["grant"] == grant_id and old["release"] == self.pin, "replayed-id")
            require(old.get("recoveryDrill", False) is drill, "drill-scope")
            return old
        home = self.store.get(HOME)
        now = self.now()
        auth = active(self.store, home, now)
        require(auth["id"] == grant_id and auth["release"] == self.pin, "wrong-grant")
        require(("recoveryDrill" in auth) is drill, "drill-scope")
        if drill:
            require(auth["recoveryDrill"]["job"] == self.job and not home["used"], "drill-scope")
        require(not home["busy"], "busy")
        require(now + WINDOW <= auth["end"], "insufficient-time")
        require(home["used"] < auth["count"], "count")
        amount = auth["perAttempt"]
        require(home["held"] + amount <= auth["budget"], "grant-budget")
        require(home["other"] + home["committed"] + amount <= 3000, "month-budget")
        home.update(
            busy=self.job,
            held=home["held"] + amount,
            used=home["used"] + 1,
            committed=home["committed"] + amount,
        )
        row = {
            "version": 0,
            "job": self.job,
            "grant": grant_id,
            "mode": auth["mode"],
            "release": self.pin,
            "phase": "booked",
            "start": now,
            "deadline": now + WINDOW,
            "charge": amount,
            "number": home["used"],
            "monthTotal": home["committed"] + home["other"],
            "trail": [["booked", now]],
        }
        if drill:
            row["recoveryDrill"] = True
        self.store.save({HOME: home, self.key: row})
        return self.read()

    def read(self):
        row = self.store.get(self.key)
        require(row.get("job") == self.job and row.get("release") == self.pin, "unknown-job")
        return row

    def permitted(self, row):
        home = self.store.get(HOME)
        now = self.now()
        auth = active(self.store, home, now)
        require(
            auth["id"] == row["grant"]
            and auth["release"] == self.pin
            and home["busy"] == row["job"]
            and not row.get("cancelled"),
            "stopped",
        )
        require(row["start"] <= now < row["deadline"], "expired")
        if "recoveryDrill" in auth or "recoveryDrill" in row:
            require(
                row.get("recoveryDrill") is True and auth.get("recoveryDrill", {}).get("job") == row["job"] == self.job
                and row["mode"] == auth["mode"] == "wpf" and row["number"] == auth["count"] == 1,
                "drill-scope",
            )
        return home

    def update(self, row, *, protect=False, **values):
        checks = {HOME: self.permitted(row)} if protect else {}
        if "phase" in values and row["phase"] != values["phase"]:
            values["trail"] = row["trail"] + [[values["phase"], self.now()]]
        self.store.save({self.key: dict(row, **values)}, checks)
        return self.read()

    def stop(self):
        row = self.read()
        if not row.get("cancelled") and not row.get("finished"):
            return self.update(row, cancelled=self.now())
        return row

    def finish(self, row, status):
        home = self.store.get(HOME)
        require(home["busy"] == self.job, "wrong-slot")
        require(not row.get("create") or row.get("deleted"), "unresolved-stack")
        require(not row.get("sent") or row.get("zeros"), "unresolved-vm")
        now = self.now()
        row = dict(row, phase="closed", finished=now, verdict=status, trail=row["trail"] + [["closed", now]])
        if row.get("hold"):
            row["resolvedHold"] = row.pop("hold")
        home["busy"] = ""
        self.store.save({HOME: home, self.key: row})
        return self.read()
