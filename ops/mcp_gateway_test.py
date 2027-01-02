"""#202, #205. Isolated TLS gateway with real, disposable project keys and no cloud access."""
import json
import os
from pathlib import Path
import re
import ssl
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from integration_test import integration_client
from public_directory_test import compose, files, project_api, proxy


def start_gateway(folder, ca):
    front = proxy(folder, ca, posting=True)
    cfg = folder / "default.conf"
    base = cfg.read_text("utf8")
    route = Path(__file__).with_name("mcp-gateway.nginx.conf").read_text("utf8")
    allow, limit = [line[2:] for line in route.splitlines()[:2]]
    assert allow == "~^NONE:/mcp$ 0;"
    route = route.replace("127.0.0.1:6511", "silverhamu:8443").replace("/opt/demiglace/upstream.pem", "/test/upstream.pem")
    config = base.replace("    default 1;", "    default 1;\n    " + allow)
    config = config.replace("server {", limit + "\nserver {")
    # Keep the pre-existing blanket rejection for non-exact requests, even with a certificate.
    config = config.rsplit("}", 1)[0] + r"""
    location ~* ^/(?:mcp|health|api/projects/(?:dispatch|recovery-alerts|runner))(?:/|$) { return 404; }
""" + route + "}\n"
    cfg.write_text(config, encoding="utf8")
    override = folder / "front.json"
    override.write_text(json.dumps(dict(services=dict(front=front))), encoding="utf8")
    files.extend(["-f", str(override)])
    compose("up", "--no-deps", "--no-build", "--wait", "front")
    compose("exec", "-T", "front", "nginx", "-t")
    gateway = compose("port", "front", "443").rsplit(":", 1)[1]
    guest = ssl.create_default_context(cafile=str(folder / "tls.crt"))
    member = ssl.create_default_context(cafile=str(folder / "tls.crt"))
    member.load_cert_chain(folder / "tls.crt", folder / "tls.key")
    return gateway, guest, member


