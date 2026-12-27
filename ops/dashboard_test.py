"""Independent black-box acceptance test for G08 and A23."""
import base64
import hashlib
import json
from urllib.request import Request, urlopen
from uuid import UUID, uuid4


def exercise_dashboard(call, key, owner, port, tls):
    project = "/" + call(owner, "", "POST", dict(name="G08 A23 ダッシュボード"))["id"]
    dashboard = project + "/dashboard"
    requirements = project + "/requirements"
    tag = uuid4().hex[:6]

    def member(label, role):
        handle = f"a23_{label}_{tag}"
        token = key(handle)
        revision = call(owner, project + "/members")["revision"]
        call(owner, f"{project}/members/{handle}", "PUT",
             dict(roles=[role], sensitive=[], revision=revision), 204)
        call(token, f"{project}/accept?revision={revision + 1}", "POST", expect=204)
        return token

    council = [member("leg1", "legislate"), member("leg2", "legislate")]
    call(member("reader", "read"), dashboard, expect=403)
    call(member("auditor", "audit"), dashboard, expect=403)
    counters = (
        "required", "satisfied", "untested", "inconclusive", "failed",
        "returns", "interventions", "rework",
    )

    def summary(token, required, satisfied, percent):
        result = call(token, dashboard)
        for field in counters:
            assert type(result[field]) is int and result[field] >= 0, (field, result)
        for field in ("percent", "elapsedSeconds"):
            value = result[field]
            assert value is None or (type(value) in (int, float) and value >= 0), (field, result)
        assert (result["required"], result["satisfied"], result["percent"]) == (
            required, satisfied, percent,
        ), result
        assert isinstance(result["items"], list), result
        for item in result["items"]:
            assert item["kind"] in {"vote", "appeal", "reconsider", "resolve", "blocked"}, item
            UUID(item["id"])
        return result

    def vote_items(result):
        return {item["id"] for item in result["items"] if item["kind"] == "vote"}

    empty = summary(owner, 0, 0, None)
    assert all(empty[field] == 0 for field in counters), empty
    assert not empty["items"], empty
    summary(council[0], 0, 0, None)

    issue, untested_issue = [
        call(owner, project + "/issues", "POST", dict(fields=dict(title=title)))["id"]
        for title in ("合格する課題", "未試験の課題")
    ]
    issue_path = f"{project}/issues/{issue}"
    sessions = {}
    for role, permission in (("builder", "write"), ("supervisor", "write"), ("judge", "approve")):
        sessions[role] = call(member(role, permission), project + "/clients", "POST", dict(
            name=role, model="test-v1", minutes=5, scopes=["govern"], issue=issue,
        ))
    call(owner, issue_path + "/governance", "PUT", dict(
        **{role: session["client"]["id"] for role, session in sessions.items()},
        revision=1,
    ))

    voters = [voter["id"] for voter in call(council[0], requirements)["voters"]]
    proposal = dict(
        title="単一課題の受入", body="対象課題を独立試験する", acceptance="システム試験で合格",
        reason="A23", issues=[issue], voters=voters, vetoes=[], quorum=2,
        requiredYes=2, conflict=False, revision=0,
    )
    first = call(council[0], requirements, "POST", proposal)["id"]
    second = call(council[0], requirements, "POST", dict(
        proposal, title="複数課題の受入", issues=[issue, untested_issue],
    ))["id"]
    assert vote_items(summary(council[0], 0, 0, None)) == {first, second}

    for requirement in (first, second):
        for voter in council:
            result = call(voter, f"{requirements}/{requirement}/votes", "POST",
                          dict(revision=1, choice="yes", reason="賛成"))
        assert result["status"] == "approved", result
    assert not vote_items(summary(owner, 2, 0, 0))

    def integration(role, route, action, **args):
        request = Request(
            f"https://127.0.0.1:{port}/api/integration/{route}",
            json.dumps(dict(issue=issue, action=action, **args)).encode(),
            {"Authorization": "Bearer " + sessions[role]["token"], "Content-Type": "application/json"},
        )
        with urlopen(request, context=tls, timeout=10) as response:
            assert response.status == 200, (route, action, response.status)
            body = response.read()
            return json.loads(body) if body else None

    def revision():
        issue_detail = call(owner, issue_path)
        return issue_detail.get("revision") or issue_detail["item"]["revision"]

    integration("builder", "governance", "start", revision=revision(), reason="A23")
    basis = integration("judge", "judiciary", "basis")["basis"]
    checks = [dict(
        category="system", required=True, reason="受入に必要",
        procedure="対象の戻り値を確認", expected="1を返す",
    )]
    checks.extend(
        dict(category=category, required=False, reason="今回の対象外", procedure="", expected="")
        for category in (
            "unit", "integration", "regression", "ux", "accessibility",
            "performance", "security", "device",
        )
    )
    plan = integration("judge", "judiciary", "lock", basis=basis, checks=checks)["id"]
    def verify_build(source):
        trial = str(uuid4())
        order = integration(
            "supervisor", "work", "plan", revision=revision(), wbs="gov-do",
            tasks=["実装"], allowed=["src/"], denied=["src/private/"],
            seconds=100, maxAttempts=2, maxCalls=4, maxTokens=1000, maxYen=50,
        )
        order = integration("builder", "work", "claim", order=order["id"], version=order["version"])
        integration(
            "builder", "work", "submit", order=order["id"], version=order["version"],
            files=[dict(path="src/Target.cs", content=source)],
            selfTest="ok", tokens=20, yen=1, done=1,
        )
        integration("supervisor", "governance", "review", revision=revision(), reason="A23")
        artifact = integration("judge", "judiciary", "inspect", plan=plan)["artifact"]
        evidence = b"Run() returned 1"
        integration(
            "judge", "judiciary", "record", plan=plan, artifact=artifact, category="system",
            trial=trial, environment="local", observation="戻り値が1",
            counterexample="別インスタンスで再検証しても1", outcome="pass",
            evidence=base64.b64encode(evidence).decode(), digest=hashlib.sha256(evidence).hexdigest(),
        )
        return artifact, trial

    source = "public class Target { public int Run() => 1; }"
    artifact, trial = verify_build(source)
    for _ in range(2):
        verdict = integration("judge", "judiciary", "decide", plan=plan)
        assert verdict["status"] == "合格", verdict
        measured = summary(owner, 2, 1, 50)
        assert measured['untested']==1 and measured['interventions']==4
        assert measured['elapsedSeconds'] is not None and measured['yen']==1
        assert measured['completed']==1 and measured['rework']==0

    integration("judge", "governance", "return", revision=revision(), reason="同一項目を別ビルドで再試験")
    summary(owner, 2, 0, 0)
    new_artifact, new_trial = verify_build(source.replace("=> 1;", "{ return 1; }"))
    assert new_artifact != artifact and new_trial != trial
    repeat = integration("judge", "judiciary", "decide", plan=plan)
    assert repeat["status"] == "合格" and repeat["trials"] == [new_trial]
    assert verdict["trials"] == [trial]
    repeated = summary(owner, 2, 1, 50)
    assert repeated["returns"] == repeated["rework"] == 1
    print("PASS A23 distinct trial and artifact for same check leave coverage at 1/2")

    amended = call(council[1], f"{requirements}/{first}", "PUT",
                   dict(proposal, revision=1, body="新版の条件で受入を再検討する"))
    assert amended["status"] == "pending", amended
    result = summary(owner, 1, 0, 0)
    assert vote_items(result) == {first}, result
    assert proposal['title'] not in json.dumps(result, ensure_ascii=False)
    assert summary(council[0],1,0,0)['items'][0]['title']==proposal['title']
    print("PASS G08 A23 dashboard access, current requirements, coverage, and pending votes", flush=True)
