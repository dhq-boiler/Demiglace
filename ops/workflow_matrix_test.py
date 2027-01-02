"""Test #206 and #207 with synthetic users and projects in isolated Compose."""

import argparse
import json
import os
from pathlib import Path
import ssl
import subprocess
from uuid import uuid4

from access_test import project_api


ROOT = Path(__file__).resolve().parents[1]


def exercise(call, key, owner):
    def project(name):
        return "/" + call(owner, "", "POST", {"name": name})["id"]

    def invite(base, name, token):
        revision = call(owner, base + "/members")["revision"]
        call(owner, base + "/members/" + name, "PUT",
             dict(revision=revision, roles=["read", "write"], sensitive=[]), 204)
        call(token, base + "/accept?revision=" + str(revision + 1), "POST", expect=204)
        return call(token, base + "/issues")["viewer"]

    base = project("合成のワークフロー")
    foreign = project("合成の別案件")
    owner_id = call(owner, base + "/issues")["viewer"]
    writer = key("matrix_writer")
    writer_id = invite(base, "matrix_writer", writer)
    foreign_id = invite(foreign, "matrix_foreign", key("matrix_foreign"))
    flow_path = base + "/issue-flow"
    policy_path = base + "/assignee-flow"
    issue_path = base + "/issues"
    initial_flow = call(owner, flow_path)
    foreign_flow = call(owner, foreign + "/issue-flow")
    foreign_policy = call(owner, foreign + "/assignee-flow")["current"]

    def policy():
        return call(owner, policy_path)["current"]

    def move(kind, source, target, state="open", next_state="working"):
        return {"type": kind, "state": state, "from": source, "nextState": next_state, "to": target}

    def create(kind, assignee=None, *, handoff_revision=None, path=issue_path):
        body = dict(fields=dict(title="合成の担当検証", type=kind, assignee=assignee))
        if handoff_revision is not None:
            body["handoffRevision"] = handoff_revision
        return call(owner, path, "POST", body)

    def start(issue, *, handoff_revision=None, path=issue_path, flow_revision=initial_flow["revision"],
              expect=200):
        body = dict(action="start", revision=issue["revision"], flowRevision=flow_revision)
        if handoff_revision is not None:
            body["handoffRevision"] = handoff_revision
        return call(owner, path + "/" + issue["id"] + "/transition", "POST", body, expect)

    assert type(initial_flow["orderRevision"]) is int
    assert [node["id"] for node in initial_flow["nodes"]] == ["open", "working", "review", "done"]
    assert policy()["moves"] == []
    before_moves = create("task", owner_id)
    started = start(before_moves)
    assert (started["state"], started["fields"]["assignee"]) == ("working", owner_id)

    edges = [
        {"type": "feature", "state": "open", "from": "", "to": owner_id},
        {"type": "feature", "state": "open", "from": owner_id, "to": writer_id},
    ]
    legacy_edit = dict(policy(), edges=edges)
    del legacy_edit["moves"]
    legacy = call(owner, policy_path, "PUT", legacy_edit)["current"]
    assert legacy["edges"] == edges and legacy["moves"] == []

    targets = dict(bug=owner_id, feature=writer_id, improvement=owner_id, task=writer_id)
    moves = [move(kind, "", target) for kind, target in targets.items()]
    moves.append(move("feature", writer_id, owner_id))
    draft = dict(legacy, moves=moves)
    assert policy() == legacy
    malformed = [
        ([moves[0], dict(moves[0], to=writer_id)], 400),
        ([move("task", "", writer_id, next_state="review")], 400),
        ([move("task", "", writer_id, state="review", next_state="done")], 400),
        ([move("task", "", foreign_id)], 422),
    ]
    for rows, status in malformed:
        call(owner, policy_path, "PUT", dict(draft, moves=rows), status)
        assert policy() == legacy

    call(writer, policy_path, "PUT", draft, 403)
    assert policy() == legacy
    saved = call(owner, policy_path, "PUT", draft)["current"]
    assert saved["revision"] == legacy["revision"] + 1
    assert saved["edges"] == edges
    assert sorted(saved["moves"], key=lambda row: (row["type"], row["from"])) == sorted(
        moves, key=lambda row: (row["type"], row["from"]))
    call(owner, policy_path, "PUT", dict(draft, moves=[]), 409)
    assert policy() == saved

    legacy_edit = dict(saved)
    del legacy_edit["moves"]
    current = call(owner, policy_path, "PUT", legacy_edit)["current"]
    assert current["edges"] == edges and current["moves"] == saved["moves"]
    revision = current["revision"]
    assert revision == saved["revision"] + 1
    print("PASS G3/G5 draft isolation, validation, stale saves and legacy PUT without moves")

    for kind, target in targets.items():
        issue = create(kind, handoff_revision=revision)
        assert issue["state"] == "open" and not issue["fields"].get("assignee"), kind
        started = start(issue, handoff_revision=revision)
        assert started["state"] == "working" and started["fields"]["assignee"] == target, kind
        assert started["revision"] == issue["revision"] + 1, kind

    manual = create("feature", owner_id, handoff_revision=revision)
    unaffected = start(manual, handoff_revision=revision)
    assert (unaffected["state"], unaffected["fields"]["assignee"]) == ("working", owner_id)
    manual = create("feature", owner_id, handoff_revision=revision)
    manual_path = issue_path + "/" + manual["id"]
    changed = call(owner, manual_path, "PUT", dict(revision=manual["revision"], handoffRevision=revision,
                   fields=dict(manual["fields"], assignee=writer_id)))
    assert (changed["state"], changed["fields"]["assignee"]) == ("open", writer_id)
    call(owner, manual_path, "PUT", dict(revision=changed["revision"], handoffRevision=revision,
         fields=dict(changed["fields"], assignee=owner_id)), 422)
    before_start = call(owner, manual_path)["item"]
    start(changed, handoff_revision=saved["revision"], expect=409)
    assert call(owner, manual_path)["item"] == before_start
    transferred = start(changed, handoff_revision=revision)
    assert (transferred["state"], transferred["fields"]["assignee"]) == ("working", owner_id)
    assert transferred["revision"] == changed["revision"] + 1
    transferred_detail = call(owner, manual_path)["item"]
    assert (transferred_detail["state"], transferred_detail["fields"]["assignee"]) == ("working", owner_id)
    print("PASS G1/G2 all issue types, independent same-state edits and transitions, unmatched and stale requests")

    nodes = initial_flow["nodes"]
    reordered_nodes = [nodes[0], nodes[2], nodes[1], nodes[3]]
    order_edit = dict(initial_flow, nodes=reordered_nodes)
    call(writer, flow_path, "PUT", order_edit, 403)
    assert call(owner, flow_path) == initial_flow
    call(owner, flow_path, "PUT", order_edit)
    reordered = call(owner, flow_path)
    assert reordered == dict(order_edit, orderRevision=initial_flow["orderRevision"] + 1)
    call(owner, flow_path, "PUT", initial_flow, 409)
    assert call(owner, flow_path) == reordered
    assert policy() == current and not call(owner, policy_path)["stale"]
    after_order = start(create("task", handoff_revision=revision), handoff_revision=revision)
    assert (after_order["state"], after_order["fields"]["assignee"]) == ("working", writer_id)
    assert call(owner, foreign + "/issue-flow") == foreign_flow
    assert call(owner, foreign + "/assignee-flow")["current"] == foreign_policy
    foreign_issues = foreign + "/issues"
    issue = create("task", path=foreign_issues)
    result = start(issue, path=foreign_issues, flow_revision=foreign_flow["revision"])
    assert result["state"] == "working" and not result["fields"].get("assignee")
    print("PASS G3/G4/G5 order-only revision, stale order, writer denial, project isolation and unchanged transition compatibility")

    extra = project("合成のAI引継ぎ")
    path = extra + "/issues"
    uid = call(owner, path)["viewer"]
    call(owner, extra + "/issue-agents", "PUT", dict(revision=0, owner=uid, name="relay", permissions=["handoff"]))
    call(owner, extra + "/assignee-flow", "PUT", dict(revision=0, flowRevision=0, directory=1, edges=[],
         moves=[move("task", "", "ai:" + uid + ":relay")]))
    assigned = start(create("task", path=path), path=path, handoff_revision=1)
    assert (assigned["fields"]["assignee"], assigned["fields"]["agentName"]) == (uid, "relay")
    pending = create("task", path=path)
    call(owner, extra + "/issue-agents", "PUT", dict(revision=1, owner=uid, name="other", permissions=["handoff"]))
    start(pending, path=path, handoff_revision=1, expect=409)
    assert call(owner, path + "/" + pending["id"])["item"]["state"] == "open"
    print("PASS G2/G4 AI transfer and stale directory stop before state change")

    def persisted():
        assert policy() == current
        assert call(owner, flow_path) == reordered
        assert call(owner, manual_path)["item"] == transferred_detail
        print("PASS G5 configuration, display order and assigned issue survive restart")

    return persisted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ui", action="store_true", help="run the browser test with a separate synthetic project")
    args = parser.parse_args()
    compose_project = "dgworkflowmatrix" + uuid4().hex
    env = dict(os.environ, DEMIGLACE_PORT="0")

    def compose(*command, failure=False):
        result = subprocess.run(["docker", "compose", "-p", compose_project, *command],
                                cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True)
        assert (result.returncode != 0) == failure, (command, result.returncode)
        return result.stdout.strip()

    try:
        compose("up", "--wait", "--build", "web")
        port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
        tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
        key, call = project_api(compose, port, tls)
        owner = key("owner")
        persisted = exercise(call, key, owner)
        compose("restart", "web")
        compose("up", "--no-build", "--wait", "web")
        persisted()
        if args.ui:
            project = call(owner, "", "POST", {"name": "合成のワークフロー画面確認"})["id"]
            base = "/" + project
            uid = call(owner, base + "/issues")["viewer"]
            call(owner, base + "/issue-agents", "PUT", dict(revision=0, name="relay", owner=uid, permissions=["handoff"]))

            subprocess.run(["node", "ops/workflow_matrix_ux.cjs"], cwd=ROOT, check=True, timeout=120,
                           input=json.dumps(dict(port=port, key=owner, project=project)), text=True,
                           env=dict(env, NODE_PATH=str(ROOT / "artifacts" / "ui" / "node_modules")))
            order = call(owner, "", "POST", {"name": "図の表示順と条件"})["id"]
            base = "/" + order
            reader = key("layout_reader")
            rev = call(owner, base+"/members")["revision"]
            call(owner, base+"/members/layout_reader", "PUT", dict(revision=rev, roles=["read"], sensitive=[]), 204)
            call(reader, base+"/accept?revision="+str(rev+1), "POST", expect=204)
            flow = call(owner, base+"/issue-flow")
            triage, gate, end = ("s%012d" % n for n in range(1, 4))
            flow["nodes"].extend([dict(id=triage, label="分類済み"), dict(id=gate, label="承認者確認", approver=uid),
                                  dict(id=end, label="見送り", terminal=True)])
            edges = flow["edges"]
            next(e for e in edges if e["to"] == "review")["to"] = gate
            edges.extend([{"from": a, "to": b} for a,b in [("open",triage),(triage,"working"),(gate,"review"),
                                                          (gate,"working"),("open",end),(end,"working")]])
            flow["aiCompletion"] = dict(revision=0, routes=[{"from": "open", "to": "working"}])
            saved = call(owner, base+"/issue-flow", "PUT", flow)
            rules = dict(revision=0, flowRevision=saved["revision"], directory=0,
                         edges=[dict(type="task",state="open",to=uid,**{"from":""})])
            call(owner, base+"/assignee-flow", "PUT", rules)
            subprocess.run(["node", "ops/flow_order_ux.cjs"], cwd=ROOT, check=True, timeout=120,
                           input=json.dumps(dict(port=port, key=owner, project=order, reader=reader)), text=True,
                           env=dict(env, NODE_PATH=str(ROOT / "artifacts" / "ui" / "node_modules")))
    finally:
        compose("down", "-v", "--rmi", "local")


if __name__ == "__main__":
    main()
