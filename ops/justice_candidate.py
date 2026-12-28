"""Build a credential-free candidate from reviewed pins and a fresh issue snapshot."""
import argparse
import json
import sys
from pathlib import Path
from uuid import UUID
from justice_ai import SUITES, fingerprint
from justice_stage import stage


def extend(previous, requested, snapshot, *, reserve_working=False):
    versions = {}
    numbers = set()
    for source in (previous, requested):
        for key, pair in source.items():
            if (str(UUID(key)) != key or type(pair) is not list or len(pair) != 2
                    or any(type(v) is not int or not 0 < v <= 2147483647 for v in pair)
                    or pair[0] not in SUITES
                    or (versions.get(key) != pair and (key in versions or pair[0] in numbers))):
                raise ValueError("Invalid or overlapping pin")
            if source is requested:
                matches = [row for row in snapshot if row['id'] == key or row['number'] == pair[0]]
                if len(matches) != 1:
                    raise ValueError("Missing or ambiguous issue")
                row = matches[0]
                advance = reserve_working and row['state'] == 'working'
                if (row['id'] != key or (not advance and row['state'] != 'review')
                        or any(type(row[k]) is not int or row[k] <= 0 for k in ('number','revision'))
                        or [row['number'], row['revision'] + int(advance)] != pair):
                    raise ValueError("Review version changed")
            versions[key] = pair
            numbers.add(pair[0])
    return versions


def prepare(live, target, requested, snapshot, *, reserve_working=False):
    if target.resolve().is_relative_to(live.resolve()):
        raise ValueError("Separate candidate directory required")
    config = live/'suite.json'
    original = config.read_bytes()
    old = json.loads(original)
    if not requested or fingerprint(live/'suite') != old['sha256']:
        raise ValueError("Check installed suite and requested pins")
    versions = extend(old['versions'], requested, snapshot, reserve_working=reserve_working)
    digest = stage(target)
    if config.read_bytes() != original or fingerprint(target/'suite') != digest:
        raise ValueError("Suite changed during staging")
    with (target/'suite.json').open('x', encoding='utf8') as output:
        json.dump(dict(versions=versions,sha256=digest), output, indent=2)
    return digest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('live', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('pins', type=Path)
    parser.add_argument('--reserve-working', action='store_true',
                        help='Also accept pins for exactly the next revision of a working issue.')
    args = parser.parse_args()
    print(prepare(args.live, args.target, json.loads(args.pins.read_bytes()), json.load(sys.stdin),
                  reserve_working=args.reserve_working))
