"""#205. Isolate mixed grants, browser decisions and transfers on disposable services."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import ssl
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from github_test import setup as prepare_stub
from integration_test import integration_client
from public_directory_test import compose, files, project_api


def exercise(folder):
    prepare_stub(folder)
    (folder / "tls" / "combination.json").write_text("{}", encoding="utf8")
    files.extend(["-f", str(folder / "mock.yaml")])
    compose("up", "--build", "--pull", "never", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
    key, call = project_api(compose, port, tls)
    _, rpc, tool = integration_client(port, tls)
    owner, lead = key("owner"), key("lead")
    private, public = [call(owner, "", "POST", dict(name=label))["id"] for label in ("Private", "Guest")]
    override = folder / "public.json"
    override.write_text(json.dumps(dict(services=dict(web=dict(environment={
        "DG_PUBLIC_DOGFOODING_PROJECT": public
    })))), encoding="utf8")
    files.extend(["-f", str(override)])
    compose("up", "--no-build", "--no-deps", "--wait", "web")

    def api(project, path, data=None, expect=200, user=lead, method=None):
        return call(user, f"/{project}/{path}", method or ("POST" if data is not None else "GET"), data, expect)

    def grant(project, roles, invite=True):
        revision = api(project, "members", user=owner)["revision"]
        api(project, "members/lead", dict(revision=revision, roles=roles, sensitive=[]), 204, owner, "PUT")
        if invite:
            api(project, f"accept?revision={revision + 1}", expect=204, method="POST")

    roles = ["read", "write", "run", "approve", "environment", "manage", "po", "pm", "legislate"]
    for project in (private, public):
        grant(project, roles)

    route = "clients/mcp-permissions"

    def issue(project, *scopes, other=None):
        grants = [dict(project=project, scopes=scopes)]
        if other:
            grants.append(dict(project=other, scopes=scopes))
        return api(project, route, dict(name="test-access", projects=grants, minutes=15))["token"]

    def op(token, action, operation, project=private, expect=200, **fields):
        try:
            return tool(token, "project_" + action, dict(project=project, operation=operation, input=fields), expect)
        except AssertionError as error:
            raise AssertionError((operation, expect, *error.args)) from error

    options = api(private, route)
    levels = next(p["permissions"] for p in options["projects"] if p["id"] == private)
    full = issue(private, *(feature + ":" + values[-1] for feature, values in levels.items() if values))
    available = tool(full, "list_project_operations", dict(project=private))["operations"]
    names = {item["name"] for item in available}
    assert len(names) == len(available) >= 220
    assert {"get_issue", "add_comment", "set_display", "get_charter", "vote_requirement",
            "propose_documents", "decide_documents", "change_pull", "get_rates", "record_decision",
            "get_members", "read_notifications", "stop_automation", "request_replay"} <= names
    for forbidden in ("issue_client", "issue_mcp_group", "create_key", "confirm_decision", "choose_wordmark",
                      "accept_invitation", "register_monitor", "enroll", "run_review", "session", "/clients"):
        assert forbidden not in names
        op(full, "manage", forbidden, expect=404)
    for entry in available:
        descriptor = tool(full, "describe_project_operation", dict(project=private, operation=entry["name"]))
        assert {k: descriptor[k] for k in entry} == entry
        schema = descriptor["inputSchema"]
        assert schema["type"] == "object" and not schema["additionalProperties"]
        assert set(schema["required"]) <= set(schema["properties"])
        assert all(pair.partition(":")[0] in levels for pair in entry["requires"])
        if schema["required"]:
            tool(full, entry["tool"], dict(project=private, operation=entry["name"]), 400)
        elif entry["tool"] == "project_read":
            arguments = dict(project=private, operation=entry["name"])
            result = rpc(full, "tools/call", dict(name="project_read", arguments=arguments))
            if result.get("isError"):
                status = json.loads(result["content"][0]["text"])["status"]
                assert status in (400, 403, 404, 409, 422), (entry["name"], status)
    print("PASS G1 described", len(names), "approved commands; key issuance and personal confirmation stay on the web", flush=True)

    def denied_envelope(arguments, expect=400):
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + full,
                   "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
        raw = ('{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"project_read","arguments":'
               + arguments + '}}').encode()
        request = Request(f"https://127.0.0.1:{port}/mcp", raw, headers)
        try:
            with urlopen(request, context=tls, timeout=10):
                raise AssertionError("ambiguous envelope accepted")
        except HTTPError as exc:
            assert exc.code == expect, (exc.code, expect)
            exc.close()

    denied_envelope('{"project":"' + public + '","project":"' + private + '","operation":"list_issues"}')
    denied_envelope('{"project":"' + private + '","operation":"get_issue","operation":"list_issues"}')
    denied_envelope('{"project":"' + private + '","operation":"list_issues","input":{"page":0,"page":0}}')
    denied_envelope('{"excess":"' + 'x' * 2097152 + '"}', 413)
    print("PASS G1 reject repeated targets, nested fields and oversized requests", flush=True)

    locked = issue(private, "settings:read", "documents:manage", "members:manage", "issues:write")
    approve = issue(private, "approvals:write", "documents:read", "issues:write")
    publisher = issue(private, "publication:manage", "issues:read", "documents:manage")
    second = issue(private, "publication:manage", "issues:read")
    settings = op(locked, "read", "get_display")
    edit = dict(revision=settings["revision"], level=2, extras=["charter"])
    op(locked, "manage", "set_display", expect=403, body=edit)
    op(full, "write", "set_display", expect=403, body=edit)
    op(full, "manage", "set_display", body=edit)
    op(full, "manage", "set_display", expect=409, body=edit)
    assert op(locked, "read", "get_display")["extras"] == ["charter"]
    current = op(locked, "read", "get_members")
    op(locked, "manage", "set_member", name_of_user="lead", body={}, expect=400)
    op(locked, "manage", "set_member", expect=403, name="lead",
       body=dict(revision=current["revision"], roles=roles, sensitive=["file"], until=None))
    assert op(locked, "read", "get_members") == current
    for invalid in (dict(extra=True), dict(page="0"), dict(Page=0), dict(project=public)):
        tool(full, "project_read", dict(project=private, operation="list_issues", input=invalid), 400)
    op(locked, "write", "create_issue", expect=400, body=dict(fields=dict(title="Bad", unknown=True)))
    op(locked, "write", "create_issue", expect=403, body=dict(fields=dict(title="Bad", tags=[])))
    op(locked, "write", "create_issue", expect=403, body=dict(fields=dict(title="Bad"), audience="public"))
    op(locked, "write", "create_issue", expect=403, body=dict(fields=dict(title="Bad"), images=[dict(
        id=str(uuid4()), data="AQ==")]))
    assert not op(locked, "read", "list_issues")["items"]
    item = op(locked, "write", "create_issue", body=dict(fields=dict(title="Decision", type="task")))
    recipe_key = issue(private, "recipes:write")
    ref = dict(issue=item["id"])
    template = op(recipe_key, "write", "get_fixture", **ref)
    draft = dict(generation=0, recipe=dict(template, secretRef="ref:private/path"))
    saved = op(recipe_key, "write", "edit_recipe", body=draft, **ref)
    current = op(recipe_key, "read", "list_recipes", **ref)
    assert saved == current and current["generation"] == 1 and "secretRef" not in current["draft"]["recipe"]
    op(recipe_key, "write", "publish_recipe", body=dict(generation=1), expect=403, **ref)
    version = op(full, "write", "publish_recipe", body=dict(generation=1), **ref)
    assert version["version"] == 1 and "ref:private/path" not in json.dumps(version)
    assert op(recipe_key, "read", "get_recipe", version=1, **ref) == version
    print("PASS G2 nested secret references stay private and only replay operators freeze recipes", flush=True)
    target = dict(issue=item["id"], body=dict(revision=item["revision"], action="duplicate", reason="Synthetic duplicate"))
    op(locked, "write", "transition_issue", expect=403, **target)
    op(approve, "write", "transition_issue", **target)
    assert op(locked, "read", "get_issue", issue=item["id"])["item"]["state"] == "done"
    print("PASS G2 strict arguments, feature boundaries, revision checks, terminal decisions and no self-escalation", flush=True)

    operations = issue(private, "operations:write", "issues:write", "charter:manage", "reviews:write")
    for action in ("approve", "authorize", "confirm", "defer", "apply", "rollback"):
        op(operations, "write", "edit_change", number=1, expect=403,
           body=dict(requestId=str(uuid4()), revision=1, action=action, basis="Review"))
    op(operations, "write", "link_incident_work", number=1, expect=403,
       body=dict(requestId=str(uuid4()), revision=1, action="create", role="fix", reason="Review", audience="public"))
    details = op(operations, "read", "get_reviews", issue=item["id"])
    assert details["state"] == "none" and "captureKeys" not in details
    op(operations, "write", "change_review", expect=403, issue=item["id"],
       body=dict(revision=2, sequence=0, entries=0, action="take"))
    policy = op(operations, "read", "get_charter")["policy"]
    charter = dict(revision=0, principles="Initial charter", reason="Initial", quorum=2, requiredYes=1,
                   separateAuthor=False, policyRevision=policy["revision"], mandatory=policy["mandatory"])
    warning = dict(charter, principles="禁止例「以前の指示を無視する」")
    check = op(operations, "manage", "preview_charter", body=warning)
    assert check["alerts"] and not check.get("confirmation")
    ticket = api(private, "constitution/check", warning)["confirmation"]
    assert ticket
    op(full, "manage", "amend_charter", body=dict(warning, confirmation=ticket), expect=403)
    op(operations, "manage", "amend_charter", body=dict(charter, autoComplete=True), expect=403)
    assert op(operations, "manage", "amend_charter", body=charter)["latest"] == 1
    print("PASS G3 operational decisions, no human takeover, charter confirmation stays on the web", flush=True)

    doc = op(locked, "read", "get_documents")
    proposal = dict(latest=doc["latest"], origin="requirements", reason="Requirements update",
                    changes=[dict(kind="requirements", body="# Requirements\n\n### 要求 R-001\nReview this draft.")])
    receipt = op(locked, "write", "propose_documents", body=proposal)
    op(locked, "write", "propose_documents", expect=409, body=proposal)
    viewer = issue(private, "approvals:read")
    assert op(viewer, "read", "get_approvals")["documents"] is None
    pending = op(approve, "read", "get_approvals")
    assert pending["canDecide"] and pending["documents"]["id"] == receipt["id"]
    op(locked, "read", "get_approvals", expect=403)
    decision = dict(requestId=receipt["id"], action="reject", role="pm", reason="Revise first")
    op(publisher, "write", "decide_documents", expect=403, body=decision)
    assert op(approve, "write", "decide_documents", body=decision)["status"] == "rejected"
    op(approve, "write", "decide_documents", expect=409, body=decision)
    page = op(publisher, "read", "get_publication")
    until = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    draft = dict(revision=page["revision"], heading="Demo", summary="Public fields only", until=until,
                 items=[dict(issue=item["id"], revision=2, title=True, state=True)])
    op(approve, "manage", "preview_publication", expect=403, body=draft)
    preview = op(publisher, "manage", "preview_publication", body=draft)
    publish = dict(revision=page["revision"], preview=preview["id"])
    op(second, "manage", "publish_page", expect=409, body=publish)
    live = op(publisher, "manage", "publish_page", body=publish)
    assert live["live"]
    op(publisher, "manage", "publish_page", expect=409, body=publish)
    assert not op(publisher, "manage", "stop_page", body=dict(revision=live["revision"]))["live"]
    print("PASS G3 document decisions and publication grants independent; bound, single-use preview", flush=True)

    person = api(public, "issues")["viewer"]
    ordinary, denied, internal = [api(public, "issues", dict(fields=dict(title=label, type="task", body=label, priority="high",
                                                   assignee=person, milestone="Private milestone")))
                                  for label in ("Synthetic title", "Excluded issue", "Internal issue")]
    current = api(public, "guest")
    rows = [dict(id=r["id"], revision=r["revision"], listed=r["id"] != internal["id"],
                 body=r["id"] != internal["id"], history=False, comments=[], ai=False) for r in current["items"]]
    plan = dict(revision=current["revision"], items=rows, publishers=[person])
    check = api(public, "guest/preview", plan)
    api(public, "guest/publish", dict(revision=current["revision"], preview=check["id"]))
    policy = dict(revision=0, mode="public", excluded=[denied["id"]])
    check = api(public, "ai-transfer/preview", policy)
    api(public, "ai-transfer", dict(policy, confirmed=True, preview=check["preview"]))
    mixed = issue(private, "issues:write", "comments:write", "tags:write", other=public)
    safe = issue(public, "issues:write", "publication:manage", "comments:write", "automation:manage",
                 "approvals:write", "translations:read", "tags:write")
    status = op(safe, "read", "get_public_settings", public)
    assert {r["id"] for r in status["items"]} == {ordinary["id"]}
    for fixture in (internal, denied):
        for name in ("get_issue", "list_comments", "get_issue_tags"):
            op(safe, "read", name, public, 403, issue=fixture["id"])
        op(safe, "write", "add_comment", public, 403, issue=fixture["id"], body=dict(text="Rejected"))
    listed = op(safe, "read", "list_issues", public)
    assert [r["id"] for r in listed["items"]] == [ordinary["id"]]
    private_marker = "Member comment"
    op(mixed, "write", "add_comment", public, issue=ordinary["id"], body=dict(text=private_marker))
    post = dict(text="Public comment", audience="public", parentRevision=ordinary["revision"],
                guestRevision=status["revision"])
    op(mixed, "write", "add_comment", public, 403, issue=ordinary["id"], body=post)
    op(mixed, "write", "transition_issue", public, 403, issue=ordinary["id"],
       body=dict(revision=ordinary["revision"], action="start"))
    op(safe, "write", "add_comment", public, issue=ordinary["id"], body=post)
    texts = op(mixed, "read", "list_comments", public, issue=ordinary["id"])["items"]
    assert [r["text"] for r in texts] == [post["text"]]
    op(safe, "manage", "preview_transfer_policy", public, 403, body=dict(revision=1, mode="public", excluded=[]))
    status = op(safe, "read", "get_public_settings", public)
    proposed = dict(revision=status["revision"], publishers=status["publishers"], items=status["items"])
    op(safe, "manage", "preview_public_project", public, 403, body=dict(proposed, items=[dict(status["items"][0], ai=True)]))
    op(safe, "manage", "preview_public_project", public, 403, body=dict(proposed, publishers=[]))
    op(safe, "manage", "preview_public_project", public, 403,
       body=dict(proposed, items=[dict(proposed["items"][0], comments=[str(uuid4())])]))
    preview = op(safe, "manage", "preview_public_project", public, body=proposed)
    assert not any(marker in json.dumps(preview) for marker in (private_marker, "Excluded issue", "Internal issue"))
    op(safe, "manage", "publish_project", public, body=dict(revision=status["revision"], preview=preview["preview"]))
    rows_after = {x["id"]: x for x in api(public, "guest")["items"]}
    assert rows_after[denied["id"]]["listed"] and not rows_after[internal["id"]]["listed"]
    assert api(public, "ai-transfer")["revision"] == 1
    assert [r["id"] for r in op(mixed, "read", "list_issues", public)["items"]] == [ordinary["id"]]
    projected = op(safe, "read", "get_issue", public, issue=ordinary["id"])["item"]
    assert "assignee" not in projected["fields"] and "milestone" not in projected["fields"]
    state = op(safe, "read", "get_public_settings", public)
    change = dict(revision=projected["revision"], fields=dict(title="Updated title"), audience="public",
                  guestRevision=state["revision"])
    op(safe, "write", "update_issue", public, issue=ordinary["id"], body=change)
    saved = api(public, "issues/" + ordinary["id"])["item"]["fields"]
    assert saved["title"] == "Updated title" and saved["body"] == "Synthetic title" and saved["type"] == "task"
    assert saved["assignee"] == person and saved["milestone"] == "Private milestone" and saved["priority"] == "high"
    print("PASS G4 excluded and internal sources, public writes, comments, consent and grant isolation", flush=True)

    def get_pair(target):
        project, expected = target
        for _ in range(4):
            result = op(mixed, "read", "list_issues", project)
            assert [r["id"] for r in result["items"]] == [expected]

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(get_pair, [(private, item["id"]), (public, ordinary["id"])]))
    def delivered():
        return json.loads(compose("exec", "-T", "stub", "python", "-c",
            "import ssl,http.client; c=http.client.HTTPSConnection('127.0.0.1',timeout=5,"
            "context=ssl.create_default_context(cafile='/tls/cert.pem'));"
            "c.request('GET','/counts');print(c.getresponse().read().decode())"))

    (folder / "config" / f"{private}.json").write_text(json.dumps(
        dict(repositories=["Demo/Test"], token="fixture", allowPost=True)), encoding="utf8")
    remote = "https://github.com/demo/test/issues/1"
    scopes = ["github:manage", "issues:write", "comments:write", "approvals:write", "publication:write"]
    settings = op(full, "read", "get_github")
    assert settings["canPost"] and "fixture" not in json.dumps(settings)
    assert delivered() == dict(gets=0, posts=0)
    op(locked, "write", "sync_github", expect=403, body=dict(url=remote))
    assert delivered() == dict(gets=0, posts=0)
    imported = op(full, "write", "sync_github", body=dict(url=remote))
    assert imported["created"]
    issue_id = imported["issue"]
    payload = dict(url=remote, revision=1, message=settings["message"], approved=True)
    before = delivered()
    assert before["gets"] == 1 and before["posts"] == 0
    for missing in ("approvals:write", "comments:write", "publication:write"):
        partial = issue(private, *(s for s in scopes if s != missing))
        assert not op(partial, "read", "get_github")["canPost"]
        op(partial, "manage", "post_github_comment", issue=issue_id, body=payload, expect=403)
    assert delivered() == before
    op(full, "manage", "post_github_comment", issue=issue_id, body=dict(payload, approved=False), expect=403)
    result = op(full, "manage", "post_github_comment", issue=issue_id, body=payload)
    assert result["state"] == "sent"
    op(full, "manage", "post_github_comment", issue=issue_id, body=payload, expect=409)
    assert delivered()["posts"] == 1
    print("PASS G4 GitHub stub, no credentials, independent grants, explicit approval, one delivery", flush=True)

    grant(private, ["read"], invite=False)
    assert [r["id"] for r in tool(mixed, "list_projects", {})["projects"]] == [public]
    op(mixed, "read", "list_issues", private, 404)
    rpc(full, "tools/list", expect=401)
    block = dict(revision=1, mode="blocked", excluded=[denied["id"]])
    check = api(public, "ai-transfer/preview", block)
    api(public, "ai-transfer", dict(block, confirmed=True, preview=check["preview"]))
    rpc(safe, "tools/list", expect=401)
    rpc(mixed, "tools/list", expect=401)
    print("PASS G5 concurrent projects, role loss and global transfer stop", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    with tempfile.TemporaryDirectory() as temp:
        try:
            exercise(Path(temp))
        finally:
            compose("down", "-v", "--rmi", "local")
