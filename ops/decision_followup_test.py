"""Only a fresh, individually consented final decision can produce an internal task and one initial plan."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from public_directory_test import compose, env, files, project_api, root
import followup_runner as runner

WORK = dict(title="検索条件を保持する", body="一覧から戻った際に検索語が残ること。",
            plan="既存の検索処理と戻る操作を確認する。", verify="複数のタブで絞り込みの復元を確認する。")
PROMPT = dict(title="一覧に戻るときの動作", guidance="合成非送信メモ",
              options=[dict(label="検索語を保持", description="タブごとに復元する"),
                       dict(label="解除", description="別の候補")])
INPUT = dict(kind="choice", subject=PROMPT["title"], result="検索語を保持 — タブごとに復元する")


def worker(folder):
    job = dict(available=True, request=str(uuid4()), lease=str(uuid4()),
               until=(datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat())
    sent, results = [], []

    def execute(args, **kw):
        assert args[1] == "exec" and args[args.index("-m")+1] == "gpt-6.2-sol"
        assert args[args.index("--sandbox")+1] == "read-only"
        assert {"--ignore-user-config", "--ephemeral", 'forced_login_method="chatgpt"', 'web_search="disabled"'} <= set(args)
        assert {"apps", "hooks", "shell_tool", "plugins", "multi_agent", "computer_use", "browser_use"} <= {
            args[i+1] for i, x in enumerate(args) if x == "--disable"}
        assert "OPENAI_API_KEY" not in kw["env"]
        prompt = kw["input"].decode()
        assert json.loads(prompt.splitlines()[-1]) == INPUT and job["request"] not in prompt
        dest = Path(args[args.index("-o")+1])
        assert dest.parent == Path(kw["cwd"])
        dest.write_text(json.dumps(dict(WORK, decision="create")), encoding="utf8")
        sent.append(True)

    def post(cmd):
        if cmd["action"] == "claim":
            return job
        if cmd["action"] == "input":
            return dict(available=True, request=job["request"], input=INPUT)
        results.append(cmd)
        if len(results) == 1:
            raise ConnectionError()
        return dict(request=cmd["request"], state=cmd.get("reason", "tagging"))

    def model(data):
        return runner.plan(data, "fixture")

    with patch.dict(os.environ, OPENAI_API_KEY="test"), patch.object(subprocess, "run", execute):
        assert runner.once(post, model, folder) == "tagging"
        assert sent == [True] and results[0] == results[1] and results[-1]["work"] == WORK
        runner.atomic(folder / "pending.json", {k: job[k] for k in ("request", "lease")})
        assert runner.once(post, model, folder) == "interrupted" and sent == [True]
        for result in (dict(WORK, decision="create", assignee="other"), [], dict(WORK, decision="run")):
            assert runner.once(post, lambda data: result, folder) == "failed"
        for reason in ("uncertain", "unnecessary"):
            assert runner.once(post, lambda data: dict.fromkeys(WORK, "") | {"decision": reason}, folder) == reason
        try:
            model(dict(INPUT, extra="private"))
            raise AssertionError("Unexpected source field")
        except ValueError:
            assert sent == [True]
        job["until"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        assert runner.once(post, model, folder) == "cancelled"
        assert sent == [True] and not (folder / "pending.json").exists()
    print("PASS G4 expired grant after input retrieval cancels before model invocation")
    print("PASS worker single subscription call, no tools or extra fields, ambiguous result and interrupted receipt")


def exercise(folder, ui):
    compose("up", "--build", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
    key, call = project_api(compose, port, tls)
    owner, writer = key("owner"), key("writer")
    base, other = ["/" + call(owner, "", "POST", dict(name=n))["id"] for n in ("Decision lab", "Other")]
    address = "https://127.0.0.1:" + port + "/api/"
    override = folder / "override.json"
    override.write_text(json.dumps(dict(services=dict(web=dict(environment={
        "DG_PUBLIC_DOGFOODING_PROJECT": base[1:]})))), encoding="utf8")
    files.extend(["-f", str(override)])
    compose("up", "--no-deps", "--no-build", "--wait", "web")

    def api(path, data=None, expected=200, who=owner, method=None):
        return call(who, base + path, method or ("POST" if data else "GET"), data, expected)

    def session():
        req = Request(address + "projects/session", b"", {"Authorization": "Bearer " + owner})
        with urlopen(req, context=tls, timeout=10) as response:
            return {"Authorization": "Session " + json.load(response)["id"],
                    "Cookie": response.headers.get("Set-Cookie").split(";")[0],
                    "Content-Type": "application/json"}

    def decide(path, data, status=200):
        req = Request(address + "projects" + base + path, json.dumps(data).encode(), headers)
        try:
            response = urlopen(req, context=tls, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            assert response.status == status, (path, response.status, status)
            if status == 200:
                return json.load(response)

    def grant(name, roles):
        rev = api("/members")["revision"]
        api("/members/" + name, dict(revision=rev, roles=roles, sensitive=[]), 204, method="PUT")
        return rev + 1

    grant("owner", ["manage", "read", "write", "approve", "pm", "po"])
    rev = grant("writer", ["read", "write"])
    api("/accept?revision=" + str(rev), expected=204, who=writer, method="POST")
    uid = api("/issues")["viewer"]
    headers = session()
    triage, builder = "test-triage", "demiglace-builder"
    aid, bid = ["ai:" + uid + ":" + name for name in [triage, builder]]

    def agent(name, permissions, remove=False):
        return api("/issue-agents", dict(owner=uid, name=name, permissions=permissions, remove=remove,
                   revision=api("/issue-agents")["revision"]), method="PUT")

    agent("doc-impact", ["impact"])
    agent(builder, [])
    agent(triage, ["read"])
    impact = api("/clients", dict(name="doc-impact", agentName="doc-impact", scopes=["impact"], minutes=30))["token"]
    for label in ("frontend", "test"):
        api("/tags", dict(revision=api("/tags")["revision"], label=label, color="#175d4e"))
    stage = "s100000000011"
    flow = api("/issue-flow")
    flow["nodes"].append(dict(id=stage, label="トリアージ済"))
    flow["edges"] = [e for e in flow["edges"] if e["from"] != "open"] + [
        {"from": "open", "to": stage}, {"from": stage, "to": "working", "role": "write"}]
    api("/issue-flow", flow, method="PUT")
    rule = api("/tags/triage")
    api("/tags/triage", dict(revision=0, enabled=True, targets=[aid, uid], state=stage,
        **{k: rule[k] for k in ("projectRevision", "directory", "flowRevision")}), method="PUT")

    def handoffs():
        h = api("/assignee-flow")
        edges = [{"type": "task", "state": step, "from": before, "to": after} for step, before, after in
                 [("open", "", aid), (stage, aid, bid)]]
        api("/assignee-flow", dict(revision=h["current"]["revision"], directory=h["directory"],
            flowRevision=h["flowRevision"], edges=edges), method="PUT")

    handoffs()
    source = api("/issues", dict(fields=dict(title="合成課題", body="非公開の課題原文", type="task"),
                 audience="project"))["id"]
    tags = api("/tags/triage/automatic", dict(action="enroll", revision=0, policy=1, target=aid, consent=True))["token"]
    rule = api("/tags/triage")
    api("/tags/triage/advance", dict(revision=0, registration=rule["automatic"]["revision"],
        policy=rule["current"]["revision"], flowRevision=rule["flowRevision"], enabled=True, state=stage), method="PUT")
    assert api("/tags/triage")["automatic"]["advance"]["enabled"]
    settings, endpoint = "/decision-followups", "/followup-runner"
    req, pick = "/wordmark/requests", "/wordmark/choice"

    def choice(prompt=PROMPT):
        return api(req, dict(issue=source, recipient="owner", revision=1, prompt=prompt))["id"]

    def view():
        return api("/dashboard")["wordmark"]

    def allow(w, action="choice1"):
        offer = next(o for o in w["followup"]["offers"] if o["action"] == action)
        assert offer["first"] == triage and offer["builder"] == builder and offer["autoTags"]
        return dict(allow=True, preview=offer["preview"])

    def select():
        identity = choice()
        decide(pick, dict(request=identity, option="choice1", followup=allow(view())))
        return identity

    def run(action="claim", status=200, **kw):
        return api(endpoint, dict(action=action, **kw), status, token)

    def lease(grant):
        return {k: grant[k] for k in ("request", "lease")}

    def take(expected):
        job = lease(run())
        assert job["request"] == expected
        data = run("input", **job)
        assert set(data) == {"available", "request", "input"}
        return job, data["input"]

    def count():
        return len(api("/issues")["items"])

    def classify(issue):
        claim = api("/triage-runner", dict(action="claim"), who=tags)
        assert claim["issue"] == issue and claim["input"]["title"] == WORK["title"]
        result = api("/triage-runner", dict(action="answer", request=claim["request"], issue=issue,
                     selection=[0, 1]), who=tags)
        assert result["state"] == "applied"

    previous = choice()
    decide(pick, dict(request=previous, option="choice1"))
    reg = dict(action="enroll", revision=0, agent=builder, consent=True)
    api(settings, reg, 403, writer)
    api(settings, dict(reg, agent="doc-impact"), 403)
    api(settings, dict(reg, consent=False), 400)
    token = api(settings, reg)["token"]
    assert token.startswith("df1.") and not run()["available"] and api(settings)["online"]
    api(settings, reg, 409)
    api(endpoint, dict(action="claim"), 401, tags)
    api("/issues", expected=401, who=token)
    call(token, other + endpoint, "POST", dict(action="claim"), 401)
    assert not api("/dashboard")["followups"]
    opted_out = choice()
    decide(pick, dict(request=opted_out, option="choice1"))
    assert not run()["available"] and count() == 1
    current = choice()
    info = view()
    assert info["followup"]["offers"][0]["input"] == INPUT
    consent = allow(info)
    payload = dict(request=current, option="choice1", followup=consent)
    decide(pick, dict(payload, option="choice2"), 409)
    decide(pick, dict(payload, followup=dict(consent, allow=False)), 400)
    api(pick, payload, 403)
    decide(pick, payload)
    decide(pick, payload, 409)
    assert view()["followup"]["state"] == "queued"
    with ThreadPoolExecutor(2) as pool:
        grants = list(pool.map(lambda _: run(), range(2)))
    assert sum(x["available"] for x in grants) == 1
    job = lease(next(x for x in grants if x["available"]))
    assert run("input", **job)["input"] == INPUT
    run("input", 409, **job)
    run("answer", 400, **job, work=dict(WORK, assignee="forged"))
    run("answer", 409, request=current, lease=str(uuid4()), work=WORK)
    assert run("answer", **job, work=WORK)["state"] == "tagging"
    assert run("answer", **job, work=WORK)["state"] == "tagging"
    run("answer", 409, **job, work=dict(WORK, title="replacement"))
    assert not run()["available"] and count() == 2
    status = view()["followup"]
    created = status["issue"]
    task = "/issues/" + created
    assert api(task)["item"]["fields"]["agentName"] == triage and api(task)["item"]["state"] == "open"
    assert api(task + "/timeline")["transferBlocked"]
    assert not api(task)["entries"]
    classify(created)
    assert not run()["available"] and not run()["available"]
    detail = api(task)
    assert detail["item"]["state"] == "working" and detail["item"]["fields"]["agentName"] == builder
    assert len(detail["item"]["fields"]["tags"]) == 2 and len(detail["entries"]) == 1
    assert WORK["plan"] in detail["entries"][0]["text"] and WORK["verify"] in detail["entries"][0]["text"]
    trace = api(task + "/timeline")
    assert trace["followup"]["state"] == "reported" and trace["followup"]["request"] == current
    assert trace["transferBlocked"] and not api("/assignee-flow")["dispatch"]
    assert all(row["actor"] == "AI " + builder for row in trace["items"] if row["kind"] in ("created", "comment"))
    assert "request" not in api(task + "/timeline", who=writer)["followup"]
    assert run("answer", **job, work=WORK)["state"] == "reported"
    print("PASS G1 opted-in choice, one claim and task, scoped triage, workflow handoff, internal plan and trace")

    kinds = ["requirements", "basic", "detailed"]

    def proposal(n, replace=None):
        return api("/documents", dict(latest=n-1, origin="basic", reason="一覧の表示要件を確認する",
            replace=replace, changes=[dict(kind=k, body="Synthetic private " + k + " " + str(n)) for k in kinds]))["change"]["id"]

    def analyze(identity):
        decision = dict(requestId=identity, impacts=[dict(kind=k, impact="affected",
            evidence="非公開の根拠", recommendation="非公開の分析") for k in kinds])
        r = Request(address + "integration/document-impact", json.dumps(decision).encode(),
                    {"Authorization": "Bearer " + impact, "Content-Type": "application/json"})
        with urlopen(r, context=tls, timeout=15) as reply:
            assert json.load(reply)["received"]

    def vote(item, action, role=None, **kw):
        return dict(requestId=item, action=action, role=role, reason="修正が必要" if action == "reject" else None, **kw)

    path = "/documents/decisions"
    first = proposal(1)
    second = proposal(2, first)
    decide(path, vote(first, "approve", "po", followup=consent), 409)
    decide(path, vote(second, "reject", "pm", followup=consent), 409)
    decide(path, vote(second, "reject", "pm"))
    withdrawn = proposal(3)
    decide(path, vote(withdrawn, "withdraw"))
    doc = proposal(4)
    analyze(doc)
    assert not api("/documents")["change"].get("followup")
    decide(path, vote(doc, "approve", "pm", followup=consent), 409)
    change = decide(path, vote(doc, "approve", "pm"))["change"]
    assert not run()["available"]
    approve = vote(doc, "approve", "po", followup=allow(change, "po"))
    api(path, approve, 403)
    final = decide(path, approve)["change"]
    assert final["status"] == "approved" and final["followup"]["state"] == "queued"
    decide(path, approve, 409)
    task_id, data = take(doc)
    assert data == dict(kind="documents", subject="requirements v1, basic v1, detailed v1", result=final["reason"])
    assert run("answer", **task_id, reason="unnecessary")["state"] == "unnecessary"
    assert count() == 2
    print("PASS G2 superseded, rejected, withdrawn, one vote and two votes, no documents or impact text sent")

    unsafe = choice(dict(PROMPT, title="admin@example.com"))
    assert view()["followup"]["offers"] == []
    decide(pick, dict(request=unsafe, option="choice1"))
    assert not run()["available"]
    stale = choice()
    preview = allow(view())
    handoffs()
    decide(pick, dict(request=stale, option="choice1", followup=preview), 409)
    decide(pick, dict(request=stale, option="choice1", followup=allow(view())))
    job, _ = take(stale)
    assert run("answer", **job, work=dict(WORK, plan="admin@example.com"))["state"] == "held"
    assert view()["followup"]["reason"] == "unsafe" and count() == 2
    job, _ = take(select())
    assert run("answer", **job, reason="uncertain")["state"] == "held"
    cancelled = select()
    api(settings + "/" + cancelled + "/cancel", expected=403, who=writer, method="POST")
    api(settings + "/" + cancelled + "/cancel", method="POST")
    assert not run()["available"] and view()["followup"]["state"] == "cancelled"
    revoked = select()
    job, _ = take(revoked)
    handoffs()
    assert run("answer", **job, work=WORK)["state"] == "held" and count() == 2
    print("PASS G3 private fields, unsafe source and output, stale consent, agent-only scope and authorization change")

    job, _ = take(select())
    api("/automation", dict(action="stop", revision=0))
    run("answer", 409, **job, work=WORK)
    assert view()["followup"]["reason"] == "stopped"
    api("/automation", dict(action="resume", revision=1))
    assert not run()["available"]
    job, _ = take(select())
    run("answer", **job, work=WORK)
    item = view()["followup"]["issue"]
    classify(item)
    compose("restart", "--no-deps", "web")
    compose("up", "--no-build", "--no-deps", "--wait", "web")
    headers = session()
    assert not run()["available"]
    assert api("/issues/" + item)["item"]["state"] == "working"
    assert run("answer", **job, work=WORK)["state"] == "reported"
    job, _ = take(select())
    run("answer", **job, work=WORK)
    edited = view()["followup"]["issue"]
    classify(edited)
    api("/issues/" + edited, dict(revision=1, audience="project", fields=dict(title="人が変更", type="task", assignee=uid, agentName=triage)), method="PUT")
    assert not run()["available"] and view()["followup"]["reason"] == "changed"
    assert api("/issues/" + edited)["item"]["state"] == "open"
    print("PASS G4 stop, resume, restart, receipt replay and human edit prevent duplicate or stale starts")
    if ui:
        impact = api("/clients", dict(name="doc-impact", agentName="doc-impact", scopes=["impact"], minutes=30))["token"]
        doc = proposal(5)
        analyze(doc)
        decide(path, vote(doc, "approve", "pm"))
        identity = choice()
        fixture = dict(project=base[1:], key=owner, port=port, choice=identity, doc=doc,
                       task=status["number"], source=status["source"])
        subprocess.run(["node", "ops/decision_followup_ux.cjs"], cwd=root, check=True, timeout=130,
                       env=env, input=json.dumps(fixture).encode())
    job, _ = take(select())
    agent(builder, [], True)
    run("answer", 401, **job, work=WORK)
    assert not api(settings)["registered"] and api(settings)["pending"] == 0
    print("PASS removal of dedicated builder revokes the runner and all unconsumed grants")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", action="store_true")
    parser.add_argument("--worker-only", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        worker(Path(folder))
        if not args.worker_only:
            try:
                exercise(Path(folder), args.ui)
            finally:
                compose("down", "-v", "--rmi", "local")
