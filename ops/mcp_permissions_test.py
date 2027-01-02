"""#205 Exercise project and feature permissions on a disposable MCP server."""

import argparse
import json
import ssl
import subprocess
from uuid import uuid4

from access_test import project_api
from integration_test import integration_client
from mcp_projects_test import compose, env, root


READ_TOOLS = {"list_projects", "list_project_operations", "describe_project_operation", "project_read"}
WRITE_TOOLS = READ_TOOLS | {"project_write"}
ISSUE_READS = {"list_issues", "get_issue"}
ISSUE_WRITES = {"create_issue", "update_issue"}


def exercise(ui):
    compose("up", "--build", "--pull", "never", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
    key, call = project_api(compose, port, tls)
    http, rpc, tool = integration_client(port, tls)
    owner, developer, auditor = [key(name) for name in ("owner", "developer", "auditor")]

    def create_project(name):
        return call(owner, "", "POST", dict(name=name))["id"]

    a, b, hidden = [create_project(name) for name in ("Development", "Read only", "Outside selection")]

    def api(project, path, data=None, expect=200, *, user=developer, method=None):
        return call(user, f"/{project}/{path}", method or ("POST" if data is not None else "GET"), data, expect)

    def grant(project, account, user, roles):
        revision = api(project, "members", user=owner)["revision"]
        api(project, f"members/{account}", dict(revision=revision, roles=roles, sensitive=[]),
            204, user=owner, method="PUT")
        api(project, f"accept?revision={revision + 1}", expect=204, user=user, method="POST")

    grant(a, "developer", developer, ["read", "write"])
    grant(b, "developer", developer, ["read"])
    for project in (a, b):
        grant(project, "auditor", auditor, ["audit"])

    legacy = api(a, "clients", dict(name="legacy-single", scopes=["read"], minutes=60))
    legacy_multi = api(a, "clients/mcp-projects", dict(name="legacy-multi", minutes=60,
                                                     projects=[dict(project=p, scopes=["read"]) for p in (a, b)]))

    route = "clients/mcp-permissions"

    def selection(project, *scopes):
        return dict(project=project, scopes=list(scopes))

    def issue(projects, expect=200, *, user=developer, no_expiry=False):
        validity = dict(noExpiry=True) if no_expiry else dict(minutes=60)
        return api(a, route, dict(name="permission-test", projects=projects, **validity), expect, user=user)

    def revoke(project, client, *, user=developer, group=False):
        suffix = "/mcp-group" if group else ""
        api(project, f"clients/{client['id']}{suffix}", expect=204, user=user, method="DELETE")

    def projects(token):
        return {row["id"]: row for row in tool(token, "list_projects", {})["projects"]}

    def tool_names(token):
        return {row["name"] for row in rpc(token, "tools/list")["tools"]}

    def operations(token, project):
        result = tool(token, "list_project_operations", dict(project=project))
        return {row["name"] for row in result["operations"]}

    def invoke(token, level, project, operation, data, expect=200):
        return tool(token, f"project_{level}", dict(project=project, operation=operation, input=data), expect)

    def read(token, project, operation, data, expect=200):
        return invoke(token, "read", project, operation, data, expect)

    def write(token, project, operation, data, expect=200):
        return invoke(token, "write", project, operation, data, expect)

    audit_choices = api(a, route, user=auditor)
    assert all({k: v for k, v in p["permissions"].items() if v} == {"audit": ["read"]}
               for p in audit_choices["projects"])
    issue([selection(a, "issues:read")], 403, user=auditor)
    api(a, "clients", dict(name="legacy-audit", minutes=30, scopes=["read"]), 403, user=auditor)
    journal_key = issue([selection(a, "audit:read")], user=auditor)
    credential = journal_key["token"]
    assert operations(credential, a) == {"membership_revision", "get_journal", "export_journal"}
    assert read(credential, a, "get_journal", {})["project"] == a
    assert read(credential, a, "membership_revision", dict(revision=1))["action"]
    read(credential, a, "list_issues", {}, 403)
    read(credential, b, "get_journal", {}, 404)
    assert tool_names(credential) == READ_TOOLS
    revoke(a, journal_key["client"], user=auditor, group=True)
    rpc(credential, "tools/list", expect=401)
    restricted_admin = issue([selection(a, "audit:read")], user=owner)
    assert operations(restricted_admin["token"], a) == {"membership_revision"}
    read(restricted_admin["token"], a, "export_journal", {}, 403)
    revoke(a, restricted_admin["client"], user=owner)
    print("PASS G2 audit-only identity keeps its read-only scope. Admin cannot read audit exports", flush=True)

    catalog = api(a, route)
    features = {feature["id"]: feature for feature in catalog["features"]}
    assert {"issues", "comments", "members"} <= features.keys()
    assert len(features) == len(catalog["features"])
    for feature in features.values():
        assert all(isinstance(feature[field], str) and feature[field] for field in ("ja", "en", "helpJa", "helpEn"))
    choices = {row["id"]: row for row in catalog["projects"]}
    assert set(choices) == {a, b}
    assert choices[a]["name"] == "Development" and choices[b]["name"] == "Read only"
    for feature in ("issues", "comments"):
        assert {"read", "write"} <= set(choices[a]["permissions"][feature])
        assert choices[b]["permissions"][feature] == ["read"]
    assert "read" not in choices[a]["permissions"].get("members", [])

    issue_write = selection(a, "issues:write")
    comment_write = selection(a, "comments:write")
    project_read = selection(b, "issues:read")
    for invalid in ([], [project_read], [issue_write, issue_write], [selection(a)], [issue_write, selection(b)]):
        issue(invalid, 400)
    many_projects = [a, b, hidden] + [create_project(f"Selection {index}") for index in range(14)]
    many_grants = [selection(project, "issues:read") for project in many_projects]
    issue(many_grants, 400, user=owner)
    wide = issue(many_grants[:16], user=owner)
    assert set(projects(wide["token"])) == set(many_projects[:16])
    revoke(a, wide["client"], user=owner, group=True)

    issue_client = issue([issue_write])
    issue_token = issue_client["token"]
    assert issue_token.startswith("dg2.") and issue_client["client"]["mcpGroup"]
    assert set(projects(issue_token)) == {a}
    assert tool_names(issue_token) == WRITE_TOOLS
    print("PASS G1 authorized discovery and 1–16 explicit project selections", flush=True)

    before = [api(project, "clients") for project in (a, b)]
    for scopes in (["issues:write", "issues:write"], ["issues:read", "issues:write"], ["issues:wirte"],
                   ["unknown:read"], ["read"], ["read", "issues:write"]):
        issue([selection(a, *scopes)], 400)
    for scope in ("issues:write", "comments:write", "members:read"):
        issue([issue_write, selection(b, scope)], 403)
    issue([selection(a, "members:read")], 403)
    issue([selection(a, "tags:manage")], 403)
    issue([issue_write, selection(hidden, "issues:read")], 404)
    assert [api(project, "clients") for project in (a, b)] == before
    member_client = issue([selection(a, "members:read")], user=owner)
    member_token = member_client["token"]
    assert tool_names(member_token) == READ_TOOLS
    assert "get_members" in operations(member_token, a)
    read(member_token, a, "get_members", {})
    read(member_token, a, "list_issues", dict(page=0), 403)
    read(issue_token, a, "get_members", {}, 403)
    revoke(a, member_client["client"], user=owner, group=True)
    manager_client = issue([selection(a, "members:manage")], user=owner)
    manager_token = manager_client["token"]
    assert READ_TOOLS | {"project_manage"} <= tool_names(manager_token)
    read(manager_token, a, "get_members", {})
    read(manager_token, a, "list_issues", dict(page=0), 403)
    revoke(a, manager_client["client"], user=owner, group=True)
    print("PASS G2 spelling, duplicate and legacy scope rejection; personal permission ceilings", flush=True)

    comment_client = issue([comment_write], no_expiry=True)
    comment_token = comment_client["token"]
    assert projects(comment_token)[a].get("expires") is None
    assert tool_names(comment_token) == WRITE_TOOLS
    issue_ops = operations(issue_token, a)
    comment_ops = operations(comment_token, a)
    assert issue_ops.isdisjoint({"list_comments", "add_comment"})
    assert ISSUE_READS | ISSUE_WRITES <= issue_ops
    assert {"list_comments", "add_comment"} <= comment_ops
    assert comment_ops.isdisjoint(ISSUE_READS | ISSUE_WRITES)
    tool(issue_token, "describe_project_operation", dict(project=a, operation="create_issue"))
    tool(comment_token, "describe_project_operation", dict(project=a, operation="create_issue"), 403)
    tool(issue_token, "describe_project_operation", dict(project=a, operation="unknown_operation"), 404)

    creation = dict(body=dict(fields=dict(title="Synthetic issue", type="task")))
    write(comment_token, a, "create_issue", creation, 403)
    created = write(issue_token, a, "create_issue", creation)
    issue_id = created["id"]
    lookup = dict(issue=issue_id)
    marker = f"synthetic-comment-{uuid4()}"
    comment = dict(lookup, body=dict(text=marker))
    read(comment_token, a, "get_issue", lookup, 403)
    read(issue_token, a, "list_comments", lookup, 403)
    write(issue_token, a, "add_comment", comment, 403)
    assert marker not in [row["text"] for row in read(comment_token, a, "list_comments", lookup)["items"]]
    assert write(comment_token, a, "add_comment", comment)["id"]
    assert [row["text"] for row in read(comment_token, a, "list_comments", lookup)["items"]].count(marker) == 1
    update = dict(lookup, body=dict(revision=created["revision"], fields=dict(title="First edit", type="task")))
    write(comment_token, a, "update_issue", update, 403)
    edited = write(issue_token, a, "update_issue", update)
    stale = dict(lookup, body=dict(update["body"], fields=dict(title="Stale edit", type="task")))
    write(issue_token, a, "update_issue", stale, 409)
    detail = read(issue_token, a, "get_issue", lookup)
    item = detail["item"]
    assert edited["id"] == item["id"] == issue_id
    assert edited["revision"] == item["revision"] == created["revision"] + 1
    assert item["fields"]["title"] == "First edit"
    assert marker not in json.dumps(detail)
    print("PASS G3 independent issue and comment permissions, read inheritance, stale-revision conflict", flush=True)

    other_id = api(b, "issues", dict(fields=dict(title="Other project fixture", type="task")), user=owner)["id"]
    combined = [selection(a, "issues:write", "comments:read"), project_read]
    multi = issue(combined)
    multi_token = multi["token"]
    sibling, = [row for row in api(b, "clients") if row["mcpGroup"] == multi["client"]["mcpGroup"]]
    assert sibling["id"] != multi["client"]["id"]
    assert set(projects(multi_token)) == {a, b}
    assert tool_names(multi_token) == WRITE_TOOLS
    a_ops = operations(multi_token, a)
    b_ops = operations(multi_token, b)
    assert ISSUE_READS | ISSUE_WRITES | {"list_comments"} <= a_ops
    assert "add_comment" not in a_ops
    assert ISSUE_READS <= b_ops
    assert b_ops.isdisjoint(ISSUE_WRITES | {"list_comments", "add_comment"})
    assert marker in [row["text"] for row in read(multi_token, a, "list_comments", lookup)["items"]]
    write(multi_token, a, "add_comment", comment, 403)
    write(multi_token, b, "create_issue", creation, 403)
    write(multi_token, hidden, "create_issue", creation, 404)
    read(multi_token, b, "get_issue", lookup, 404)
    read(multi_token, a, "get_issue", dict(issue=other_id), 404)
    for name, arguments in (
        ("list_project_operations", {}),
        ("describe_project_operation", dict(operation="list_issues")),
        ("project_read", dict(operation="list_issues", input=dict(page=0))),
        ("project_write", dict(operation="create_issue", input=creation)),
    ):
        tool(multi_token, name, arguments, 400)
    for project, expected in ((a, issue_id), (b, other_id)):
        listed = read(multi_token, project, "list_issues", dict(page=0))
        assert [row["id"] for row in listed["items"]] == [expected] and listed["more"] is False
    http(multi_token, "/issues", expect=401)
    api(a, "members", expect=401, user=multi_token)

    compose("restart", "web")
    compose("up", "--wait", "--no-build", "web")
    assert set(projects(multi_token)) == {a, b}
    assert read(multi_token, a, "get_issue", lookup)["item"]["revision"] == edited["revision"]

    legacy_token = legacy["token"]
    legacy_multi_token = legacy_multi["token"]
    assert "list_issues" in tool_names(legacy_token) and "project_read" not in tool_names(legacy_token)
    assert [row["id"] for row in http(legacy_token, "/issues")["items"]] == [issue_id]
    assert [row["id"] for row in tool(legacy_token, "list_issues", {})["items"]] == [issue_id]
    assert set(projects(legacy_multi_token)) == {a, b}
    assert "list_issues" in tool_names(legacy_multi_token) and "project_read" not in tool_names(legacy_multi_token)
    assert [row["id"] for row in tool(legacy_multi_token, "list_issues", dict(project=b))["items"]] == [other_id]
    revoke(a, legacy["client"])
    revoke(a, legacy_multi["client"], group=True)

    revoke(a, multi["client"])
    assert set(projects(multi_token)) == {b}
    assert tool_names(multi_token) == READ_TOOLS
    read(multi_token, a, "list_issues", dict(page=0), 404)
    assert [row["id"] for row in read(multi_token, b, "list_issues", dict(page=0))["items"]] == [other_id]
    revoke(b, sibling, group=True)
    rpc(multi_token, "tools/list", expect=401)

    stopped_group = issue(combined)
    stopped = stopped_group["token"]
    api(a, "automation", dict(revision=0, action="stop"), user=owner)
    assert set(projects(stopped)) == {b}
    read(stopped, a, "list_issues", dict(page=0), 404)
    api(a, "automation", dict(revision=1, action="resume"), user=owner)
    assert set(projects(stopped)) == {b}
    rpc(issue_token, "tools/list", expect=401)
    rpc(comment_token, "tools/list", expect=401)
    remaining, = [row for row in api(b, "clients") if row["mcpGroup"] == stopped_group["client"]["mcpGroup"]]
    revoke(b, remaining, group=True)
    for project in (a, b):
        journal = api(project, "journal/export", user=auditor, method="POST")
        serialized = json.dumps(journal)
        assert not any(secret in serialized for secret in (multi_token, issue_token, comment_token, stopped, marker))
        entries = [row["entry"] for row in journal["rows"]]
        assert {entry["project"] for entry in entries} == {project}
        actions = {entry["action"] for entry in entries}
        assert {"client.issue", "client.revoke", "mcp.list_projects"} <= actions
        assert "mcp.project_read.list_issues" in actions
        if project == a:
            assert {"mcp.project_write.create_issue", "mcp.project_write.add_comment"} <= actions
    print("PASS G4 mixed grants, project isolation, restart, revocations, emergency stop and audit", flush=True)

    print("PASS G5 legacy single-project REST/MCP and multi-project MCP still work", flush=True)

    if ui:
        subprocess.run(["node", "ops/mcp_permissions_ux.cjs"], cwd=root, env=env, text=True,
                       input=json.dumps(dict(port=port, key=developer, a=a, b=b, owner=owner, auditor=auditor)), check=True, timeout=180)


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--ui", action="store_true", help="Run ops/mcp_permissions_ux.cjs after API checks")
    args = cli.parse_args()
    try:
        exercise(args.ui)
    finally:
        compose("down", "-v", "--rmi", "local")


if __name__ == "__main__":
    main()
