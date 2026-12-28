"""Compare a complete Demiglace audit export with normalized work usage."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from uuid import UUID


def require(condition):
    if not condition:
        raise ValueError("invalid evidence")


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def identifier(value):
    require(isinstance(value, str) and str(UUID(value)) == value and UUID(value).int)
    return value


def count(value):
    require(type(value) is int and 0 <= value < 2147483647)
    return value


def events(raw, project, head):
    text = raw.decode("utf-8")
    decoder = json.JSONDecoder(object_pairs_hook=unique)
    audit = decoder.decode(text)
    require(audit["schema"] == "demiglace.audit.v1" and audit["project"] == project)
    rows = audit["rows"]
    require(isinstance(rows, list) and count(audit["head"]["sequence"]) == len(rows))
    require(re.fullmatch("[A-F0-9]{64}", head) and audit["head"]["digest"] == head)
    # Re-encoding would change System.Text.Json escaping and thus the event digest.
    starts = list(re.finditer(r'"entry":(?=\{)', text))
    require(len(starts) == len(rows))
    previous = ""
    for sequence, (row, match) in enumerate(zip(reversed(rows), reversed(starts)), 1):
        entry, end = decoder.raw_decode(text, match.end())
        digest = hashlib.sha256(text[match.end():end].encode()).hexdigest().upper()
        require(entry == row["entry"] and digest == row["digest"])
        require(count(entry["sequence"]) == sequence and entry["previous"] == previous)
        require(entry["project"] == project)
        previous = digest
        yield entry
    require(previous == head)


def reported(entries):
    totals, usage = {}, {}
    for e in entries:
        action = e["action"]
        if not action.startswith("work.") or action == "work.limits":
            continue
        order = identifier(e["target"])
        issue, version, state, done, calls, tokens, yen = e["outcome"].split()
        identifier(issue)
        require(re.fullmatch(r"v[1-9][0-9]*", version))
        calls, tokens, yen = (count(int(n)) for n in (calls, tokens, yen))
        old_issue, rev, c, t, y = totals.get(order, (issue, 0, 0, 0, 0))
        require(issue == old_issue and version == f"v{rev+1}")
        require((action == "work.plan") == (rev == 0))
        if action in ("work.progress", "work.submit", "work.fail", "work.stop"):
            require(rev and calls == c+1 and tokens >= t and yen >= y)
            usage[order, calls] = (tokens-t, yen-y)
        else:
            require(action in ("work.plan", "work.claim", "work.cancel", "work.stopped", "work.interrupt"))
            require((calls, tokens, yen) == (c, t, y))
        totals[order] = issue, rev+1, calls, tokens, yen
    return usage


def compare(raw, statement, head):
    data = json.loads(statement, object_pairs_hook=unique)
    require(set(data) == {"project", "usage"} and isinstance(data["usage"], list))
    project = identifier(data["project"])
    claimed = reported(events(raw, project, head))
    actual = {}
    for row in data["usage"]:
        require(set(row) == {"order", "call", "tokens", "yen"})
        key = identifier(row["order"]), count(row["call"])
        require(key[1] and key not in actual)
        actual[key] = count(row["tokens"]), count(row["yen"])
    require(claimed or actual)
    differences = []
    for key in sorted(claimed.keys() | actual.keys()):
        if actual.get(key) != claimed.get(key):
            differences.append(dict(order=key[0], call=key[1], reported=claimed.get(key), provider=actual.get(key)))
    return dict(status="mismatch" if differences else "match", project=project,
                reportedCalls=len(claimed), providerCalls=len(actual), differences=differences)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("audit", type=Path)
    cli.add_argument("statement", type=Path)
    cli.add_argument("--head", required=True, help="independently retained journal head digest")
    args = cli.parse_args()
    try:
        result = compare(args.audit.read_bytes(), args.statement.read_bytes(), args.head)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
        print('{"status":"indeterminate"}')
        raise SystemExit(2)
    print(json.dumps(result))
    raise SystemExit(int(result["status"] != "match"))
