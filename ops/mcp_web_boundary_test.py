"""#205. Only account credentials may issue keys. A decision needs its decider's Web session."""
import json
from pathlib import Path
import ssl
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from integration_test import integration_client
from mcp_gateway_test import start_gateway
from public_directory_test import compose, project_api


def exercise(folder):
    compose("up", "--build", "--pull", "never", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    ca = compose("exec", "-T", "web", "cat", "/vault/server.pem")
    tls = ssl.create_default_context(cadata=ca)
    key, call = project_api(compose, port, tls)
    http, rpc, tool = integration_client(port, tls)
    owner, human = key("owner"), key("lead")
    alpha, beta = [call(owner, "", "POST", dict(name=label))["id"] for label in ("Alpha", "Beta")]
    roles = ["read", "write", "run", "approve", "environment", "manage", "po", "pm", "legislate"]
    for ref in (alpha, beta):
        path = f"/{ref}/members"
        v = call(owner, path)["revision"]
        call(owner, path + "/lead", "PUT", dict(revision=v, roles=roles, sensitive=[]), 204)
        call(human, f"/{ref}/accept?revision={v + 1}", "POST", expect=204)

    def post(path, headers, expected, body=None):
        req = Request(f"https://127.0.0.1:{port}/api/projects" + path,
                      data=json.dumps(body).encode() if body else None,
                      headers=dict(headers, **{"Content-Type": "application/json"}), method="POST")
        try:
            response = urlopen(req, context=tls, timeout=10)
        except HTTPError as exc:
            response = exc
        with response:
            assert response.status == expected, (path.rsplit("/", 1)[-1], expected, response.status)
            data = response.read()
            return response.headers, json.loads(data) if expected == 200 else None

    headers, sid = post("/session", {"Authorization": "Bearer " + human}, 200)
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    assert cookie.startswith("__Host-demiglace=")
    session = {"Authorization": "Session " + sid["id"], "Cookie": cookie}
    root = "/" + alpha
    issue = call(human, root + "/issues", "POST", dict(fields=dict(title="Synthetic WEB check")))
    people = call(human, root + "/issues")
    data = dict(requestId=str(uuid4()), revision=call(human, root + "/issues/" + issue["id"])["item"]["revision"],
                category="delegation", title="Control", context="Synthetic decision", options=[],
                answer="Single test", summary="Single test", consequences="Single execution only",
                proposer="Test", decider=people["viewer"], source="chat", sourceId="fixture",
                recordedBy="Harness", related=[], documents=[], commits=[], tests=[])
    record = call(human, root + "/issues/" + issue["id"] + "/decision-records", "POST", data)["number"]
    route = f"/decision-records/{record}/confirm"

    def row():
        entry, = call(human, root + f"/decision-records?number={record}")["items"]
        assert entry["number"] == record
        return entry

    issuance = {
        "/clients": dict(name="simple", scopes=["read"], minutes=30),
        "/clients/mcp-projects": dict(name="grouped", minutes=30,
                                      projects=[dict(project=p, scopes=["read"]) for p in (alpha, beta)]),
        "/clients/mcp-permissions": dict(name="granular", minutes=30,
                                         projects=[dict(project=alpha, scopes=["issues:read"])]),
    }
    feature_route = root + "/clients/mcp-permissions"
    options = call(human, feature_route)
    levels = next(p["permissions"] for p in options["projects"] if p["id"] == alpha)
    scopes = [feature + ":" + values[-1] for feature, values in levels.items() if values]
    assert "decisions:write" in scopes and "members:manage" in scopes
    full_body = dict(name="full", projects=[dict(project=alpha, scopes=scopes)], minutes=15)
    full = post(feature_route, session, 200, full_body)[1]["token"]
    assert full.startswith("dg2.")
    commands = tool(full, "list_project_operations", dict(project=alpha))["operations"]
    names = {item["name"] for item in commands}
    assert len(names) == len(commands) == 251 and "record_decision" in names
    tools = {item["name"] for item in rpc(full, "tools/list")["tools"]}
    assert {"project_read", "project_write", "project_manage"} <= tools

    def active():
        return [call(human, "/" + p + "/clients") for p in (alpha, beta)]

    def unchanged(clients):
        assert active() == clients
        current = row()
        assert current["confirmedAt"] is None and current["confirmedBy"] is None and current["canConfirm"]

    baseline = active()
    unchanged(baseline)
    # Excluding names from discovery alone would not test dispatch with a valid credential.
    cases = {
        "issue_client": dict(body=issuance["/clients"]),
        "issue_mcp_group": dict(body=issuance["/clients/mcp-projects"]),
        "issue_mcp_permissions": dict(body=issuance["/clients/mcp-permissions"]),
        "create_key": dict(body=issuance["/clients"]),
        "confirm_decision": dict(number=record),
    }
    assert len(cases) == 5
    for name, args in cases.items():
        assert name not in names and name not in tools
        tool(full, "describe_project_operation", dict(project=alpha, operation=name), 404)
        for mode in ("project_read", "project_write", "project_manage"):
            tool(full, mode, dict(project=alpha, operation=name, input=args), 404)
        unchanged(baseline)
    print("PASS G1 MCP full grants: 251 operations, descriptions 5 x 404, read/write/manage 15 x 404 with no issued keys or confirmation")
    restricted = {**issuance, route: None}
    assert len(restricted) == 4
    for path, data in restricted.items():
        call(full, root + path, "POST", data, 401)
    call(full, "/session", "POST", expect=401)
    http(full, "/issues", expect=401)
    unchanged(baseline)
    print("PASS G2 MCP token rejected from Web project API: 3 issuance routes, identity confirmation and session creation 401; integration REST 401")
    call(human, root + route, "POST", expect=403)
    post(root + route, {"Authorization": session["Authorization"]}, 401)
    unchanged(baseline)
    print("PASS G3 confirmation with only account bearer 403; session without cookie 401; both projects and decision unchanged")
    external, guest_tls, member_tls = start_gateway(folder, ca)
    _, open_call = project_api(compose, external, guest_tls)
    _, member_call = project_api(compose, external, member_tls)
    _, _, external_tool = integration_client(external, guest_tls)
    visible = external_tool(full, "list_project_operations", dict(project=alpha))["operations"]
    assert {item["name"] for item in visible} == names
    for name, args in cases.items():
        for mode in ("project_read", "project_write", "project_manage"):
            external_tool(full, mode, dict(project=alpha, operation=name, input=args), 404)
    for path, data in restricted.items():
        open_call(full, root + path, "POST", data, 400)
        open_call(human, root + path, "POST", data, 400)
        member_call(full, root + path, "POST", data, 401)
    member_call(human, root + route, "POST", expect=403)
    unchanged(baseline)
    print("PASS G4 local TLS gateway: MCP 15 x 404, 8 member requests without certificate 400, 4 with certificate and MCP key 401, confirmation with account alone 403; unchanged")
    web_keys = {}
    for path, data in issuance.items():
        result = post(root + path, session, 200, data)[1]
        assert result["token"] and result["client"]["id"]
        web_keys[path] = result["token"]
        assert row()["confirmedAt"] is None
    issued = active()
    assert len(web_keys) == len(set(web_keys.values())) == 3
    for kind, token in web_keys.items():
        if kind == "/clients":
            tool(token, "list_issues", {})
        else:
            assert alpha in {r["id"] for r in tool(token, "list_projects", {})["projects"]}
        for name, args in cases.items():
            params = args if kind == "/clients" else dict(args, project=alpha)
            tool(token, name, params, 403 if kind == "/clients/mcp-permissions" else 404)
        for path, data in restricted.items():
            call(token, root + path, "POST", data, 401)
            http(token, path, data or {}, expect=404)
        unchanged(issued)
    print("PASS G2 three valid key types: direct MCP calls 10 x 404 and 5 x 403, integration REST 12 x 404, project API 12 x 401, unchanged")
    # Prove the same requests are well formed and that the positive control persisted.
    post(root + route, session, 204)
    observed = row()
    assert observed["confirmedAt"] and observed["confirmedBy"] == observed["deciderName"]
    assert observed["data"]["decider"] == people["viewer"] and not observed["canConfirm"]
    print("PASS G3 Web session positive controls: 3 issuance routes 200, decision confirmation 204 and persisted")
    for path, data in issuance.items():
        another = member_call(human, root + path, "POST", dict(data, name="human-control"))
        assert another["client"]["id"] and another["token"]
    print("PASS G5 member certificate with personal account credential: 3 Web API issuance routes 200")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    with tempfile.TemporaryDirectory() as folder:
        try:
            exercise(Path(folder))
        finally:
            compose("down", "-v", "--rmi", "local")
