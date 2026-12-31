"""Assignment is optional only in the initial state when a project opts in."""
import json
import subprocess
import shutil
from pathlib import Path
from unfinished_test import browser_test, run_fixture


def exercise(compose, override, url, key, call):
    owner, judge, writer = (key(user) for user in ("owner", "judge", "author"))
    project, other = ["/" + call(owner, "", "POST", dict(name=n))["id"] for n in ("Responsibility", "Other")]

    def api(path, method="GET", body=None, expect=200, user=owner):
        return call(user, project + "/" + path, method, body, expect)

    def grant(name, roles, invite=None):
        rev = api("members")["revision"]
        api("members/" + name, "PUT", dict(roles=roles, sensitive=[], revision=rev), 204)
        if invite:
            api("accept?revision=" + str(rev + 1), "POST", expect=204, user=invite)

    grant("owner", ["read", "write", "approve", "manage", "po"])
    grant("judge", ["approve"], judge)
    grant("author", ["read", "write"], writer)
    uid = api("issues")["viewer"]
    person = api("issues", user=writer)["viewer"]
    triager, builder, pmo = ["ai:" + uid + ":demiglace-" + n for n in ("triage", "builder", "pmo")]
    for i, target in enumerate([triager, builder, pmo]):
        api("issue-agents", "PUT", dict(revision=i, owner=uid, name=target.split(":")[-1],
            permissions=["read"] if target == triager else []))
    api("assignment-routes", "PUT", dict(revision=0, directory=3, pmo=dict(owner=uid, name="demiglace-pmo"), targets={}))
    tag = api("tags", "POST", dict(revision=0, label="frontend", color="#31857a"))["items"][0]["id"]

    def path(item, suffix=""):
        return "issues/" + item["id"] + suffix

    def new(title, kind="task", tagged=True, **fields):
        item = api("issues", "POST", dict(fields=dict(type=kind, title=title, body="Keyboard support",
            remainingHours=1, **fields)))
        if tagged:
            api(path(item, "/tags"), "PUT", dict(revision=1, tagRevision=0, catalogRevision=1, tags=[tag]))
            return read(item)
        return item

    def read(item):
        return api(path(item))["item"]

    def step(item, action, user=owner, expect=200, **overrides):
        data = dict(revision=item["revision"], action=action, flowRevision=flow["revision"], reason="Synthetic")
        return api(path(item, "/transition"), "POST", {**data, **overrides}, expect, user)

    def put(item, fields, expect):
        data = dict(revision=item["revision"], fields=dict(fields, tags=None), handoffRevision=api(table)["current"]["revision"])
        return api(path(item), "PUT", data, expect)

    def action(item, actor):
        status = api(path(item, "/rechecks"), user=actor)
        return api(path(item, "/rechecks"), "POST", dict(action="take", revision=item["revision"],
            sequence=status["total"], entries=status["entries"]), user=actor)["reviewStage"]["id"]

    table = "assignee-flow"
    setting = table + "/requirement"
    gate = "s000000000abc"
    flow = api("issue-flow")
    completed = step(step(step(new("Legacy completion"), "start"), "review"), "complete")
    assert not completed["fields"].get("assignee")
    unowned = step(new("Legacy working issue"), "start")
    waiting = step(step(new("Legacy pending review"), "start"), "review")
    queue = api(path(waiting, "/rechecks"), "POST", dict(action="request", sequence=0, entries=0, revision=waiting["revision"]))
    assert queue["state"] == "pending"
    history = api(path(completed, "/timeline"))
    flow["nodes"][0]["label"] = "Inbox"
    flow["nodes"].append(dict(id=gate, label="Ready for work"))
    flow["edges"] = [e for e in flow["edges"] if e["from"] != "open"]
    flow["edges"] += [{"from": "open", "to": gate}, {"from": gate, "to": "working"}]
    flow = api("issue-flow", "PUT", dict(flow, reviewStages=dict(enabled=True, revision=0),
        aiCompletion=dict(revision=0, routes=[{"from": "working", "to": "review"}])))
    info = api("tags/triage")
    triage = api("tags/triage", "PUT", dict(revision=0, projectRevision=info["projectRevision"], directory=3,
        flowRevision=flow["revision"], state=gate, enabled=True, targets=[triager, uid]))["current"]
    go = "go:" + gate
    prior = step(new("Existing triaged work"), go)
    assert not prior["fields"].get("assignee")

    def edge(state, start, end, kind="task"):
        return {"state": state, "type": kind, "from": start, "to": end}

    routes = [edge("open", "", triager), edge(gate, triager, builder), edge("working", builder, pmo),
              edge("review", pmo, ""), edge("open", "", uid, "bug"), edge(gate, uid, person, "bug"),
              edge("working", person, "", "bug")]
    def save(edges):
        guide = api(table)
        return api(table, "PUT", dict(revision=guide["current"]["revision"], edges=edges, reviewHandoff=True,
            flowRevision=guide["flowRevision"], directory=guide["directory"], startReview=True))

    def change(enabled):
        guide = api(table)
        return dict(revision=guide["requirement"]["revision"], enabled=enabled, workflowRevision=guide["current"]["revision"],
                    flowRevision=guide["flowRevision"], directory=guide["directory"])

    guide = save(routes)
    assert guide["requirement"] == dict(revision=0, enabled=False)
    edit = change(True)
    api(setting, "PUT", edit, 403, writer)
    api(setting, "PUT", dict(edit, routes=[]), 400)
    api(setting, "PUT", {k: v for k, v in edit.items() if k != "enabled"}, 400)
    for field in ("revision", "directory", "workflowRevision", "flowRevision"):
        api(setting, "PUT", {**edit, field: edit[field] + 1}, 409)
    enabled = api(setting, "PUT", edit)
    assert enabled["requirement"] == dict(revision=1, enabled=True) and enabled["current"] == guide["current"]
    api(setting, "PUT", edit, 409)
    assert not call(owner, other + "/" + table)["requirement"]["enabled"]
    assert read(prior) == prior and api(path(completed, "/timeline")) == history
    api(path(unowned, "/progress"), "POST", dict(revision=unowned["revision"], text="No owner", remainingHours=0), 422)
    step(unowned, "review", expect=422)
    assert read(unowned) == unowned
    blocked = api(path(waiting, "/rechecks"), user=judge)
    assert blocked["state"] == "outdated" and blocked["assigneeBlocked"]
    assert not blocked["canTake"] and not blocked["canRequest"]
    blocked_timeline = api(path(waiting, "/timeline"))
    assert blocked_timeline["assigneeBlocked"] and not blocked_timeline["canRequest"]
    for verb, user in (("take", judge), ("request", owner)):
        api(path(waiting, "/rechecks"), "POST", dict(action=verb, entries=0, sequence=1, revision=waiting["revision"]), 422, user)
    assert read(waiting) == waiting
    print("PASS G1 a new rule cannot leave an unassigned review at the head of the queue")

    # The operator command must take the configured edge, without a temporary workflow edit.
    self_work = override.parent / "self-work.ps1"
    shutil.copyfile(Path(__file__).with_name("self-work.ps1"), self_work)
    (override.parent / "self-api.ps1").write_text("""
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$test=[Console]::In.ReadToEnd() | ConvertFrom-Json
if (([uri]$test.root).Host -ne '127.0.0.1'){throw 'local only'}
function Invoke-SelfProject([string]$Route,$Data=$null) {
    $params=@{Uri=($test.root+'/'+$Route);SkipCertificateCheck=$true;Headers=@{Authorization='Bearer '+$test.token}}
    if ($Data){$params.Method='POST'; $params.Body=$Data|ConvertTo-Json; $params.ContentType='application/json'}
    Invoke-RestMethod @params
}
function Get-SelfIssues(){(Invoke-SelfProject 'issues').items}
""", encoding="utf-8")
    subprocess.run(["pwsh", "-NoProfile", "-File", str(self_work), "Start", str(prior["number"])],
        input=json.dumps(dict(root=url+"/api/projects"+project, token=owner)).encode(), check=True, timeout=30)
    old = read(prior)
    assert old["revision"] == prior["revision"]+1 and old["fields"]["agentName"] == "demiglace-builder"
    print("PASS G1 manager, conflicts, project isolation, existing unassigned triage recovered without rewriting history")

    # The runner only supplies the tag choice, never the status or assignee.
    registration = api("tags/triage/automatic", "POST", dict(action="enroll", target=triager,
        policy=triage["revision"], revision=0, consent=True))
    api("tags/triage/advance", "PUT", dict(revision=0, registration=registration["revision"],
        policy=triage["revision"], flowRevision=flow["revision"], enabled=True, state=gate))
    external = new("Automatically classify this", tagged=False)
    bot = registration["token"]
    claim = api("triage-runner", "POST", dict(action="claim"), user=bot)
    assert claim["issue"] == external["id"]
    answer = dict(action="answer", issue=external["id"], request=claim["request"], selection=[0])
    for _ in range(2):
        assert api("triage-runner", "POST", answer, user=bot)["state"] == "applied"
    classified = read(external)
    assert classified["state"] == gate and classified["revision"] == 2
    assert classified["fields"]["agentName"] == "demiglace-triage" and classified["fields"]["tags"] == [tag]
    started = step(classified, "go:working", writer)
    step(classified, "go:working", expect=409)
    assert started["fields"]["agentName"] == "demiglace-builder" and started["state"] == "working"
    assert [x["kind"] for x in api(path(started, "/timeline"))["items"]] == ["created", "tags", "step", "step"]
    print("PASS G2 automatic tags and manual start each assign once in the same revision, retry is inert")

    manual = step(new("Manual triage", "bug"), go, writer)
    assert manual["fields"]["assignee"] == uid and not manual["fields"].get("agentName")
    human = step(manual, "go:working", writer)
    assert human["fields"]["assignee"] == person
    put(human, dict(human["fields"], assignee=None, agentName=""), 422)
    assert read(human) == human
    second = step(new("Batch A"), go)
    third = step(new("Batch B"), go)
    for ticket in (second, third):
        changed = step(ticket, "go:working", writer)
        assert changed["fields"]["agentName"] == "demiglace-builder"
        put(changed, dict(changed["fields"], assignee=None, agentName=""), 422)
        assert read(ticket) == changed
    print("PASS G2 human handoffs, repeated issue operations, unassignment prohibited despite an empty target")

    none = new("No matching route", "feature")
    step(none, go, expect=422)
    step(none, "unneeded", expect=422)
    assert read(none) == none
    ambiguous = step(new("No arbitrary choice"), go)
    save(routes + [edge(gate, triager, person)])
    step(ambiguous, "go:working", expect=422)
    step(ambiguous, "go:working", expect=409, handoffRevision=guide["current"]["revision"])
    step(ambiguous, "go:working", expect=409, requirementRevision=0)
    assert read(ambiguous) == ambiguous
    chosen = put(ambiguous, dict(ambiguous["fields"], agentName="demiglace-builder"), 200)
    assert step(chosen, "go:working")["fields"]["agentName"] == "demiglace-builder"
    revoked = step(new("Revoked assignee", "bug"), go)
    grant("author", ["read"])
    step(revoked, "go:working", expect=422)
    assert read(revoked) == revoked
    grant("author", ["read", "write"])
    missing = step(new("Missing builder"), go)
    save([e for e in routes if e["from"] != triager])
    step(missing, "go:working", expect=422)
    assert read(missing) == missing
    final = save(routes)
    print("PASS G3 no route, ambiguous candidates, revoked permissions, stale versions and explicit resolution")

    reviewed = api(path(started, "/progress"), "POST", dict(revision=started["revision"], text="Ready",
        remainingHours=0, flowRevision=flow["revision"], aiCompletionRevision=flow["aiCompletion"]["revision"]))
    assert reviewed["state"] == "review" and reviewed["fields"]["agentName"] == "demiglace-pmo"
    assert reviewed["reviewTransfer"]["implementerAgent"] == "demiglace-builder"
    for flag in (False, True):
        assert api(setting, "PUT", change(flag))["current"] == final["current"]
        status = api(path(waiting, "/rechecks"))
        assert status["state"] == "outdated" and status["assigneeBlocked"] == flag
        if not flag:
            retry = dict(action="request", sequence=1, entries=0, revision=waiting["revision"])
            assert api(path(waiting, "/rechecks"), "POST", retry)["state"] == "pending"
            assert api(path(waiting, "/rechecks"))["state"] == "pending"
    returned = step(reviewed, "return", judge, reviewId=action(reviewed, judge))
    assert returned["state"] == "working" and returned["fields"]["agentName"] == "demiglace-builder"
    again = step(returned, "review")
    done = step(again, "complete", judge, reviewId=action(again, judge))
    assert done["state"] == "done" and done["fields"]["agentName"] == "demiglace-pmo"
    assert step(done, "reopen")["fields"]["agentName"] == "demiglace-builder"
    assert api(path(completed, "/timeline")) == history
    reopened = step(completed, "reopen")
    assert reopened["fields"]["agentName"] == "demiglace-builder" and reopened["revision"] == completed["revision"] + 1
    assert api(path(completed, "/timeline"))["items"][:-1] == history["items"]
    print("PASS G4 zero remaining, PMO transfer, independent review, return, completion and reopen keep history")
    ui = new("Keyboard assignment")
    compose("restart", "web")
    compose("up", "--no-build", "--wait", "web")
    assert api(table)["requirement"] == dict(enabled=True, revision=3)
    assert api(table)["current"] == final["current"]
    print("PASS G4 setting and handoffs persist across a web restart")
    browser_test("assignee_requirement_ux.cjs", url=url, project=project[1:], key=owner, writer=writer, gate=gate,
                 issue=ui["number"], task=started["number"], waiting=waiting["number"])
    assert api(table)["requirement"]["enabled"] and not call(owner, other + "/" + table)["requirement"]["enabled"]
    assert api(table)["current"] == final["current"]

    # A first-tag gate can also be at the start of work, with the triager and implementer distinct.
    project = "/" + call(owner, "", "POST", dict(name="Direct start"))["id"]
    grant("owner", ["read", "write", "manage", "po"])
    grant("author", ["read", "write"], writer)
    flow = api("issue-flow")
    tag = api("tags", "POST", dict(revision=0, label="direct", color="#31857a"))["items"][0]["id"]
    info = api("tags/triage")
    api("tags/triage", "PUT", dict(revision=0, projectRevision=info["projectRevision"], directory=0,
        flowRevision=flow["revision"], state="working", enabled=True, targets=[uid]))
    api(table, "PUT", dict(revision=0, edges=[edge("open", "", person)], flowRevision=flow["revision"], directory=0))
    api(setting, "PUT", change(True))
    direct = step(new("Assigned when work starts"), "start")
    assert direct["state"] == "working" and direct["fields"]["assignee"] == person
    print("PASS G3 a tag gate at work start honors the direct assignment to a distinct implementer")


if __name__ == "__main__":
    run_fixture(exercise)