def exercise(folder):
    image = os.environ.get("DG_MCP_WEB_IMAGE")
    if image:
        assert re.fullmatch(r"demiglace-web:main-[0-9a-f]{7}", image)
        conf = folder / "web.yaml"
        conf.write_text(f"services:\n  web:\n    build: !reset null\n    image: {image}\n", encoding="utf8")
        files.extend(["-f", str(conf)])
        compose("build", "silverhamu")
        compose("up", "--no-build", "--pull", "never", "--wait", "web")
    else:
        compose("up", "--build", "--wait", "web")
    ca = compose("exec", "-T", "web", "cat", "/vault/server.pem")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    key, call = project_api(compose, port, ssl.create_default_context(cadata=ca))
    owner = key("owner")
    project, sibling, other = [
        call(owner, "", "POST", dict(name=name))["id"] for name in ("Alpha", "Beta", "Private")
    ]
    clients = f"/{project}/clients"
    old = call(owner, clients, "POST", dict(name="single", minutes=20, scopes=["read"]))["token"]
    group = call(owner, clients + "/mcp-projects", "POST", dict(
        name="multi", minutes=20, projects=[dict(project=project, scopes=["read", "run"]),
                                          dict(project=sibling, scopes=["read"])]))
    token = group["token"]
    lifetime = dict(noExpiry=True) if os.environ.get("DG_MCP_GATEWAY_NO_EXPIRY") == "1" else dict(minutes=20)
    feature = call(owner, clients + "/mcp-permissions", "POST", dict(
        name="per-feature", **lifetime, projects=[dict(project=project, scopes=["issues:read"]),
                                                  dict(project=sibling, scopes=["comments:write"])]))
    restricted = feature["token"]
    for p, title in [(project, "FIRST"), (sibling, "SECOND"), (other, "HIDDEN")]:
        call(owner, f"/{p}/issues", "POST", dict(fields=dict(title=title)))
    gateway, guest, member = start_gateway(folder, ca)
    _, rpc, tool = integration_client(gateway, guest)

    def request(path, method, status, auth=None, headers=None, context=guest):
        fields = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        if auth:
            fields["Authorization"] = "Bearer " + auth
        fields.update(headers or {})
        body = b'{"jsonrpc":"2.0","method":"tools/list","id":1}' if method == "POST" else None
        req = Request("https://127.0.0.1:" + gateway + path, body, fields, method=method)
        try:
            response = urlopen(req, context=context, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            assert response.status == status, (path, method, response.status, status)
            data = response.read()
            assert all(value.encode() not in data for value in [token, old, owner, restricted])
            return data

    for invalid in (None, owner, "wrong", token[:-1], token + "0", token[:-1] + ("0" if token[-1] != "0" else "1")):
        request("/mcp", "POST", 401, invalid)
    request("/mcp", "POST", 401, context=member)
    request("/mcp", "POST", 200, token, context=member)
    init = rpc(token, "initialize", dict(protocolVersion="2025-06-18", capabilities={},
                                        clientInfo=dict(name="test", version="1")))
    assert "tools" in init["capabilities"]
    rpc(token, "notifications/initialized", expect=202)
    print("PASS G1 anonymous TLS transport, mandatory valid key, initialization and notification")
    assert {p["id"] for p in tool(token, "list_projects", {})["projects"]} == {project, sibling}
    assert "FIRST" in json.dumps(tool(old, "list_issues", {}))
    assert "SECOND" in json.dumps(tool(token, "list_issues", dict(project=sibling)))
    tool(token, "list_issues", {}, 400)
    tool(token, "list_issues", dict(project=other), 404)
    tool(token, "request_replay", dict(project=sibling), 403)
    print("PASS G2 legacy MCP, scoped project list, project requirement and per-project restrictions")
    grants = tool(restricted, "list_projects", {})["projects"]
    assert {p["id"]: p["scopes"] for p in grants} == {project: ["issues:read"], sibling: ["comments:write"]}
    assert all((p["expires"] is None) == bool(lifetime.get("noExpiry")) for p in grants)
    page = tool(restricted, "project_read", dict(project=project, operation="list_issues"))
    assert [i["title"] for i in page["items"]] == ["FIRST"]
    tool(restricted, "project_read", dict(project=sibling, operation="list_issues"), 403)
    tool(restricted, "project_read", dict(project=other, operation="list_issues"), 404)
    tool(restricted, "project_manage", dict(project=project, operation="get_members"), 403)
    tool(restricted, "list_issues", dict(project=project), 403)
    request("/mcp", "POST", 403, restricted, {"Origin": "https://example.invalid"})
    call(owner, clients + "/" + feature["client"]["id"], "DELETE", expect=204)
    assert [p["id"] for p in tool(restricted, "list_projects", {})["projects"]] == [sibling]
    for method in ("GET", "DELETE", "OPTIONS", "HEAD"):
        request("/mcp", method, 405, token)
    for path in ("/mcp/", "/mcp?arg=1", "/MCP"):
        request(path, "POST", 400, token)
        request(path, "POST", 404, token, context=member)
    request("/mcp", "POST", 403, token, {"Origin": "https://example.invalid"})
    request("/mcp", "POST", 401, headers={"Cookie": "session=synthetic", "X-Dispatch": "synthetic"})
    print("PASS G3 only exact POST, no query, other methods, browser origin or ambient credentials")
    call(owner, clients + "/" + group["client"]["id"], "DELETE", expect=204)
    assert [x["id"] for x in tool(token, "list_projects", {})["projects"]] == [sibling]
    tool(token, "list_issues", dict(project=project), 404)
    call(owner, f"/{sibling}/automation", "POST", dict(revision=0, action="stop"))
    rpc(token, "tools/list", expect=401)
    rpc(restricted, "tools/list", expect=401)
    print("PASS G4 local revocation and emergency stop enforced at the public endpoint")
    assert b"FIRST" not in request("/", "GET", 200, headers={"Accept": "text/html"})
    for path in ("/members.html", "/projects/", "/api/projects", "/api/integration/issues",
                 "/api/projects/dispatch", "/api/projects/recovery-alerts", "/api/projects/runner", "/health"):
        request(path, "GET", 400, old)
    request("/members.html", "GET", 200, context=member)
    request("/api/projects", "GET", 401, context=member)
    print("PASS G5 public directory unchanged, member certificate gate, worker and REST isolation")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    with tempfile.TemporaryDirectory() as temp:
        try:
            exercise(Path(temp))
        finally:
            compose("down", "-v", "--rmi", "local")
