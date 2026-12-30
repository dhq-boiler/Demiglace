"""Proposal notifications and decision counts in a synthetic project. No real documents or model calls."""
import argparse
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from access_test import project_api


def exercise(compose, override, old, ui):
    compose("up", "--build", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
    key, call = project_api(compose, port, tls)
    owner, author, pm, po, both, reader, audit = [key(x) for x in
        ("owner", "author", "pm_user", "po_user", "dual", "reader", "auditor")]
    project, other = ["/" + call(owner, "", "POST", dict(name=name))["id"]
                      for name in ("文書の通知", "Separate project")]
    docs = project + "/documents"
    notices = docs + "/notifications"
    legacy = project + "/notifications"

    def invite(name, person, roles):
        rev = call(owner, project + "/members")["revision"]
        call(owner, project + "/members/" + name, "PUT", dict(roles=roles, sensitive=[], revision=rev), 204)
        if any(p["id"] == project[1:] and p["grant"]["pending"] for p in call(person)["projects"]):
            call(person, notices, expect=404)
            call(person, project + "/accept?revision=" + str(rev + 1), "POST", expect=204)

    def inbox(person):
        return call(person, notices)

    def read(person, stamp, status=204):
        call(person, notices + "/read", "POST", dict(stamp=stamp), status)

    invite("author", author, ["read"])
    invite("pm_user", pm, ["pm"])
    invite("po_user", po, ["po"])
    invite("dual", both, ["pm", "po"])
    invite("reader", reader, ["read"])
    invite("auditor", audit, ["audit"])
    invite("owner", owner, ["manage", "read", "write", "pm", "po"])
    call(None, notices, expect=401)
    call(pm, legacy, expect=403)
    call(po, project + "/views/inbox", expect=403)
    call(author, other + "/documents/notifications", expect=404)
    assert inbox(both) == dict(task=None, results=[], unread=0, stamp=None)
    assert inbox(audit)["stamp"] is None
    roster = project + "/issue-agents"
    agents = call(owner, roster)
    account = next(o["id"] for o in agents["owners"] if o["account"] == "owner")
    call(owner, roster, "PUT", dict(owner=account, name="test-impact", permissions=["impact"],
                                   revision=agents["revision"]))
    agent = call(owner, project + "/clients", "POST", dict(name="test-impact", agentName="test-impact",
                 scopes=["impact"], minutes=30))["token"]
    call(agent, notices, expect=401)
    kinds = ["requirements", "basic", "detailed"]

    def propose(n, replace=None, user=author):
        fields = [dict(kind=k, body="# Synthetic private text " + k + " " + str(n)) for k in kinds]
        return call(user, docs, "POST", dict(origin="basic", changes=fields,
                    latest=n - 1, replace=replace, reason="SYNTHETIC_REASON"))["change"]["id"]

    def analyze(identity, uncertain=False):
        impacts = [dict(kind=k, impact="uncertain" if uncertain and k == "basic" else "affected",
                        evidence="SYNTHETIC_EVIDENCE", recommendation="SYNTHETIC_ADVICE") for k in kinds]
        req = Request("https://127.0.0.1:" + port + "/api/integration/document-impact",
                      json.dumps(dict(requestId=identity, impacts=impacts)).encode(),
                      {"Authorization": "Bearer " + agent, "Content-Type": "application/json"})
        with urlopen(req, context=tls, timeout=15) as response:
            assert json.load(response)["received"]

    def decide(identity, user, action, role=None):
        return call(user, docs + "/decisions", "POST", dict(requestId=identity, action=action, role=role,
                    reason="SYNTHETIC_CLOSURE" if action == "reject" else None))["change"]["status"]

    if old:
        override.write_text(json.dumps(dict(services=dict(web=dict(image=old)))), encoding="utf-8")
        compose("up", "--no-deps", "--no-build", "--pull", "never", "--wait", "web")
    first = propose(1)
    analyze(first)
    assert decide(first, pm, "approve", "pm") == "pending"
    assert decide(first, po, "approve", "po") == "approved"
    second = propose(2)
    third = propose(3, second)
    analyze(third)
    if old:
        override.unlink()
        compose("up", "--no-deps", "--no-build", "--wait", "web")
        assert inbox(both)["results"] == []
        assert inbox(both)["unread"] == 1
        print("PASS G3 previous Web: existing proposal 3 delivered once without replaying closed proposals 1 and 2")
    for user, roles in ((pm, ["pm"]), (po, ["po"]), (author, []), (both, ["pm", "po"]), (owner, ["pm", "po"])):
        view = inbox(user)
        item = view["task"]
        assert item["number"] == 3 and item["changed"] == kinds and item["origin"] == "basic"
        assert item["stage"] == "approval" and item["roles"] == roles and item["author"] == (user == author)
        assert item["unread"] and view["stamp"] and view["unread"] == len(view["results"]) + 1
        assert not any(s in str(view) for s in ("Synthetic private", "SYNTHETIC_", "test-impact", third))
    for user in reader, audit:
        view = inbox(user)
        assert view["unread"] == 0 and not view["task"]["unread"] and not view["results"] and not view["stamp"]
        read(user, inbox(both)["stamp"], 403)
    print("PASS G1 author, PM, PO, dual roles, observer and audit; summaries exclude bodies, authors and AI content")

    original = call(author, docs)
    before = inbox(both)["stamp"]
    read(both, before)
    read(both, before)
    assert inbox(both)["unread"] == 0 and inbox(pm)["unread"] > 0
    assert call(author, docs) == original and call(pm, docs + "/pending")["waiting"] == ["pm", "po"]
    read(pm, before, 409)
    compose("up", "--force-recreate", "--no-deps", "--no-build", "--wait", "web")
    assert inbox(both)["unread"] == 0 and inbox(both)["stamp"] == before
    print("PASS G3 receipt persists across restart, leaves proposal, current books and other users unchanged")
    if ui:
        payload = dict(port=port, project=project[1:], other=other[1:], owner=owner,
                       pm=pm, reader=reader, expectedUnread=1 if old else 3)
        subprocess.run(["node", "ops/document_notifications_ux.cjs"], input=json.dumps(payload), text=True,
                       check=True, env=dict(os.environ, NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())))
        assert call(author, docs) == original

    assert decide(third, pm, "approve", "pm") == "pending"
    assert inbox(both)["task"]["waiting"] == ["po"] and inbox(both)["unread"] == 1
    read(both, before, 409)
    read(both, inbox(both)["stamp"])
    invite("pm_user", pm, ["read"])
    assert inbox(both)["task"]["waiting"] == ["pm", "po"] and inbox(both)["unread"] == 1
    assert inbox(pm)["unread"] == 0 and not inbox(pm)["results"]
    invite("pm_user", pm, ["pm"])
    assert inbox(pm)["task"]["unread"] and not inbox(pm)["results"]
    invite("pm_user", pm, ["pm", "po"])
    assert inbox(pm)["task"]["roles"] == ["pm", "po"]
    call(pm, other + "/documents/notifications/read", "POST", dict(stamp=inbox(pm)["stamp"]), 404)
    print("PASS G4 lost role reopens approval; reappointment, stale links, foreign project and user receipts isolated")

    assert decide(third, both, "approve", "pm") == "pending"
    assert decide(third, both, "approve", "po") == "approved"
    closed = inbox(author)
    assert closed["task"] is None and closed["results"][-1]["stage"] == "approved"
    read(author, closed["stamp"])
    fourth = propose(4)
    assert inbox(author)["unread"] == 1 and inbox(author)["task"]["stage"] == "analysis"
    snapshot = inbox(author)["stamp"]
    read(author, snapshot)
    analyze(fourth, True)
    assert inbox(author)["task"]["stage"] == "uncertain" and inbox(author)["unread"] == 1
    read(author, snapshot, 409)
    fifth = propose(5, fourth)
    assert inbox(author)["results"][-1]["stage"] == "superseded" and inbox(author)["task"]["number"] == 5
    assert decide(fifth, author, "withdraw") == "withdrawn"
    sixth = propose(6)
    assert decide(sixth, po, "reject", "po") == "rejected"
    history = inbox(author)
    assert history["unread"] == 3 and history["task"] is None
    assert [r["stage"] for r in history["results"][-4:]] == ["approved", "superseded", "withdrawn", "rejected"]
    assert "SYNTHETIC" not in str(history)
    if ui:
        subprocess.run(["node", "ops/document_notifications_ux.cjs"], input=json.dumps(dict(payload, history=True)),
                       text=True, check=True, env=dict(os.environ, NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())))
    print("PASS G2 analysis, clarification, sequential approvals, rejection, replacement and withdrawal, old to new")

    task = call(owner, project + "/issues", "POST", dict(fields=dict(title="Issue notification")))
    assignee = call(author, project + "/issues")["viewer"]
    call(owner, project + "/issues/" + task["id"], "PUT",
         dict(revision=1, fields=dict(title="Assigned", assignee=assignee)))
    old_inbox = call(author, legacy)
    assert old_inbox["total"] > old_inbox["seen"]
    stamp = history["stamp"]
    for n in range(7, 27):
        assert decide(propose(n), author, "withdraw") == "withdrawn"
    assert len(inbox(author)["results"]) == inbox(author)["unread"] == 20
    assert [x["number"] for x in inbox(author)["results"]] == list(range(7, 27))
    assert call(author, docs + "?number=4")["change"]["status"] == "superseded"
    call(author, legacy + "/read", "POST", dict(through=old_inbox["total"], documentStamp=stamp), 409)
    assert call(author, legacy) == old_inbox
    stamp = inbox(author)["stamp"]
    call(author, legacy + "/read", "POST", dict(through=old_inbox["total"]+1, documentStamp=stamp), 400)
    assert inbox(author)["unread"] == 20
    call(author, legacy + "/read", "POST", dict(through=old_inbox["total"], documentStamp=stamp), 204)
    assert inbox(author)["unread"] == 0 and call(author, legacy)["seen"] == old_inbox["total"]
    print("PASS G3 latest 20 outcomes, full proposal history, combined read is atomic with existing issue inbox")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", action="store_true")
    parser.add_argument("--from-image", help="Local pre-notification web image")
    args = parser.parse_args()
    test_uuid = os.environ.get("DG_TEST_UUID")
    name = "dgtest" + UUID(test_uuid).hex if test_uuid else "dgdocnotices" + uuid4().hex
    with tempfile.TemporaryDirectory() as folder:
        override = Path(folder) / "old.json"

        def compose(*commands, failure=False):
            paths = ["-f", "compose.yaml"]
            if override.exists():
                paths.extend(["-f", str(override)])
            result = subprocess.run(["docker", "compose", "-p", name, *paths, *commands],
                                    env=dict(os.environ, DEMIGLACE_PORT="0"), stdout=subprocess.PIPE, text=True)
            assert (result.returncode != 0) == failure, commands
            return result.stdout.strip()

        try:
            exercise(compose, override, args.from_image, args.ui)
        finally:
            override.unlink(missing_ok=True)
            compose("down", "-v", "--rmi", "local")
