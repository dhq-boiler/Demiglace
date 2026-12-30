"""First tag assignment and triage status in disposable projects with synthetic accounts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from access_test import project_api


def exercise(compose, override, old, ui):
    compose("up", "--build", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
    url = "https://127.0.0.1:" + port
    key, call = project_api(compose, port, tls)
    owner, writer, reader = key("owner"), key("triager"), key("reader")
    base = "/" + call(owner, "", "POST", dict(name="初回タグの試験"))["id"]
    other = "/" + call(owner, "", "POST", dict(name="独立したプロジェクト"))["id"]

    def api(path, method="GET", body=None, expect=200, user=owner):
        return call(user, base + path, method, body, expect)

    def grant(name, user, roles):
        n = api("/members")["revision"]
        api("/members/" + name, "PUT", dict(revision=n, roles=roles, sensitive=[]), 204)
        if any(p["id"] == base[1:] and p["grant"]["pending"] for p in call(user)["projects"]):
            api("/accept?revision=" + str(n + 1), "POST", expect=204, user=user)

    grant("triager", writer, ["write"])
    grant("reader", reader, ["read"])
    uid = api("/issues")["viewer"]
    wid = api("/issues", user=writer)["viewer"]
    rid = api("/issues", user=reader)["viewer"]
    bot = "ai:" + uid + ":tagbot"
    policy = "/tags/triage"
    agents = "/issue-agents"

    def manage_bot(permissions, remove=False):
        api(agents, "PUT", dict(revision=api(agents)["revision"], name="tagbot", owner=uid,
                                permissions=permissions, remove=remove))

    manage_bot(["read"])
    for n, label in enumerate(["feature", "frontend", "testing"]):
        catalog = api("/tags", "POST", dict(revision=n, label=label, color="#265795"))
    a, b, c = [t["id"] for t in catalog["items"]]
    foreign = call(owner, other + "/tags", "POST", dict(revision=0, label="other", color="#265795"))["items"][0]["id"]

    def create(title, tags=None, user=owner, status=200):
        fields = dict(title=title, body="合成の非公開本文")
        if tags is not None:
            fields["tags"] = tags
        result = api("/issues", "POST", dict(fields=fields), status, user)
        if status == 200:
            return "/issues/" + result["id"]

    def edit(path, selected, user=owner, status=200, title="Edited"):
        detail = api(path)
        fields = dict(detail["item"]["fields"], title=title, tags=selected)
        return api(path, "PUT", dict(revision=detail["item"]["revision"], tagRevision=detail["tagRevision"],
                                      fields=fields), status, user)

    def settings(targets, state=None):
        choice = api(policy)
        return dict(revision=choice["current"]["revision"], projectRevision=choice["projectRevision"],
                    directory=choice["directory"], targets=targets, enabled=bool(targets),
                    state=state, flowRevision=choice["flowRevision"])

    def apply(targets, state=None):
        return api(policy, "PUT", settings(targets, state))["current"]

    def tag_body(path, tags):
        d = api(path)
        return dict(revision=d["item"]["revision"], tagRevision=d["tagRevision"],
                    catalogRevision=api("/tags")["revision"], tags=tags)

    def tag(path, tags, user=owner, status=200):
        return api(path + "/tags", "PUT", tag_body(path, tags), status, user)

    def move(path, action, status=200):
        return api(path + "/transition", "POST", dict(revision=api(path)["item"]["revision"],
                   action=action, flowRevision=api("/issue-flow")["revision"]), status)

    if old:
        override.write_text(json.dumps(dict(services=dict(web=dict(image=old)))), encoding="utf-8")
    try:
        if old:
            compose("up", "--no-deps", "--no-build", "--pull", "never", "--wait", "web")
        legacy = create("Previously classified", [a])
        edit(legacy, [])
        assert api(legacy)["tagRevision"] == 0
        never = create("Never assigned")
        separate = create("Separate assignment")
        tag(separate, [b])
        tag(separate, [])
        existing = create("Existing tags", [a, b])
    finally:
        if old:
            override.unlink()
    if old:
        compose("up", "--no-deps", "--no-build", "--wait", "web")
    assert "canTriage" not in api("/tags") and not api(policy)["current"]["enabled"]
    flow = api("/issue-flow")
    gate = "s000000000173"
    flow["nodes"].append(dict(id=gate, label="トリアージ済"))
    step = next(edge for edge in flow["edges"] if edge["from"] == "open")
    step["to"] = gate
    flow["edges"].append({"from": gate, "to": "working"})
    api("/issue-flow", "PUT", flow)
    initial = api(policy)
    assert {t["key"] for t in initial["candidates"]} == {uid, wid, bot}
    assert {n["id"] for n in initial["states"]} == {gate, "working", "review"}
    for user in (writer, reader):
        api(policy, expect=403, user=user)
        api(policy, "PUT", settings([uid]), 403, user)
    for targets, status in [([rid], 422), ([wid, wid], 400), (["ai:" + wid + ":tagbot"], 422), ([], 400)]:
        api(policy, "PUT", dict(settings(targets), enabled=True), status)
    for state in ("open", "done", "s000000000999"):
        api(policy, "PUT", settings([uid], state), 422)
    spec = settings([wid, bot], gate)
    for field in ("revision", "projectRevision", "directory", "flowRevision"):
        api(policy, "PUT", {**spec, field: spec[field] + 1}, 409)
    assert api(policy, "PUT", spec)["current"]["revision"] == 1
    api(policy, "PUT", spec, 409)
    assert not api("/tags")["canTriage"] and api("/issues", user=writer)["tags"]["canTriage"]
    assert "canTriage" not in call(owner, other + "/tags")
    other_id = call(owner, other + "/issues", "POST", dict(fields=dict(title="Isolated", tags=[foreign])))["id"]
    for token in (owner, writer):
        create("No tags at creation", [a], token, 403)
    first = create("Human triage", [], writer)
    assert api(first)["needsInitialTags"] and not api(first)["item"]["fields"]["tags"]
    assert not any(row["title"] == "No tags at creation" for row in api("/issues")["items"])
    print("PASS G1 unconfigured project, tagless creation, eligibility, isolation and setting revisions")

    fresh_flow = api("/issue-flow")
    original = call(owner, other + "/issue-flow")
    api("/issue-flow", "PUT", dict(original, revision=fresh_flow["revision"]), 409)
    next(n for n in fresh_flow["nodes"] if n["id"] == gate)["label"] = "分類済み"
    api("/issue-flow", "PUT", fresh_flow)
    advance = "go:" + gate
    move(first, advance, 422)
    assert api(first)["item"]["state"] == "open"
    tag(first, [], owner)
    assert api(first)["tagRevision"] == 0
    tag(first, [a], owner, 403)
    tag(first, [a], reader, 403)
    edit(first, [a], owner, 403)
    tag(first, [foreign], writer, 422)
    tag(first, [a, a], writer, 400)
    assert api(first)["item"]["fields"]["title"] == "Human triage"
    assigned = tag(first, [a, b], writer)
    assert assigned["revision"] == 1 and assigned["tagRevision"] == 1 and set(assigned["tags"]) == {a, b}
    assert not api(first).get("needsInitialTags")
    tag(first, [], owner)
    assert move(first, advance)["state"] == gate
    tag(first, [b], owner)
    combined = create("Both fields")
    edit(combined, [b, c], writer)
    edit(combined, [], owner)
    tag(combined, [a])
    assert not api(combined).get("needsInitialTags")
    for path in (legacy, separate, existing):
        assert not api(path).get("needsInitialTags")
        tag(path, [c])
    tag(never, [a], owner, 403)
    assert api(never)["needsInitialTags"]
    print("PASS G2-G3 multiple tags, combined edits, exact status after rename, removal and historical assignments",
          "(upgraded)" if old else "(current image)")

    def integration(secret, data, action="options", status=200):
        path = "/mcp" if action == "mcp" else "/api/integration/triage/" + action
        request = Request(url + path, json.dumps(data).encode(), {"Authorization": "Bearer " + secret,
                          "Accept": "application/json, text/event-stream", "Content-Type": "application/json"})
        try:
            res = urlopen(request, timeout=15, context=tls)
        except HTTPError as e:
            res = e
        with res:
            assert res.status == status, (action, res.status, status)
            if status == 200:
                raw = res.read().decode()
                if raw.startswith(("data:", "event:")):
                    raw = next(line[5:] for line in raw.splitlines() if line.startswith("data:"))
                return json.loads(raw)

    def issue_key(path, status=200, **extras):
        request = dict(name="tagbot", agentName="tagbot", issue=path.split("/")[-1], scopes=["triage"], minutes=10)
        result = api("/clients", "POST", {**request, **extras}, status)
        if status == 200:
            return result["token"]

    def submit(secret, data, status=200):
        return integration(secret, data, "initial-tags", status)

    request = dict(issue=never.split("/")[-1])
    issue_key(first, 409)
    issue_key(other_id, 404)
    issue_key(never, 400, scopes=["read", "triage"])
    issue_key(never, 400, issue=None)
    issue_key(never, 403, agentName=None)
    issue_key(never, 403, agentName="other")
    ordinary = issue_key(never, scopes=["read"], issue=None)
    integration(ordinary, request, status=403)
    bot_key = issue_key(never)
    integration(bot_key, dict(issue=other_id), status=403)
    integration(bot_key, dict(issue=first.split("/")[-1]), status=403)
    options = integration(bot_key, request)
    assert set(options) == {"tags", "issue", "revision", "tagRevision", "catalogRevision"}
    assert {t["id"] for t in options["tags"]} == {a, b, c}
    assert "合成の非公開本文" not in str(options)
    mcp = dict(jsonrpc="2.0", id=1, method="tools/list", params={})
    tools = integration(bot_key, mcp, "mcp")["result"]["tools"]
    assert {t["name"] for t in tools} == {"get_tag_triage", "set_initial_tags"}
    args = dict(name="get_tag_triage", arguments=request)
    read = integration(bot_key, dict(mcp, method="tools/call", params=args), "mcp")["result"]
    assert json.loads(read["content"][0]["text"]) == options
    payload = dict(options, tags=[a, c])
    for invalid, status in [({"tags": []}, 400), ({"tags": [a, a]}, 400), ({"tags": [foreign]}, 422),
                            ({"tags": "feature"}, 400), ({"action": "start"}, 400), ({"tagRevision": 1}, 409),
                            ({"revision": 2}, 409), ({"catalogRevision": 0}, 409)]:
        submit(bot_key, {**payload, **invalid}, status)
    second_key = issue_key(never)
    saved = submit(bot_key, payload)
    assert saved["revision"] == 1 and saved["tagRevision"] == 1 and set(saved["tags"]) == {a, c}
    submit(bot_key, payload, 401)
    submit(second_key, payload, 401)
    assert "AI tagbot" in str(api(never + "/timeline"))
    assert api(never)["item"]["state"] == "open" and api(never)["item"]["revision"] == 1
    tag(never, [])
    issue_key(never, 409)
    issue = create("MCP write")
    bot_key = issue_key(issue)
    args = dict(name="set_initial_tags", arguments=dict(payload, issue=issue.split("/")[-1]))
    write = integration(bot_key, dict(mcp, method="tools/call", params=args), "mcp")["result"]
    assert json.loads(write["content"][0]["text"])["tagRevision"] == 1
    print("PASS G2 named AI, REST and MCP, single issue, minimal fields, no broad authority or key reuse")

    race = create("Concurrent first classification")
    body = tag_body(race, [b])
    bot_key = issue_key(race)
    post = dict(body, issue=race.split("/")[-1], tags=[c])

    def racing(ai):
        try:
            return submit(bot_key, post) if ai else api(race + "/tags", "PUT", body, user=writer)
        except AssertionError as conflict:
            expected = (401, 409) if ai else (409,)
            assert conflict.args[0][-2] in expected and conflict.args[0][-1] == 200, conflict
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(racing, [False, True]))
    assert sum(bool(result) for result in results) == 1
    assert api(race)["tagRevision"] == 1 and api(race)["item"]["revision"] == 1
    assert len([row for row in api(race + "/timeline")["items"] if row["kind"] == "tags"]) == 1
    api(race + "/tags", "PUT", body, 409, writer)
    integration(bot_key, dict(issue=race.split("/")[-1]), status=401)
    pending = create("Combined revocation")
    unused_key = issue_key(pending)
    edit(pending, [b], writer)
    integration(unused_key, dict(issue=pending.split("/")[-1]), status=401)
    switched = create("Reassignment")
    task = dict(issue=switched.split("/")[-1])
    old_key = issue_key(switched)
    apply([uid], gate)
    integration(old_key, task, status=401)
    issue_key(switched, 403)
    tag(switched, [b], writer, 403)
    apply([bot], gate)
    tag(switched, [b], owner, 403)
    old_key = issue_key(switched)
    manage_bot(["read"])
    integration(old_key, task, status=401)
    assert api(policy)["current"]["targets"] == [bot]
    old_key = issue_key(switched)
    manage_bot([], True)
    assert api(policy)["current"]["enabled"] and api(policy)["current"]["targets"] == []
    integration(old_key, task, status=401)
    tag(switched, [b], owner, 403)
    move(switched, advance, 422)
    manage_bot(["read"])
    issue_key(switched, 403)
    apply([wid, bot], gate)
    grant("triager", writer, ["read"])
    grant("triager", writer, ["write"])
    tag(switched, [a], writer, 403)
    apply([wid], gate)
    key("triager", "disable")
    assert not api(policy)["current"]["targets"]
    writer = key("triager", "rotate")
    tag(switched, [a], writer, 403)
    apply([bot], gate)
    old_key = issue_key(switched)
    api("/automation", "POST", dict(revision=0, action="stop"))
    integration(old_key, task, status=401)
    issue_key(switched, 409)
    api("/automation", "POST", dict(revision=1, action="resume"))
    apply([wid, bot], gate)
    print("PASS G4 reassignment, membership loss, disabled account, agent removal, stop and concurrent assignment")
    compose("restart", "web")
    compose("up", "--no-build", "--wait", "web")
    assert api(policy)["current"]["state"] == gate
    assert api(switched).get("needsInitialTags") and not api(never).get("needsInitialTags")
    move(switched, advance, 422)
    move(never, advance)
    apply([wid], None)
    assert move(switched, advance)["state"] == gate
    tag(switched, [a], owner, 403)
    apply([])
    tag(switched, [c], owner)
    create("Unrestricted", [a], writer)
    print("PASS G5 restart, removal of required status and return to original permissions")
    if ui:
        samples = [api(create("Triage UI " + str(n)))["item"] for n in range(2)]
        subprocess.run(["node", "ops/initial_tags_ux.cjs"], check=True, timeout=150,
                       input=json.dumps(dict(url=url, project=base[1:], owner=owner, writer=writer, wid=wid, bot=bot,
                                             gate=gate, other=other[1:], samples=samples)).encode(),
                       env=dict(os.environ, NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())))



    def elsewhere(path, method="GET", body=None):
        return call(owner, other + path, method, body)

    manager = dict(owner=uid, name="demiglace-pmo")
    developer = dict(owner=uid, name="developer")
    elsewhere(agents, "PUT", dict(manager, permissions=[], revision=0))
    elsewhere(agents, "PUT", dict(developer, permissions=["dispatch"], revision=1))
    elsewhere("/assignment-routes", "PUT", dict(revision=0, directory=2, pmo=manager,
                                                targets=dict(feature=developer)))
    queue = elsewhere(policy)
    elsewhere(policy, "PUT", dict(revision=0, directory=2, enabled=True, targets=[uid],
                                     projectRevision=queue["projectRevision"], flowRevision=0, state="working"))
    dispatch_key = elsewhere("/clients", "POST", dict(name="developer", agentName="developer", minutes=10,
                                                     scopes=["dispatch"]))["token"]

    def claim():
        req = Request(url + "/api/integration/assignment/claim", b"{}",
                      {"Content-Type": "application/json", "Authorization": "Bearer " + dispatch_key})
        with urlopen(req, context=tls, timeout=10) as response:
            return json.load(response)

    def queued(number):
        return elsewhere("/issues", "POST", dict(fields=dict(title="Queued " + str(number), type="feature",
                                                              assignee=uid, agentName="developer")))["id"]

    first_job, later_job = queued(1), queued(2)
    for job in [first_job, later_job]:
        status = elsewhere("/issues/" + job + "/assignment")
        assert status["state"] == "queued" and status["reason"] == "初回のタグ付け待ち"
    assert not claim()["available"]
    for job in [later_job, first_job]:
        elsewhere("/issues/" + job + "/tags", "PUT", dict(revision=1, tagRevision=0,
                                                          catalogRevision=1, tags=[foreign]))
        assert claim()["issue"] == job and not claim()["available"]
    print("PASS G4 queued work waits for first tags without blocking other ready issues")

    po = key("tagguardian")
    grant("tagguardian", po, ["po", "read", "write"])
    person = api("/issues", user=po)["viewer"]
    apply([wid, bot], gate)
    public = create("Public triage fixture")
    target = dict(issue=public.split("/")[-1])
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(
        DG_PUBLIC_DOGFOODING_PROJECT=base[1:]))))), encoding="utf-8")
    compose("up", "--no-build", "--no-deps", "--wait", "web")

    def publish(allow):
        state = api("/guest", user=po)
        picks = []
        for item in state["items"]:
            show = item["id"] == target["issue"]
            picks.append(dict(id=item["id"], revision=item["revision"], listed=show,
                              body=False, history=show, comments=[], ai=show and allow))
        plan = dict(revision=state["revision"], publishers=[person], items=picks)
        preview = api("/guest/preview", "POST", plan, user=po)
        api("/guest/publish", "POST", dict(revision=state["revision"], preview=preview["id"]), user=po)

    publish(False)
    issue_key(public, 403)
    publish(True)
    test_key = issue_key(public)
    integration(test_key, target)
    publish(False)
    integration(test_key, target, status=403)
    submit(test_key, dict(payload, **target), 403)
    assert api(public).get("needsInitialTags")
    publish(True)
    submit(issue_key(public), dict(payload, **target))
    with urlopen(url + "/public/dogfooding", context=tls, timeout=10) as response:
        html = response.read().decode()
        data = json.loads(html.split('<script id="guest-data" type="application/json">')[1].split("</script>")[0])
    assert len(data["items"]) == 1 and "feature" in str(data["items"])
    for private in ["tagbot", uid, wid, "needsInitialTags", "canTriage", "triageState", "classified", "合成の非公開本文"]:
        assert private not in str(data)
    assert "AI tagbot" in str(api(public + "/timeline"))
    print("PASS G5 guest consent checked at issuance and use, private actor and classification details excluded")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", action="store_true")
    parser.add_argument("--from-image", help="Optional locally available pre-triage Web image")
    args = parser.parse_args()
    test_uuid = os.environ.get("DG_TEST_UUID")
    name = "dgtest" + UUID(test_uuid).hex if test_uuid else "dgtriage" + uuid4().hex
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
