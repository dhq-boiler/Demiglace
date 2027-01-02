"""#202. Real Streamable HTTP on a disposable Web instance, no external MCP client."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
from uuid import UUID, uuid4

from access_test import project_api
from integration_test import exercise_integration, failed_run, integration_client

root = Path(__file__).resolve().parents[1]
env = dict(os.environ, DEMIGLACE_PORT="0", NODE_PATH=str(root / "artifacts/ui/node_modules"))
stack = "dgtest" + UUID(os.environ["DG_TEST_UUID"]).hex if "DG_TEST_UUID" in os.environ else "dgmcp" + uuid4().hex


def compose(*args, failure=False, stdin=None):
    result = subprocess.run(["docker", "compose", "-p", stack, *args], cwd=root, env=env,
                            text=True, stdout=subprocess.PIPE, input=stdin)
    assert (result.returncode != 0) == failure, args
    return result.stdout.strip()


def exercise():
    compose("up", "--build", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
    key, call = project_api(compose, port, tls)
    http, rpc, tool = integration_client(port, tls)
    owner, member, auditor = [key(n) for n in ("owner", "multi", "auditor")]

    def create(name):
        return call(owner, "", "POST", dict(name=name))["id"]

    a, b, hidden = [create(n) for n in ("同名の案件", "同名の案件", "対象外")]

    def api(project, path, data=None, expect=200, *, user=member, method=None):
        return call(user, "/" + project + "/" + path, method or ("POST" if data else "GET"), data, expect)

    def grant(project, name, account, roles, accept=True, until=None):
        rev = api(project, "members", user=owner)["revision"]
        api(project, "members/" + name, dict(revision=rev, roles=roles, sensitive=[], until=until), 204, user=owner, method="PUT")
        if accept:
            api(project, "accept?revision=" + str(rev+1), expect=204, user=account, method="POST")

    grant(a, "multi", member, ["read", "write", "run", "po"])
    grant(b, "multi", member, ["read"])
    grant(hidden, "multi", member, ["read"], False)
    grant(a, "auditor", auditor, ["audit"])
    grant(b, "auditor", auditor, ["audit"])
    first, second = [api(p, "issues", dict(fields=dict(title=t, body="synthetic body")), user=owner)["id"]
                     for p, t in [(a, "alpha"), (b, "beta")]]
    route = "clients/mcp-projects"
    full = dict(project=a, scopes=["read", "run", "evidence"])
    readonly = dict(project=b, scopes=["read"])

    def issue(projects, expect=200, *, user=member, **extra):
        body = dict(name="multi-test", minutes=60, projects=projects)
        return api(a, route, dict(body, **extra), expect, user=user)

    assert {p["id"]: p["scopes"] for p in api(a, route)} == {a: full["scopes"], b: ["read"]}
    api(a, route, expect=403, user=auditor)
    for bad in ([], [full], [full, full], [full, None], [readonly, dict(project=hidden, scopes=["read"])],
                [full, dict(readonly, scopes=["read", "govern"])], [full, dict(readonly, scopes=["read", "read"])],
                [full, dict(readonly, scopes=["run"])]):
        issue(bad, 400)
    issue([full, readonly], 400, minutes=0)
    issue([full, readonly], 400, minutes=1441)
    issue([full, readonly], 400, agentName="ignored")
    issue([full, dict(readonly, project=hidden)], 404)
    for scope in ("run", "evidence"):
        issue([full, dict(readonly, scopes=["read", scope])], 403)
    assert not api(a, "clients") and not api(b, "clients")
    result = issue([full, readonly])
    token = result["token"]
    group = result["client"]["mcpGroup"]
    cid = result["client"]["id"]
    sibling, = api(b, "clients")
    assert sibling["mcpGroup"] == group and sibling["id"] != cid
    rpc(token, "initialize", dict(protocolVersion="2025-06-18", capabilities={}, clientInfo=dict(name="test", version="1")))
    http(token, "/issues", expect=401)
    rpc(token + "x", "tools/list", expect=401)
    rpc("dg1." + cid.replace("-", "") + "." + token.split(".")[-1], "tools/list", expect=401)
    call(token, "/"+a+"/members", expect=401)

    def projects(secret=token):
        return {p["id"]: p for p in tool(secret, "list_projects", {})["projects"]}

    visible = projects()
    assert set(visible) == {a, b} and visible[a]["name"] == visible[b]["name"] == "同名の案件"
    assert visible[a]["scopes"] == full["scopes"] and visible[b]["scopes"] == ["read"]
    assert all(set(p) == {"id", "name", "scopes", "expires"} for p in visible.values())
    tools = {t["name"]: t for t in rpc(token, "tools/list")["tools"]}
    assert len(tools) == 9 and not tools["list_projects"]["inputSchema"].get("required")
    for name, spec in tools.items():
        if name != "list_projects":
            assert "project" in spec["inputSchema"]["required"]
            assert spec["inputSchema"]["properties"]["project"]["format"] == "uuid"
            tool(token, name, {}, 400)
    print("PASS G1 explicit selection, same-name projects, pending member, atomic issuance and schema")

    base = "issues/" + first + "/recipes"
    recipe = api(a, base + "/fixture", user=owner)
    api(a, base + "/draft", dict(recipe=recipe, generation=0), user=owner, method="PUT")
    version = api(a, base + "/publish", dict(generation=1), user=owner)
    args = dict(project=a, issue=first, version=1, requestId=str(uuid4()), digest=version["digest"])
    tool(token, "request_replay", dict(args, project=b), 403)
    batch = tool(token, "request_replay", args)
    assert tool(token, "request_replay", args) == batch
    assert tool(token, "cancel_replay", dict(project=a, batch=batch["id"]))["state"] == "cancelled"
    batch = tool(token, "request_replay", dict(args, requestId=str(uuid4())))
    run = failed_run(compose)
    evidence = dict(project=a, batch=batch["id"], run=run,
                    text="synthetic-sensitive", requestId=str(uuid4()))
    tool(token, "register_evidence", dict(evidence, project=b), 403)
    receipt = tool(token, "register_evidence", evidence)
    assert tool(token, "register_evidence", evidence) == receipt
    print("PASS G2 project scopes, same-key replay ownership and idempotent evidence")

    tool(token, "list_projects", dict(project=a), 400)
    for wrong in (None, False, 1, "", "同名の案件", "0"*32):
        tool(token, "list_issues", dict(project=wrong), 400)
    tool(token, "list_issues", dict(project=hidden), 404)
    tool(token, "list_issues", dict(project=a, unexpected=True), 400)
    tool(token, "get_issue", dict(project=b, issue=first), 404)
    tool(token, "get_issue", dict(project=a, issue=second), 404)
    def check(project):
        item, = tool(token, "list_issues", dict(project=project))["items"]
        assert item["id"] == (first if project == a else second)
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(check, [a, b] * 8))
    print("PASS G3 omitted, malformed, mixed and parallel project arguments")

    if "--ui" in sys.argv:
        subprocess.run(["node", "ops/mcp_projects_ux.cjs"], cwd=root, env=env, check=True, timeout=120,
                       text=True, input=json.dumps(dict(port=port, key=member, a=a, b=b, hidden=hidden)))

    def policy(mode):
        edit = dict(revision=api(a, "ai-transfer")["revision"], mode=mode, excluded=[])
        preview = api(a, "ai-transfer/preview", edit)
        api(a, "ai-transfer", dict(edit, confirmed=True, preview=preview["preview"]))

    policy("blocked")
    assert set(projects()) == {b}
    assert {p["id"] for p in api(b, route)} == {b}
    issue([readonly, full], 409)
    assert len(api(b, "clients")) == 1
    tool(token, "list_issues", dict(project=a), 404)
    policy("current")
    assert set(projects()) == {a, b}
    api(a, "clients/" + cid + "/mcp-group", expect=404, user=owner, method="DELETE")
    api(b, "clients/" + cid + "/mcp-group", expect=404, method="DELETE")
    queued = tool(token, "request_replay", dict(args, requestId=str(uuid4())))
    api(a, "clients/" + cid, expect=204, method="DELETE")
    queue = api(a, base + "/1/queue", user=owner)["batch"]
    assert queue["id"] == queued["id"] and queue["state"] == "revoked"
    assert set(projects()) == {b} and len(rpc(token, "tools/list")["tools"]) == 6
    tool(token, "list_issues", {}, 400)
    tool(token, "list_issues", dict(project=a), 404)
    api(b, "clients/" + sibling["id"] + "/mcp-group", expect=204, method="DELETE")
    rpc(token, "tools/list", expect=401)
    fresh = issue([full, readonly])["token"]
    grant(b, "multi", member, ["write"], False)
    assert set(projects(fresh)) == {a}
    api(a, "automation", dict(revision=0, action="stop"), user=owner)
    api(a, "automation", dict(revision=1, action="resume"), user=owner)
    rpc(fresh, "tools/list", expect=401)
    for p in (a, b):
        journal = api(p, "journal/export", user=auditor, method="POST")
        assert all(s not in json.dumps(journal) for s in [token, fresh, "synthetic-sensitive"])
        actions = {r["entry"]["action"] for r in journal["rows"]}
        assert {"client.issue", "mcp.list_projects", "mcp.list_issues", "client.revoke"} <= actions
        assert ("run.evidence" in actions) == (p == a)
    print("PASS G4 project block, local and group revocation, membership, emergency stop, separate audit")

    until = (datetime.now(timezone.utc) + timedelta(minutes=10)).replace(microsecond=0)
    grant(b, "multi", member, ["write"], False, until.isoformat())
    limited = issue([full, readonly])["token"]
    assert datetime.fromisoformat(projects(limited)[b]["expires"]) == until
    assert datetime.fromisoformat(projects(limited)[a]["expires"]) > until
    key("multi", "rotate")
    rpc(limited, "tools/list", expect=401)
    print("PASS G4 per-member lifetime cap and personal key rotation")

    many = [dict(project=p, scopes=["read"]) for p in [a,b,hidden]+[create("scope "+str(i)) for i in range(14)]]
    issue(many, 400, user=owner)
    wide = issue(many[:16], user=owner, minutes=1440)
    assert len(projects(wide["token"])) == 16
    compose("restart", "web")
    compose("up", "--wait", "--no-build", "web")
    assert set(projects(wide["token"])) == {p["project"] for p in many[:16]}
    api(a, "clients/"+wide["client"]["id"]+"/mcp-group", expect=204, user=owner, method="DELETE")
    rpc(wide["token"], "tools/list", expect=401)
    for i in range(16):
        single = api(b, "clients", dict(name="single"+str(i), minutes=30, scopes=["read"]), user=owner)
        assert "mcpGroup" not in single["client"]
    issue([full, readonly], 409, user=owner)
    assert not api(a, "clients", user=owner) and len(api(b, "clients", user=owner)) == 16
    tool(single["token"], "list_projects", {}, 404)
    print("PASS G5 restart persistence, full project capacity rejects the whole group")
    exercise_integration(call, compose, owner, key("api_reader"), key("api_auditor"), "/"+hidden, port, tls)
    print("PASS G5 maximum selection, REST and original single-project MCP regression")


if __name__ == "__main__":
    try:
        exercise()
    finally:
        compose("down", "-v", "--rmi", "local")
