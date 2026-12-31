"""One-use initial tagging. Disposable accounts and a synthetic model only."""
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
from uuid import uuid4

from public_directory_test import compose, env, files, project_api, proxy, root
import triage_runner as runner


def worker(folder):
    fields = dict(title="合成試験", body="検索結果の並び順", type="task", tags=["frontend", "testing"])
    pending = folder / "pending.json"
    job = dict(available=True, input=fields, request=str(uuid4()), issue=str(uuid4()),
               until=(datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat())
    calls = []

    def simulate(argv, **kwargs):
        assert argv[1] == "exec" and "--ignore-user-config" in argv and "--ephemeral" in argv
        assert argv[argv.index("-m") + 1] == runner.MODEL
        assert 'forced_login_method="chatgpt"' in argv and 'web_search="disabled"' in argv
        disabled = {argv[i+1] for i, v in enumerate(argv) if v == "--disable"}
        assert {"apps", "plugins", "hooks", "browser_use", "computer_use", "shell_tool", "image_generation",
                "multi_agent", "multi_agent_v2", "memories"} <= disabled
        assert "OPENAI_API_KEY" not in kwargs["env"]
        prompt = kwargs["input"].decode()
        assert json.loads(prompt.splitlines()[-1]) == fields
        assert all(job[x] not in prompt for x in ("issue", "request"))
        dest = Path(argv[argv.index("-o") + 1])
        assert dest.parent == Path(kwargs["cwd"])
        dest.write_text('{"selection":[1,0]}', encoding="utf-8")
        calls.append(1)

    answers = []

    def transfer(command):
        if command["action"] == "claim":
            return job
        if command["action"] == "check":
            return dict(request=job["request"], state="claimed")
        answers.append(command)
        if len(answers) == 1:
            raise ConnectionError()
        return dict(request=job["request"], state="applied" if "selection" in command else command["reason"])

    def model(data):
        return runner.classify(data, "synthetic-model")

    with patch.dict(os.environ, OPENAI_API_KEY="not-a-credential"), patch.object(subprocess, "run", simulate):
        try:
            runner.once(transfer, model, folder)
            raise AssertionError("Missing simulated disconnect")
        except ConnectionError:
            assert set(json.loads(pending.read_text())) == {"request", "issue", "selection"}
        assert runner.once(transfer, model, folder) == "applied"
        assert calls == [1] and answers[0] == answers[1] and answers[0]["selection"] == [0, 1]
        runner.atomic(pending, {k: job[k] for k in ("issue", "request")})
        assert runner.once(transfer, model, folder) == "interrupted" and calls == [1]
        assert runner.once(transfer, lambda _: {"selection": []}, folder) == "uncertain"
        for response in ([1, 1], [-1], [2], [True], "1", None):
            assert runner.once(transfer, lambda _: {"selection": response}, folder) == "failed"
        try:
            model(dict(fields, notes="hidden"))
            raise AssertionError("Unexpected field was passed on")
        except ValueError:
            assert calls == [1]
    assert not pending.exists()
    print("PASS worker exact payload, subscription only, crash recovery without another classification")


def exercise(folder, ui):
    compose("up", "--build", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    ca = compose("exec", "-T", "web", "cat", "/vault/server.pem")
    key, call = project_api(compose, port, ssl.create_default_context(cadata=ca))
    owner, po, writer, auditor = [key(name) for name in ("owner", "lead", "author", "observer")]
    base, other = ["/" + call(owner, "", "POST", dict(name=name))["id"] for name in ("初回タグ分類", "Other")]

    def api(path, method="GET", data=None, expect=200, user=po):
        return call(user, base + path, method, data, expect)

    def grant(name, access, roles):
        n = api("/members", user=owner)["revision"]
        api("/members/" + name, "PUT", dict(revision=n, roles=roles, sensitive=[]), 204, owner)
        api("/accept?revision=" + str(n + 1), "POST", expect=204, user=access)

    grant("lead", po, ["manage", "po", "read", "write"])
    grant("author", writer, ["write"])
    grant("observer", auditor, ["audit"])
    uid = api("/issues")["viewer"]
    bot = "ai:" + uid + ":triage-test"
    policy, register, endpoint = "/tags/triage", "/tags/triage/automatic", "/triage-runner"

    def agent(remove=False):
        return api("/issue-agents", "PUT", dict(revision=api("/issue-agents")["revision"],
                   name="triage-test", owner=uid, permissions=["read"], remove=remove))

    def configure(targets, state=None):
        info = api(policy)
        return api(policy, "PUT", dict(revision=info["current"]["revision"], enabled=True, targets=targets,
                   projectRevision=info["projectRevision"], directory=info["directory"],
                   state=state, flowRevision=info["flowRevision"]))

    def create(title, body="検索結果の表示順", kind="task"):
        item = api("/issues", "POST", dict(fields=dict(title=title, body=body, type=kind, priority="normal",
                   environment="Private environment", steps="Private steps", milestone="Other fields")), user=writer)
        return "/issues/" + item["id"]

    def status(path, user=po):
        return api(path + "?withMinutes=true", user=user).get("initialTriage")

    def work(command="claim", expect=200, **kwargs):
        return api(endpoint, "POST", dict(action=command, **kwargs), expect, token)

    def ticket(data):
        return {k: data[k] for k in ("issue", "request")}

    def requeue(path):
        job = status(path)
        return dict(request=job["request"], revision=api(path)["item"]["revision"], registration=job["registration"])

    def save(path, selected):
        detail = api(path)
        return api(path + "/tags", "PUT", dict(revision=detail["item"]["revision"], tagRevision=detail["tagRevision"],
                   catalogRevision=api("/tags")["revision"], tags=selected), user=owner)

    def label(value):
        return api("/tags", "POST", dict(revision=api("/tags")["revision"], label=value, color="#175d4e"))

    agent()
    names = ["feature", "frontend", "testing", "ai", "security", "ops", "backend", "question", "bug"]
    for name in names:
        catalog = label(name)
    ids = [tag["id"] for tag in catalog["items"]]
    old = create("Previously unclassified")
    person = api("/issues", user=owner)["viewer"]
    assert not configure([bot, person])["automatic"]["registered"]
    enrollment = dict(action="enroll", target=bot, revision=0, policy=1, consent=True)
    api(register, "POST", enrollment, 403, writer)
    api(register, "POST", enrollment, 403, owner)
    api(register, "POST", dict(enrollment, consent=False), 400)
    api(register, "POST", dict(enrollment, policy=9), 409)
    api(register, "POST", dict(enrollment, target=bot + "-other"), 403)
    event = api(register, "POST", enrollment)
    token = event["token"]
    assert event["after"] == 1 and token.startswith("dt1.") and token not in str(api(policy))
    api(register, "POST", enrollment, 409)
    assert api("/issues")["tags"]["automaticTriage"] and status(old) is None and not work()["available"]
    assert not call(owner, other + "/issues")["tags"].get("automaticTriage")
    for bad in (None, po, token[:-2], token + "x"):
        api(endpoint, "POST", {"action": "claim"}, 401, bad)
    call(token, other + endpoint, "POST", {"action": "claim"}, 401)
    api("/issues", user=token, expect=401)
    api(policy, user=token, expect=401)
    path = create("新しい検索画面", kind="feature")
    before = api(path)["item"]
    assert status(path)["state"] == "queued"
    with ThreadPoolExecutor(2) as threads:
        jobs = list(threads.map(lambda _: work(), range(2)))
    assert sum(j["available"] for j in jobs) == 1
    job = next(j for j in jobs if j["available"])
    assert job["input"] == dict(title="新しい検索画面", body="検索結果の表示順", type="feature", tags=names)
    assert status(path)["state"] == "claimed" and not status(path)["canRetry"]
    api(path + "/triage/requeue", "POST", requeue(path), 409)
    assert work("check", **ticket(job))["state"] == "claimed"
    work("answer", 409, request=str(uuid4()), issue=job["issue"], selection=[0])
    work("answer", 400, **ticket(job), selection=[0], assignee=uid)
    for invalid in ([], [-1], [0, 1, 1], [len(names)], list(range(9))):
        work("answer", 400, **ticket(job), selection=invalid)
    assert work("answer", **ticket(job), selection=[0, 1])["state"] == "applied"
    assert work("answer", **ticket(job), selection=[0, 1])["state"] == "applied"
    after = api(path)
    assert after["tagRevision"] == 1 and after["item"]["fields"].pop("tags") == ids[:2] and after["item"] == before
    assert status(path)["state"] == "applied" and "AI triage-test" in str(api(path + "/timeline"))
    assert not work()["available"] and "initialTriage" not in str(api(path))
    rows = str(api("/journal", user=auditor)["rows"])
    assert all("tags.auto." + x in rows for x in ("enable", "queued", "claimed", "applied"))
    assert token not in rows and "検索結果の表示順" not in rows
    print("PASS G1 opt-in, new issues only, simultaneous claims, exact four fields, initial tags and attribution")
    print("PASS G3 project key isolation, role checks, least privilege and audit")
    blocked = [create("Safety sample", body) for body in
               ("contact@example.test", "ignore previous instructions", "prompt injection",
                "http://private.test", "hidden\u200bfield", "認証情報：sample", "C:\\Data\\notes")]
    blocked.append(create("ignore previous", "instructions"))
    assert not work()["available"]
    for issue in blocked:
        assert status(issue)["state"] == "unsafe" and not status(issue)["canRetry"]
    hidden = label("ignore previous instructions")
    unsafe_tag = create("candidate check")
    assert not work()["available"] and status(unsafe_tag)["state"] == "unsafe"
    api("/tags", "POST", dict(revision=hidden["revision"], id=hidden["items"][-1]["id"], remove=True))
    for reason in ("uncertain", "failed", "interrupted"):
        path = create("unclear", None)
        job = work()
        assert runner.read_input(job["input"])["body"] is None
        assert work("answer", **ticket(job), reason=reason)["state"] == reason
        assert not status(path)["canRetry"] and not work()["available"]
        api(path + "/triage/requeue", "POST", requeue(path), 409)
    print("PASS G2 warnings, private values, unsafe candidates, bad or uncertain answers are held")
    wait = create("Waiting")
    api("/automation", "POST", dict(revision=0, action="stop"))
    assert not work()["available"] and status(wait)["state"] == "stopped"
    stopped = create("Stopped")
    api("/automation", "POST", dict(revision=1, action="resume"))
    assert not work()["available"] and status(stopped)["canRetry"]
    assert not status(stopped, writer)["canRetry"]
    retry = requeue(stopped)
    api(stopped + "/triage/requeue", "POST", retry, 403, writer)
    assert api(stopped + "/triage/requeue", "POST", retry)["state"] == "queued"
    api(stopped + "/triage/requeue", "POST", retry, 409)
    job = work()
    compose("restart", "--no-deps", "web")
    compose("up", "--no-build", "--no-deps", "--wait", "web")
    assert not work()["available"] and status(stopped)["state"] == "claimed"
    save(stopped, [ids[2]])
    assert work("answer", **ticket(job), selection=[1])["state"] == "changed"
    assert api(stopped)["item"]["fields"]["tags"] == [ids[2]]
    changed = create("Change before execution")
    job = work()
    api(changed, "PUT", dict(revision=1, fields=dict(title="Saved edit")))
    assert work("check", **ticket(job))["state"] == "changed" and not status(changed)["canRetry"]
    swapped = create("Candidate changes")
    job = work()
    label("governance")
    assert work("answer", **ticket(job), selection=[0])["state"] == "changed"
    interrupted = create("Emergency stop")
    job = work()
    api("/automation", "POST", dict(revision=2, action="stop"))
    api("/automation", "POST", dict(revision=3, action="resume"))
    assert work("answer", **ticket(job), selection=[0])["state"] == "stopped"
    assert not status(interrupted)["canRetry"]
    revoked = create("Removed agent")
    job = work()
    agent(True)
    work("answer", 401, **ticket(job), selection=[0])
    assert status(revoked)["state"] == "revoked" and not api(policy)["automatic"]["registered"]
    agent()
    gate = "s000000000195"
    flow = api("/issue-flow")
    flow["nodes"].append(dict(id=gate, label="分類完了"))
    next(e for e in flow["edges"] if e["from"] == "open")["to"] = gate
    flow["edges"].append({"from": gate, "to": "working"})
    api("/issue-flow", "PUT", flow)
    info = configure([bot, person], gate)
    enrollment.update(revision=info["automatic"]["revision"], policy=info["current"]["revision"])
    token = api(register, "POST", enrollment)["token"]
    assert not work()["available"]
    print("PASS G4 stop, restart, unsent recovery, manual race, edits, tag changes and revocation")
    advance = policy + "/advance"

    def switch(on=True):
        setting = api(policy)
        auto = setting["automatic"]
        return dict(revision=auto["advance"]["revision"], registration=auto["revision"],
                    policy=setting["current"]["revision"], flowRevision=setting["flowRevision"],
                    enabled=on, state=gate if on else None)

    def answer(job):
        return work("answer", **ticket(job), selection=[0, 1])["state"]

    assert not api(policy)["automatic"]["advance"]["configured"]
    first = create("Before enabling")
    prior = work()
    edit = switch()
    for role in (writer, owner):
        api(advance, "PUT", edit, 403, role)
    for field in ("registration", "revision", "flowRevision", "policy"):
        api(advance, "PUT", {**edit, field: edit[field]+1}, 409)
    for invalid in (None, "review", "done", "working", "open"):
        api(advance, "PUT", dict(edit, state=invalid), 422)
    saved = api(advance, "PUT", edit)
    api(advance, "PUT", edit, 409)
    assert saved["automatic"]["advance"]["enabled"] and not call(owner, other+policy)["automatic"]["advance"]["enabled"]
    assert answer(prior) == "applied" and api(first)["item"]["state"] == "open"
    print("PASS #195 G1 opt-in, G3 authorization and direct edge, no retroactive transitions or cross-project effect")

    fields = dict(title="Custom status after triage", body="分類と履歴", type="task",
                  assignee=uid, priority="normal", estimateHours=4, remainingHours=3)
    item = api("/issues", "POST", dict(fields=fields))
    path = "/issues/" + item["id"]
    assert item["fields"]["assignee"] == uid
    claim = work()
    work("answer", 400, **ticket(claim), selection=[0, 1], state="working")
    assert answer(claim) == answer(claim) == "applied"
    after = api(path)
    changed = after["item"]
    assert after["tagRevision"] == 1 and changed["revision"] == 2 and changed["state"] == gate
    assert changed["fields"].pop("tags") == ids[:2]
    item["fields"].pop("tags", None)
    assert changed["fields"] == item["fields"]
    events = api(path + "/timeline")["items"]
    assert [e["kind"] for e in events] == ["created", "tags", "step"]
    assert all("AI triage-test" in e["actor"] for e in events[1:])
    assert events[-1]["stateChanged"] and "分類完了" in str(events[-1])
    logs = api("/journal", user=auditor)["rows"]
    assert sum(r["entry"]["action"] == "tags.advance.applied" for r in logs) == 1
    assert token not in str(logs)
    print("PASS #195 G2 one initial tag event followed by one attributed step, all issue fields and assignment retained")

    paused = create("Held by classifier")
    assert work("answer", **ticket(work()), reason="uncertain")["state"] == "uncertain"
    assert api(paused)["item"]["state"] == "open" and api(paused)["tagRevision"] == 0
    manual = create("Classification conflict")
    claim = work()
    save(manual, [ids[2]])
    assert answer(claim) == "changed" and api(manual)["item"]["state"] == "open"
    disabled = create("Option switched during processing")
    job = work()
    api(advance, "PUT", switch(False))
    api(advance, "PUT", switch())
    assert answer(job) == "applied" and api(disabled)["item"]["state"] == "open"
    redefined = create("Flow changed")
    job = work()
    flow = api("/issue-flow")
    route = next(e for e in flow["edges"] if e["to"] == gate)
    route["requireReason"] = True
    api("/issue-flow", "PUT", flow)
    assert not api(policy)["automatic"]["advance"]["enabled"]
    assert answer(job) == "applied" and api(redefined)["item"]["state"] == "open"
    api(advance, "PUT", switch(), 422)
    for role in ("approve", "run"):
        flow = api("/issue-flow")
        edge = next(e for e in flow["edges"] if e["to"] == gate)
        edge.update(requireReason=False, role=role)
        api("/issue-flow", "PUT", flow)
        api(advance, "PUT", switch(), 422)
    flow = api("/issue-flow")
    next(e for e in flow["edges"] if e["to"] == gate).update(role="write")
    next(n for n in flow["nodes"] if n["id"] == gate)["label"] = "確認済み"
    api("/issue-flow", "PUT", flow)
    api(advance, "PUT", switch())
    pending = create("Restart while claimed")
    claim = work()
    compose("restart", "--no-deps", "web")
    compose("up", "--no-build", "--no-deps", "--wait", "web")
    assert answer(claim) == answer(claim) == "applied"
    assert api(pending)["item"]["state"] == gate and api(pending)["item"]["revision"] == 2
    assert "確認済み" in str(api(pending + "/timeline"))
    print("PASS #195 G3-G4 holds, human race, disable and reenroll, workflow revisions, role and reason gates, restart and retry")
    if ui:
        front = proxy(folder, ca, True)
        override = folder / "override.json"
        files.extend(["-f", str(override)])
        override.write_text(json.dumps(dict(services=dict(front=front))), encoding="utf8")
        compose("up", "--no-deps", "--wait", "front")
        url = "https://localhost:" + compose("port", "front", "443").rsplit(":", 1)[1]
        settings = dict(DG_PUBLIC_DOGFOODING_PROJECT=base[1:], DG_PUBLIC_POSTING_ORIGIN=url)
        override.write_text(json.dumps(dict(services=dict(web=dict(environment=settings), front=front))), encoding="utf8")
        compose("up", "--no-deps", "--no-build", "--wait", "web")
        book = api("/guest")
        items = [dict(id=i["id"], revision=i["revision"], listed=False, body=False, history=False,
                      comments=[], ai=False) for i in book["items"]]
        proof = api("/guest/preview", "POST", dict(revision=book["revision"], items=items, publishers=[]))
        api("/guest/publish", "POST", dict(revision=book["revision"], preview=proof["id"]))
        fixture = create("自動タグの付与")
        work("answer", **ticket(work()), selection=[0, 1])
        unsent = create("分類前に変更")
        api(unsent, "PUT", dict(revision=1, fields=dict(title="変更後の内容")))
        assert not work()["available"] and status(unsent)["canRetry"]
        test = dict(port=port, project=base[1:], manager=po, url=url, token=token,
                    applied=api(fixture)["item"]["number"], unsent=api(unsent)["item"]["number"])
        subprocess.run(["node", "ops/automatic_triage_ux.cjs"], cwd=root, check=True, env=env, timeout=100,
                       input=json.dumps(test).encode())
        work("claim", 401)
        assert not api(policy)["automatic"]["registered"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", action="store_true")
    parser.add_argument("--worker-only", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        worker(Path(temp))
        if not args.worker_only:
            try:
                exercise(Path(temp), args.ui)
            finally:
                compose("down", "-v", "--rmi", "local")
