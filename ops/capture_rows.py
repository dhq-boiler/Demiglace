"""Use only for the local, disposable SQLite fixture created by a fixed review suite."""
import json
import os
from pathlib import Path

FIELDS = {
    "number": int, "revision": int, "attempt": int, "count": int, "position": int,
    "active": {"true","false"}, "stored": {"true","false"},
    "state": {"open","working","review","done","queued","synced","cancelled"},
    "type": {"task","bug","feature","request"}, "result": {"pass","fail","inconclusive"}
}


def scalar(name, value):
    domain = FIELDS[name]
    if domain is int:
        if type(value) is not int or not 0 <= value <= 999999:
            raise ValueError("Unexpected number")
        return str(value)
    if value not in domain:
        raise ValueError("Unexpected status")
    return value


def compare(db, table, where, value, expected, columns):
    if (table not in ("issues","records","checks","attempts") or where not in FIELDS or
            not 1 <= len(columns) <= 6 or len(set(columns)) != len(columns) or
            any(c not in FIELDS for c in columns) or type(expected) is not int or not 0 <= expected <= 999999):
        raise ValueError("Only predefined comparisons are supported")
    if db.execute("PRAGMA database_list").fetchall()!=[(0,"main","")]:
        raise ValueError("Use a private in-memory sample")
    match = scalar(where, value)
    condition = f' FROM "{table}" WHERE "{where}" = ?'
    count = db.execute("SELECT COUNT(*)"+condition, (value,)).fetchone()[0]
    projection = ",".join('"'+name+'"' for name in columns)
    result = db.execute("SELECT "+projection+condition+" ORDER BY rowid LIMIT 10", (value,))
    rows = [[scalar(name,v) for name,v in zip(columns,row)] for row in result]
    if len(rows)!=min(10,count) or count>999999:
        raise ValueError("Inconsistent sample")
    return dict(table=table,where=where,equalsValue=match,expected=expected,actual=count,columns=columns,rows=rows)


def submit(items):
    if "DG_CAPTURE_OUTPUT" in os.environ:
        data=json.dumps(items,ensure_ascii=False,separators=(",",":")).encode()
        if len(data)>540000:
            raise ValueError("Capture too large")
        with Path(os.environ["DG_CAPTURE_OUTPUT"]).open("xb") as stream:
            stream.write(data)
