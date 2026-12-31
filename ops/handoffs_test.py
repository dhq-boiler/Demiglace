"""Issue-local handoffs must preserve provenance without changing assignment, workflow or checks."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import ssl
from uuid import uuid4

from unfinished_test import run_fixture, browser_test
from access_test import project_api


def thread(api, issue, source=None):
    if source is None:
        env, uid = uuid4(), uuid4()
        uri = "t3-thread://v2/" + str(env) + "/" + str(uid)
        name = base64.urlsafe_b64encode(env.bytes + uid.bytes).decode().rstrip("=")
        source = api("/trace/documents", "POST", dict(issue=issue, kind="minutes", reference="t3-v2." + name,
                     digest=hashlib.sha256(uri.encode()).hexdigest().upper()))
    link = api("/trace/links", "POST", {"from": source, "to": {"type": "issue", "id": issue},
                                        "relation": "documents"})
    return source, link


def exercise(compose, override, url, key, call):
    owner = key("owner")
    p = call(owner, "", "POST", dict(name="Handoff notes"))["id"]
    call(owner, "/" + p + "/workspace-display", "PUT", dict(revision=0, level=2, extras=[]))
    other = "/" + call(owner, "", "POST", dict(name="Other sample"))["id"]

    def api(path, method="GET", body=None, status=200, user=owner):
        return call(user, "/" + p + path, method, body, status)

    def invite(name, role):
        token = key(name)
        r = api("/members")["revision"]
        api("/members/" + name, "PUT", dict(revision=r, roles=[role], sensitive=[]), 204)
        api("/accept?revision=" + str(r+1), "POST", status=204, user=token)
        return token

    writer = invite("writer", "write")
    reader = invite("reader", "read")
    foreign = call(owner, other + "/issues", "POST", dict(fields=dict(title="Foreign sample")))
    people = {x["name"]: x["id"] for x in api("/issues")["candidates"]}
    charter = api("/constitution")
    api("/constitution", "PUT", dict(revision=charter["latest"], principles="## Sample rule\nText\n~~~\n# Fake\n~~~\n## Sample rule",
        reason="Sample links", quorum=2, requiredYes=1, separateAuthor=True,
        policyRevision=charter["policy"]["revision"], mandatory=charter["policy"]["mandatory"]))
    one = api("/issues", "POST", dict(fields=dict(title="Retry sync", body="- [ ] Deduplicate", assignee=people["writer"])))
    two = api("/issues", "POST", dict(fields=dict(title="Do not import this task")))
    path = "/issues/" + one["id"]
    rows = path + "/handoffs"
    second = "/issues/" + two["id"] + "/handoffs"
    a, _ = thread(api, one["id"])
    b, link = thread(api, one["id"])
    c, _ = thread(api, one["id"])
    thread(api, two["id"], a)
    d, _ = thread(api, two["id"])
    def choice(issue, **patch):
        body = dict(requestId=str(uuid4()), revision=api("/issues/" + issue["id"])["item"]["revision"], category="architecture", title="Keep one row",
                    context="Retries", options=[], answer="Idempotent storage", summary="Deduplicate by request",
                    consequences="New fixture", proposer="test", decider=people["owner"], source="manual",
                    sourceId=str(uuid4()), recordedBy="test", related=[], documents=[], commits=[], tests=[])
        return api("/issues/" + issue["id"] + "/decision-records", "POST", dict(body, **patch))["number"]
    adr = choice(one)
    outside = choice(two)
    sections = api(rows + "/sections?filter=Sample")["items"]
    assert len(sections) == 2 and sections[0]["key"] != sections[1]["key"]
    assert not api(rows + "/sections?filter=Fake")["items"]
    api(path + "/transition", "POST", dict(revision=1, action="start"))
    api(path + "/transition", "POST", dict(revision=2, action="review"))
    api(path + "/rechecks", "POST", dict(revision=3, action="request", sequence=0, entries=0))
    note = dict(revision=3, to=b["id"], achieved="Saved one note", artifact="notes/save.cs", version="r1",
                outcome="pass", test="One row after three retries", remaining="Test offline queue",
                next="Run reconnect fixture", pending="Human release decision", decision=adr,
                section=sections[0]["key"], **{"from": a["id"]})
    draft = dict(requestId=str(uuid4()), draftVersion=0, note=dict(note, next="PRIVATE DRAFT"))
    before = api(path)
    pending = api(path + "/rechecks")
    assert pending["state"] == "pending"
    saved = api(rows + "/draft", "PUT", draft, user=writer)
    assert api(rows + "/draft", "PUT", draft, user=writer) == saved
    api(rows + "/draft", "PUT", dict(draft, requestId=str(uuid4())), 409, user=writer)
    assert not api(rows, user=reader).get("draft") and not api(rows).get("draft")
    assert "PRIVATE DRAFT" not in json.dumps(api(path + "/timeline"))
    compose("restart", "--no-deps", "web")
    compose("up", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
    _, call = project_api(compose, port, tls)
    assert api(rows, user=writer)["draft"]["note"]["next"] == "PRIVATE DRAFT"
    first = dict(draft, draftVersion=1, requestId=str(uuid4()), note=note)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: api(rows, "POST", first, user=writer), range(2)))
    assert results[0] == results[1] and api(rows)["total"] == 1
    api(rows, "POST", dict(first, note=dict(note, version="r2")), 409, user=writer)
    entry = api(rows, user=reader)["items"][0]
    assert entry["note"]["test"] == note["test"] and entry["document"]["line"] == 1
    assert entry["decision"]["status"] == "unconfirmed" and entry["note"]["pending"]
    assert not api(rows, user=writer)["draft"].get("note")
    print("PASS G1 saved progress, artifact, version, findings, remaining work and next step after restart")
    choice(one, supersedes=adr)
    assert api(rows)["items"][0]["decision"]["status"] == "superseded"
    api(rows, "POST", dict(first, requestId=str(uuid4()), draftVersion=0, note=dict(note, decision=outside)), 404)
    api(rows, "POST", dict(first, requestId=str(uuid4()), draftVersion=0, note=dict(note, section="charter.999.1.0")), 409)
    print("PASS G2 exact source headings, pending decision, supersession and unrelated ADR refusal")
    def store(n, version=0, status=200):
        return api(rows, "POST", dict(requestId=str(uuid4()), draftVersion=version, note=n), status)
    child = dict(note, previous=1, version="r2", to=c["id"], **{"from": b["id"]})
    store(dict(child, **{"from": a["id"]}), status=409)
    store(child)
    store(dict(child, to=a["id"], version="branch B"), 1)
    assert [r["number"] for r in api(rows)["items"]] == [1, 2, 3]
    assert api(rows + "?number=3")["items"][0]["note"]["previous"] == 1
    assert api(rows + "?before=2")["items"] == api(rows + "?number=1")["items"]
    api("/trace/links/" + link["id"] + "/unlink", "POST", dict(reason="Thread moved"), 204)
    assert api(rows + "?number=1")["items"][0]["note"]["to"] == b["id"]
    store(child, 2, 409)
    print("PASS G3 branch and predecessor chain, stale thread rejected and earlier provenance retained")
    assert not api(second)["items"]
    store(dict(note, to=d["id"]), 2, 409)
    api(rows, "POST", dict(first, transcript="DO NOT IMPORT"), 400)
    api(rows, "POST", first, 403, user=reader)
    api("/issues/" + foreign["id"] + "/handoffs", status=404)
    store(dict(note, to=None, revision=2), 2, 409)
    store(dict(note, to=None, test=""), 2, 400)
    assert "PRIVATE DRAFT" not in json.dumps(api(rows))
    assert "Saved one note" not in json.dumps(api(second))
    print("PASS G4 shared thread isolation, concurrent retry, missing field, unknown input and access refusal")
    browser_test("handoffs_ux.cjs", url="https://127.0.0.1:" + port, project=p, key=owner,
                 issue=one["number"], reader=reader)
    assert api(path)["item"] == before["item"] and api(path)["entries"] == before["entries"]
    after = api(path + "/rechecks")
    assert (after["state"], after["total"], after["entries"]) == (pending["state"], pending["total"], pending["entries"])
    assert pending["request"] == after["request"]
    history = [r for r in api(path + "/timeline")["items"] if r["kind"] == "handoff"]
    assert [e["handoff"] for e in history] == [1, 2, 3, 4]
    print("PASS G5 actor-only draft, conflict rejection, chronological timeline, unchanged issue and review counters")


if __name__ == "__main__":
    run_fixture(exercise)
