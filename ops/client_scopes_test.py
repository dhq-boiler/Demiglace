"""#204 Exercise single-project scopes over REST and MCP with disposable accounts."""

import argparse
import json
import ssl
import subprocess
from uuid import uuid4

from access_test import project_api
from mcp_projects_test import compose, env, root
from integration_test import failed_run, integration_client


READ_TOOLS = {"get_trace", "list_issues", "get_issue", "get_recipe", "get_replay"}


def exercise(ui):
    compose("up", "--build", "--pull", "never", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
    key, call = project_api(compose, port, tls)
    http, rpc, tool = integration_client(port, tls)
    owner, developer = key("owner"), key("developer")
    a, b = [call(owner, "", "POST", dict(name=name))["id"] for name in ("Scope choices", "Read only")]

    def api(project, path, data=None, expect=200, *, user=developer, method=None):
        return call(user, f"/{project}/{path}", method or ("POST" if data is not None else "GET"),
                    data, expect)

    def grant(project, account, user, roles, *, sensitive=(), accept=True):
        revision = api(project, "members", user=owner)["revision"]
        api(project, "members/" + account, dict(revision=revision, roles=roles, sensitive=sensitive),
            204, user=owner, method="PUT")
        if accept:
            api(project, f"accept?revision={revision + 1}", expect=204, user=user, method="POST")

    def issue(project, scopes, expect=200, *, name="scope-test", **fields):
        return api(project, "clients", dict(name=name, scopes=scopes, minutes=60, **fields), expect)

    def revoke(project, client):
        api(project, "clients/" + client["id"], expect=204, method="DELETE")
        assert not any(row["id"] == client["id"] for row in api(project, "clients"))

    def no_access(token):
        http(token, "/issues", expect=401)
        rpc(token, "tools/list", expect=401)
        rpc(token, "tools/call", dict(name="list_issues", arguments={}), expect=401)

    grant(a, "developer", developer, ["read", "run", "write"])
    grant(b, "developer", developer, ["read"])
    directory = api(a, "issue-agents", user=owner)
    developer_id = next(row["id"] for row in directory["owners"] if row["account"] == "developer")
    agent = dict(name="assistant", agentName="assistant")
    api(a, "issue-agents", dict(revision=directory["revision"], owner=developer_id, name="assistant",
                                 permissions=["read", "run"]), user=owner, method="PUT")

    clients = {}
    for name, can_run, can_write_evidence in (
        ("read", False, False), ("run", True, False),
        ("evidence", False, True), ("both", True, True),
    ):
        scopes = ["read"]
        expected_tools = READ_TOOLS.copy()
        if can_run:
            scopes.append("run")
            expected_tools.update({"request_replay", "cancel_replay"})
        if can_write_evidence:
            scopes.append("evidence")
            expected_tools.add("register_evidence")
        issued = issue(a, scopes, name="scope-" + name)
        client, token = issued["client"], issued["token"]
        assert client["name"] == "scope-" + name
        assert client["scopes"] == scopes and not client.get("mcpGroup"), client
        assert {row["name"] for row in rpc(token, "tools/list")["tools"]} == expected_tools, name
        clients[name] = issued
    assert {row["id"]: row["scopes"] for row in api(a, "clients")} == {
        issued["client"]["id"]: issued["client"]["scopes"] for issued in clients.values()
    }
    print("PASS G1 four single-project scope sets persist and expose only their MCP tools", flush=True)

    before = [api(project, "clients") for project in (a, b)]
    for project in (a, b):
        for invalid in (None, [], ["run"], ["evidence"], ["run", "evidence"],
                        ["read", "read"], ["read", "manage"], ["read", "observe"]):
            issue(project, invalid, 400)
    for extra in (["run"], ["evidence"], ["run", "evidence"]):
        issue(b, ["read", *extra], 403)
    issue(a, ["read"], 403, name="assistant")
    issue(a, ["read"], 403, name="assistant", agentName="unknown")
    issue(a, ["read"], 403, name="unknown", agentName="unknown")
    issue(a, ["run"], 400, **agent)
    issue(a, ["read", "evidence"], 403, **agent)
    issue(a, ["read", "run", "evidence"], 403, **agent)
    assert [api(project, "clients") for project in (a, b)] == before
    limited = issue(b, ["read"])
    assert limited["client"]["scopes"] == ["read"]
    ai_read = issue(a, ["read"], **agent)
    ai_run = issue(a, ["read", "run"], **agent)
    for issued, scopes in ((ai_read, ["read"]), (ai_run, ["read", "run"])):
        assert issued["client"]["scopes"] == scopes and issued["client"]["agentName"] == "assistant"
        revoke(a, issued["client"])
    revoke(b, limited["client"])
    print("PASS G2 human and AI ceilings, invalid requests, and unchanged key lists after rejection", flush=True)

    item = api(a, "issues", dict(fields=dict(title="Synthetic replay", body="Scope fixture")), user=owner)["id"]
    base = f"issues/{item}/recipes"
    recipe = api(a, base + "/fixture", user=owner)
    api(a, base + "/draft", dict(recipe=recipe, generation=0), user=owner, method="PUT")
    version = api(a, base + "/publish", dict(generation=1), user=owner)
    replay = dict(issue=item, version=1, digest=version["digest"])
    read_token, run_token, evidence_token, both_token = (
        clients[name]["token"] for name in ("read", "run", "evidence", "both")
    )

    for token in (read_token, run_token, evidence_token, both_token):
        listed = http(token, "/issues")
        assert listed == tool(token, "list_issues", {}) and [row["id"] for row in listed["items"]] == [item]

    replay_request = dict(replay, requestId=str(uuid4()))
    for token in (read_token, evidence_token):
        http(token, "/replays", replay_request, 403)
        tool(token, "request_replay", replay_request, 403)

    batch = http(run_token, "/replays", replay_request)
    assert batch["state"] == "waiting"
    cancel_path = f"/replays/{batch['id']}/cancel"
    cancel_args = dict(batch=batch["id"])
    for token in (read_token, evidence_token, both_token):
        http(token, cancel_path, {}, 403)
        tool(token, "cancel_replay", cancel_args, 403)
    assert tool(run_token, "cancel_replay", cancel_args)["state"] == "cancelled"

    batch = tool(both_token, "request_replay", dict(replay, requestId=str(uuid4())))
    assert batch["state"] == "waiting"
    assert http(both_token, f"/replays/{batch['id']}/cancel", {})["state"] == "cancelled"
    batch = http(run_token, "/replays", dict(replay, requestId=str(uuid4())))
    run_id = failed_run(compose)
    finished = api(a, base + "/1/queue", user=owner)["batch"]
    assert finished["id"] == batch["id"] and finished["state"] == "failed"
    assert [row["id"] for row in finished["runs"]] == [run_id]

    marker = "synthetic-sensitive-" + str(uuid4())
    evidence = dict(batch=batch["id"], run=run_id, requestId=str(uuid4()), text=marker)
    for token in (read_token, run_token):
        http(token, "/evidence", evidence, 403)
        tool(token, "register_evidence", evidence, 403)
    receipt = http(evidence_token, "/evidence", evidence)
    assert tool(evidence_token, "register_evidence", evidence) == receipt
    second = dict(evidence, requestId=str(uuid4()), text=marker + "-both")
    other_receipt = tool(both_token, "register_evidence", second)
    assert http(both_token, "/evidence", second) == other_receipt
    assert receipt["file"] != other_receipt["file"]
    issue_view = http(read_token, f"/issues/{item}")
    assert marker not in json.dumps(issue_view)
    grant(a, "owner", owner, ["read", "write", "run", "approve", "manage", "environment"],
          sensitive=["log"], accept=False)
    for record, text in ((receipt, evidence["text"]), (other_receipt, second["text"])):
        assert (record["batch"], record["run"]) == (batch["id"], run_id)
        attachment = "attachments/" + record["file"]
        api(a, attachment, expect=403)
        assert api(a, attachment, user=owner) == text.encode("utf-8")

    waiting = tool(both_token, "request_replay", dict(replay, requestId=str(uuid4())))
    revoke(a, clients["both"]["client"])
    no_access(both_token)
    after = api(a, base + "/1/queue", user=owner)["batch"]
    assert after["id"] == waiting["id"] and after["state"] == "revoked"
    http(read_token, "/issues")
    for name in ("read", "run", "evidence"):
        revoke(a, clients[name]["client"])
        no_access(clients[name]["token"])
    print("PASS G4 REST and MCP authorization, replay cancellation, confidential evidence and revocation", flush=True)

    if ui:
        subprocess.run(["node", "ops/client_scopes_ux.cjs"], cwd=root, env=env, text=True,
                       input=json.dumps(dict(port=port, key=developer, a=a, b=b)), check=True, timeout=180)


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--ui", action="store_true", help="Run ops/client_scopes_ux.cjs after API checks")
    args = cli.parse_args()
    try:
        exercise(args.ui)
    finally:
        compose("down", "-v", "--rmi", "local")


if __name__ == "__main__":
    main()
