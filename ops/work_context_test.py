"""A fresh assignment gets only the current, authorized brief. The model is a local stub."""
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import ssl
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from uuid import uuid4

from unfinished_test import run_fixture, browser_test


def exercise(compose, override, url, key, call):
    owner = key("owner")
    po = key("planner")
    reader = key("observer")
    project = call(owner, "", "POST", dict(name="Work context"))["id"]
    call(owner, "/" + project + "/workspace-display", "PUT", dict(revision=0, level=2, extras=[]))
    other = call(owner, "", "POST", dict(name="Other context"))["id"]
    base = "/" + project
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))

    def api(path, method="GET", body=None, status=200, who=owner):
        return call(who, base + path, method, body, status)

    def request(path, headers, data=None, status=200):
        payload = json.dumps(data).encode() if data is not None else None
        req = Request(url + "/api/" + path, payload, {"Content-Type": "application/json", **headers}, method="POST")
        try:
            answer = urlopen(req, context=tls, timeout=15)
        except HTTPError as error:
            answer = error
        with answer:
            assert answer.status == status, (path, answer.status, status)
            if status == 200:
                return answer.headers, json.loads(answer.read())

    def session(token):
        headers, data = request("projects/session", {"Authorization": "Bearer " + token})
        return {"Authorization": "Session " + data["id"], "Cookie": headers["Set-Cookie"].split(";", 1)[0]}

    def update(name, roles):
        version = api("/members")["revision"]
        api("/members/" + name, "PUT", dict(revision=version, roles=roles, sensitive=[]), 204)
        return version + 1

    for name, roles, user in [("planner", ["read", "po"], po), ("observer", ["read"], reader)]:
        v = update(name, roles)
        api("/accept?revision=" + str(v), "POST", status=204, who=user)

    people = {r["name"]: r["id"] for r in api("/issues")["candidates"]}
    uid = people["owner"]
    reviewer, observer = session(po), session(reader)

    def charter(label):
        c = api("/constitution")
        api("/constitution", "PUT", dict(revision=c["latest"], principles="## Scope\nOnly initial records.\n## Sync\n" + label +
            "\n## Internal\nNEVER-COPY", reason="Synthetic data", quorum=2, requiredYes=1, separateAuthor=True,
            policyRevision=c["policy"]["revision"], mandatory=c["policy"]["mandatory"]))

    charter("Do not create duplicate notes.")
    target = dict(name="plan-dev", owner=uid)
    api("/issue-agents", "PUT", dict(target, permissions=["dispatch"], revision=0))
    token = api("/clients", "POST", dict(name=target["name"], agentName=target["name"],
                scopes=["dispatch"], minutes=20))["token"]
    api("/assignment-routes", "PUT", dict(revision=0, directory=1, targets=dict(feature=target)))

    def agent(op, data=None, status=200):
        response = request("integration/assignment/" + op, {"Authorization": "Bearer " + token}, data or {}, status)
        return response[1] if response else None

    def task(summary="Keep one note on retry\n- [ ] Only one record after reconnect", auto=True):
        fields = dict(title="Reconnect the notes list", body=summary, type="feature", remainingHours=2, estimateHours=3)
        if auto:
            fields.update(assignee=uid, agentName=target["name"])
        return api("/issues", "POST", dict(fields=fields))

    def path(i):
        return "/issues/" + i["id"]

    def brief(i, user=po):
        return api(path(i) + "/work-context", who=user)

    def approve(i, data, who=reviewer, status=200, revoke=False):
        share = data["share"]
        result = request("projects" + base + path(i) + "/work-context", who,
                         dict(confirmed=True, version=share["version"], digest=None if revoke else share["digest"]), status)
        if result:
            assert result[1]["share"]["allowed"] == (not revoke)

    def record(i, value, old=None, confirm=True):
        data = dict(requestId=str(uuid4()), revision=i["revision"], category="architecture", title="Reconnect", context="Raw note",
                    options=[], answer="SYNTHETIC-PRIVATE-ORIGINAL", summary=value, consequences="Server tests", proposer="test",
                    decider=uid, source="manual", sourceId=str(uuid4()), recordedBy="test", related=[], documents=[], commits=[],
                    tests=[], supersedes=old)
        n = api(path(i) + "/decision-records", "POST", data)["number"]
        if confirm:
            request("projects" + base + "/decision-records/" + str(n) + "/confirm", session(owner), status=204)
        return n

    def handoff(i, rev="r7", test="Retry passes", outcome="pass", choice=None, **extra):
        route = path(i) + "/handoffs"
        section = api(route + "/sections?filter=Sync")["items"][0]["key"]
        draft = api(route).get("draft")
        v = draft["version"] if draft else 0
        data = dict(revision=i["revision"], artifact="save.py", version=rev, achieved="Retry guard is implemented",
                    test=test, outcome=outcome, next="Test offline", remaining="Reconnect case", section=section, decision=choice)
        api(route, "POST", dict(requestId=str(uuid4()), draftVersion=v, note=dict(data, **extra)))

    first = task()
    raw = brief(first)
    assert {"decision", "document", "tests", "handoff"} <= set(raw["brief"]["gaps"])
    assert raw["brief"]["conditions"] == ["Only one record after reconnect"] and raw["remainingHours"] == 2
    assert not brief(first, reader).get("share")
    choice = record(first, "Keep the local store")
    handoff(first, choice=choice)
    info = brief(first)
    packet = info["brief"]
    assert not packet["gaps"] and info["share"]["digest"]
    assert packet["handoffs"][0]["document"]["line"] == 3
    assert packet["handoffs"][0]["document"]["headingNumber"] == 2
    assert packet["handoffs"][0]["version"] == "r7" and packet["decisions"][0]["status"] == "confirmed"
    assert "Do not create duplicate" in json.dumps(packet)
    assert all(secret not in json.dumps(packet) for secret in ["NEVER-COPY", "SYNTHETIC-PRIVATE-ORIGINAL", uid])
    call(owner, "/" + other + path(first) + "/work-context", expect=404)
    assert info["share"]["assigned"] == target["name"]
    approve(first, info, observer, 403)
    api(path(first) + "/work-context", "POST", dict(version=0, digest=info["share"]["digest"], confirmed=True), 403, po)
    print("PASS G1 purpose, checklist, progress, latest handoff, next step and absence of records")
    print("PASS G2 pinned section, confirmed decision and matching artifact test without source or adjacent text leakage")
    browser_test("work_context_ux.cjs", url=url, project=project, planner=po, reader=reader, issue=first["number"])
    assert brief(first)["share"]["allowed"]
    approve(first, info, status=409)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pair = list(pool.map(agent, ["claim", "claim"]))
    job, = [x for x in pair if x["available"]]
    assert job["context"] == packet and pair.count({"available":False}) == 1
    assert agent("claim") == {"available":False}
    receipt = brief(first)["share"]
    assert not receipt["allowed"] and not receipt["digest"] and receipt["claimedAt"]
    assert receipt["recipient"] == target["name"] and not brief(first, reader).get("share")
    current = brief(first)
    current["share"]["digest"] = info["share"]["digest"]
    approve(first, current, status=409)
    calls = []
    from assignment_agent import draft
    def mock(args, **kw):
        calls.append(args)
        prompt = kw["input"].decode()
        assert "Keep the local store" in prompt and "Test offline" in prompt
        assert all(x not in prompt for x in [uid, token, job["issue"], "NEVER-COPY", "SYNTHETIC-PRIVATE-ORIGINAL"])
        assert "read-only" in args and "shell_tool" in args
        Path(args[args.index("-o")+1]).write_text(json.dumps(dict(objective="Retry", firstStep="Test offline",
            verification="One note", questions="None")), encoding="utf8")
    with patch("assignment_agent.subprocess.run", side_effect=mock):
        report = draft(job, "local-stub")
    assert len(calls) == 1
    agent("report", report)
    agent("report", report, 409)
    assert agent("claim") == {"available":False}
    assert receipt == brief(first)["share"]
    browser_test("work_context_ux.cjs", url=url, project=project, planner=po, issue=first["number"], receipt=True)
    print("PASS G4 one PO authorization: two competing claims delivered one brief, one unavailable; both retries before and after report unavailable; one planner call, duplicate report rejected, receipt unchanged")
    print("PASS G4 only the assigned AI receives one approved snapshot via the actual claim and isolated planning input")
    second = task()
    old = record(second, "Discard this summary")
    handoff(second, rev="r6", choice=old, test="OUTDATED-TEST")
    approved = brief(second)
    approve(second, approved)
    corrected = record(second, "Never send pending decisions", old, confirm=False)
    reject = brief(second)
    reject["share"]["digest"] = approved["share"]["digest"]
    approve(second, reject, status=409)
    handoff(second, choice=corrected, pending="Human review")
    handoff(second, outcome="fail", test="Duplicate detected")
    changes = brief(second)
    b = changes["brief"]
    assert {"corrected", "oldTest", "unconfirmed", "conflict", "failed", "pending", "decision"} <= set(b["gaps"])
    assert not changes["share"]["allowed"] and b["decisions"][0]["replacement"] == corrected
    assert not any(x in json.dumps(b) for x in ("OUTDATED-TEST", "Discard this summary", "Never send pending"))
    assert "context" not in agent("claim")
    print("PASS G3 corrected and pending decisions, conflicting outcomes, earlier test and stale permission suppressed")
    no_consent = task()
    handoff(no_consent)
    assert not brief(no_consent)["share"]["allowed"] and "context" not in agent("claim")
    third = task()
    handoff(third, achieved="See https://example.invalid/private")
    assert not brief(third)["share"].get("digest") and "context" not in agent("claim")
    fourth = task()
    handoff(fourth)
    approve(fourth, brief(fourth))
    claim = agent("claim")
    assert claim.get("context")
    approve(fourth, brief(fourth), revoke=True)
    agent("report", dict(issue=fourth["id"], requestId=claim["requestId"], report="Expired"), 409)
    print("PASS G4 unsafe references, unrelated account, missing session, revoked report and no authorization by text")
    large = task("\n".join("- [ ] Check "+str(i) for i in range(30)))
    for n in range(10):
        record(large, "Item "+str(n), confirm=False)
        handoff(large, rev="r"+str(n))
    info = brief(large)
    b = info["brief"]
    assert len(b["handoffs"]) == 4 and len(b["conditions"]) == 24 and len(b["decisions"]) == 8
    assert b["handoffs"][-1]["version"] == "r9" and {"moreHandoffs", "moreDecisions", "moreCriteria"} <= set(b["gaps"])
    approve(large, info)
    charter("Updated section")
    current = brief(large)
    assert "oldDocument" in current["brief"]["gaps"] and not current["share"]["allowed"]
    assert "Do not create duplicate" not in json.dumps(current)
    assert "context" not in agent("claim")
    last = task()
    handoff(last)
    approve(last, brief(last))
    update("planner", ["read"])
    assert not brief(last).get("share")
    assert not agent("claim")["available"]
    api("/members/observer?revision=" + str(api("/members")["revision"]), "DELETE", status=204)
    api(path(first) + "/work-context", status=404, who=reader)
    print("PASS G5 bounded packet, exact links, amendments, PO removal and target policy invalidation")


if __name__ == "__main__":
    run_fixture(exercise)
