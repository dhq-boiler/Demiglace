"""Reconstruct one judicial decision from an offline, independently pinned export."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from work_usage import events, identifier, require, unique


def reconstruct(raw, digest, project, finding):
    require(hashlib.sha256(raw).hexdigest() == digest.lower())
    head = json.loads(raw, object_pairs_hook=unique)["head"]["digest"]
    history = list(events(raw, identifier(project), head))
    identifier(finding)
    decision, = [e for e in history if e["action"] == "court.decide" and e["target"] == finding]
    fields = re.fullmatch(
        r"(\S+) (合格|不合格|再審議|判定不能) \S+ issue=(\S+) v([1-9][0-9]*) session=(\S+) artifact=(none|[A-Fa-f0-9]{64})",
        decision["outcome"])
    require(fields)
    plan, status, issue, revision, session, artifact = fields.groups()
    actor = identifier(decision["actor"])
    identifier(plan)
    identifier(issue)
    identifier(session)
    earlier = history[:decision["sequence"]-1]
    assignment = next(e for e in reversed(earlier) if e["action"] == "governance.assign"
                      and e["target"] == issue and e["outcome"].split()[1] == "judge")
    require(assignment["outcome"].split()[2:4] == ["owner="+actor, "session="+session])
    issued, = [e for e in earlier if e["action"] == "client.issue" and e["target"] == session]
    require(issued["actor"] == actor and issued["sequence"] < assignment["sequence"])
    locked, = [e for e in earlier if e["action"] == "court.lock" and e["target"] == plan]
    require(locked["actor"] == actor)
    issue_event = next(e for e in reversed(earlier) if e["action"].startswith("issue.")
                       and e["target"] == issue and re.match(r"v[0-9]+ ", e["outcome"]))
    require(issue_event["outcome"].split()[0] == "v"+revision)
    controls = [e for e in history if e["action"] in ("automation.stop", "automation.resume")
                and e["target"] == project]
    timeline = [issued, assignment, locked, issue_event, decision, *controls]
    timeline.extend(e for e in history if e["action"] == "client.revoke" and e["target"] == session)
    timeline.sort(key=lambda e: e["sequence"])
    return dict(project=project, finding=finding, issue=issue, revision=int(revision),
                judge=actor, session=session, plan=plan, status=status,
                artifact=None if artifact == "none" else artifact, through=len(history),
                timeline=[{k:e[k] for k in ("sequence","at","actor","action","target")} for e in timeline])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--finding", required=True)
    args = parser.parse_args()
    try:
        report = reconstruct(args.audit.read_bytes(), args.sha256, args.project, args.finding)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, StopIteration, RecursionError):
        print('{"status":"indeterminate"}')
        raise SystemExit(2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
