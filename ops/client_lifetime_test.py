"""#203. Exercise key lifetimes with disposable accounts and optionally a pinned older Web image."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import ssl
import subprocess
import tempfile
import time
from uuid import uuid4

from integration_test import integration_client
from public_directory_test import compose, env, files, project_api, root


def exercise(folder, legacy, ui):
    def connect():
        port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
        tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
        return port, *project_api(compose, port, tls), *integration_client(port, tls)

    def api(project, path, data=None, expect=200, *, user=None, method=None):
        return call(user or member, "/" + project + "/" + path,
                    method or ("POST" if data is not None else "GET"), data, expect)

    def grant(project, name, account, roles, *, accept=True, until=None):
        rev = api(project, "members", user=owner)["revision"]
        api(project, "members/" + name, dict(revision=rev, roles=roles, sensitive=[], until=until),
            204, user=owner, method="PUT")
        if accept:
            api(project, "accept?revision=" + str(rev+1), expect=204, user=account, method="POST")

    def group(lifetime, status=200, name="team", projects=None):
        return api(a, "clients/mcp-projects", dict(name=name, projects=projects or [full, read], **lifetime), status)

    def listed(key):
        return {p["id"]: p for p in tool(key, "list_projects", {})["projects"]}

    def revoke(project, result, all_projects=False):
        suffix = "/mcp-group" if all_projects else ""
        api(project, "clients/" + result["client"]["id"] + suffix, expect=204, method="DELETE")

    def restart():
        compose("restart", "web")
        compose("up", "--no-build", "--wait", "web")

    def now():
        return datetime.now(timezone.utc)

    compose("build", "silverhamu", "web")
    if legacy:
        assert re.fullmatch(r"sha256:[a-f0-9]{64}", legacy)
        spec = folder / "old.yaml"
        spec.write_text('services:\n  web:\n    build: !reset null\n    image: ' + json.dumps(legacy) + '\n')
        files.extend(["-f", str(spec)])
    compose("up", "--no-build", "--pull", "never", "--wait", "web")
    port, key, call, http, rpc, tool = connect()
    owner, member, auditor = [key(n) for n in ("owner", "developer", "auditor")]
    a, b, c = [call(owner, "", "POST", dict(name=name))["id"] for name in ("First", "Second", "Short")]
    grant(a, "developer", member, ["read", "run", "write"])
    grant(b, "developer", member, ["read"])
    grant(a, "auditor", auditor, ["audit"])
    full = dict(project=a, scopes=["read", "run", "evidence"])
    read = dict(project=b, scopes=["read"])
    old_single = api(a, "clients", dict(name="old", scopes=["read"], minutes=60))
    old_group = group(dict(minutes=1440), name="old-team")
    original = [api(p, "clients") for p in (a, b)]
    original_group = listed(old_group["token"])
    if legacy:
        del files[-2:]
        compose("up", "--force-recreate", "--no-build", "--no-deps", "--wait", "web")
        port, key, call, http, rpc, tool = connect()
        assert [api(p, "clients") for p in (a, b)] == original
        assert listed(old_group["token"]) == original_group
        assert http(old_single["token"], "/issues") == tool(old_single["token"], "list_issues", {})
        print("PASS G1 earlier release keys keep the same deadlines and access after upgrade")

    single = dict(name="personal", scopes=full["scopes"])
    forever = dict(noExpiry=True)
    for minutes in (1, 1440):
        before = now()
        finite = api(a, "clients", dict(single, minutes=minutes, noExpiry=False))
        issued = datetime.fromisoformat(finite["client"]["expires"]) - timedelta(minutes=minutes)
        assert before-timedelta(seconds=2) <= issued <= now()+timedelta(seconds=2)
        revoke(a, finite)
        http(finite["token"], "/issues", expect=401)
    personal = api(a, "clients", dict(single, **forever))
    shared = group(forever)
    for issued in (personal, shared):
        assert issued["client"]["expires"] is None
    assert len(listed(shared["token"])) == 2
    assert all(row["expires"] is None for row in listed(shared["token"]).values())
    assert http(personal["token"], "/issues") == tool(personal["token"], "list_issues", {})
    assert len(rpc(personal["token"], "tools/list")["tools"]) == 8
    http(shared["token"], "/issues", expect=401)
    assert all(row in api(p, "clients") for p, rows in zip((a,b), original) for row in rows)
    print("PASS G1 explicit opt-in, finite boundaries, single REST/MCP and multi-project MCP")

    directory = api(a, "issue-agents", user=owner)
    who = next(row["id"] for row in directory["owners"] if row["account"] == "developer")
    agent = dict(name="assistant", scopes=["read"], agentName="assistant")
    api(a, "issue-agents", dict(revision=directory["revision"], owner=who, name=agent["name"],
                                permissions=["read"]), user=owner, method="PUT")
    before = [api(p, "clients") for p in (a, b)]
    for invalid in ({}, dict(minutes=None), dict(noExpiry=False), dict(noExpiry="true"),
                    dict(minutes=0), dict(minutes=1441), dict(minutes=-1),
                    *(dict(noExpiry=True, minutes=n) for n in (0, 1, 1440, -1))):
        api(a, "clients", dict(single, **invalid), 400)
        group(invalid, 400)
    api(a, "clients", dict(agent, **forever), 400)
    api(a, "clients", dict(agent, minutes=60, **forever), 400)
    api(a, "clients", dict(name="assistant", scopes=["read"], **forever), 400)
    group(forever, 400, name="assistant", projects=[read, full])
    for scope in ("observe", "govern", "impact", "explain", "inspect", "translate",
                  "dispatch", "handoff", "moderate", "triage"):
        api(a, "clients", dict(agent, scopes=[scope], **forever), 400)
    api(a, "clients", dict(single, scopes=["observe"], batch=str(uuid4()), run=str(uuid4()), **forever), 400)
    api(a, "clients", dict(single, scopes=["govern"], issue=str(uuid4()), model="test", **forever), 400)
    api(a, "clients", dict(single, issue=str(uuid4()), **forever), 400)
    group(forever, 403, projects=[full, dict(read, scopes=["read", "run"])])
    assert [api(p, "clients") for p in (a, b)] == before
    bot = api(a, "clients", dict(agent, minutes=60))
    assert datetime.fromisoformat(bot["client"]["expires"]) > now()
    disposable = api(a, "clients", dict(single, **forever))
    revoke(a, disposable)
    http(disposable["token"], "/issues", expect=401)
    rpc(disposable["token"], "tools/list", expect=401)
    print("PASS G2 no implicit extension, invalid durations, agent names and dedicated scopes rejected atomically")

    until = (now()+timedelta(minutes=15)).replace(microsecond=0)
    grant(b, "developer", member, ["read"], accept=False, until=until.isoformat())
    assert set(listed(shared["token"])) == {a}
    limited = api(b, "clients", dict(name="limited", scopes=["read"], **forever))
    capped = group(forever, name="capped")
    targets = listed(capped["token"])
    assert targets[a]["expires"] is None and targets[b]["scopes"] == ["read"]
    assert datetime.fromisoformat(targets[b]["expires"]) == until
    assert datetime.fromisoformat(limited["client"]["expires"]) == until
    assert datetime.fromisoformat(api(b, "clients")[-1]["expires"]) == until
    tool(capped["token"], "request_replay", dict(project=b), 403)
    print("PASS G3 one membership caps its own single and grouped deadlines and scopes")

    if ui:
        subprocess.run(["node", "ops/client_lifetime_ux.cjs"], cwd=root, env=env, check=True, timeout=180,
                       text=True, input=json.dumps(dict(port=port, key=member, auditor=auditor, a=a, b=b)))

    expired_at = (now()+timedelta(seconds=6)).replace(microsecond=0)
    grant(c, "developer", member, ["read"], until=expired_at.isoformat())
    short = api(c, "clients", dict(name="short", scopes=["read"], **forever))
    mixed = group(forever, name="mixed", projects=[full,dict(read, project=c)])
    assert set(listed(mixed["token"])) == {a,c}
    http(short["token"], "/issues")
    time.sleep(max(0, (expired_at-now()).total_seconds()) + .5)
    http(short["token"], "/issues", expect=401)
    assert set(listed(mixed["token"])) == {a}
    tool(mixed["token"], "list_issues", dict(project=c), 404)
    print("PASS G3 actual expiration removes only the expired project from a shared key")

    revoke(a, shared, True)
    rpc(shared["token"], "tools/list", expect=401)
    revoke(a, mixed, True)
    rpc(mixed["token"], "tools/list", expect=401)
    restart()
    http(disposable["token"], "/issues", expect=401)
    http(old_single["token"], "/issues")
    http(personal["token"], "/issues")
    assert listed(capped["token"]) == targets
    assert personal["client"] in api(a, "clients")
    assert old_single["client"] in api(a, "clients")
    revoked = group(forever, name="revoked")
    revoke(a, revoked)
    assert set(listed(revoked["token"])) == {b}
    revoke(a, capped, True)
    rpc(capped["token"], "tools/list", expect=401)
    grant(a, "developer", member, ["read"], accept=False)
    http(personal["token"], "/issues", expect=401)
    http(old_single["token"], "/issues", expect=401)
    rpc(bot["token"], "tools/list", expect=401)
    assert set(listed(revoked["token"])) == {b}
    print("PASS G4 restart, individual and group revocation and permission loss")

    active = group(forever, name="stop", projects=[dict(read, project=a), read])
    api(b, "automation", dict(revision=0, action="stop"), user=owner)
    http(limited["token"], "/issues", expect=401)
    api(b, "clients", dict(name="blocked", scopes=["read"], **forever), 409)
    assert set(listed(active["token"])) == {a}
    api(b, "automation", dict(revision=1, action="resume"), user=owner)
    restart()
    assert set(listed(active["token"])) == {a}
    rpc(revoked["token"], "tools/list", expect=401)
    rpc(capped["token"], "tools/list", expect=401)
    http(limited["token"], "/issues", expect=401)
    http(personal["token"], "/issues", expect=401)
    last = api(a, "clients", dict(name="rotate", scopes=["read"], **forever))
    member = key("developer", "rotate")
    http(last["token"], "/issues", expect=401)
    rpc(active["token"], "tools/list", expect=401)
    assert not api(a, "clients")
    journal = api(a, "journal/export", user=auditor, method="POST")
    assert "no-expiry" in json.dumps(journal)
    assert all(r["token"] not in json.dumps(journal) for r in (personal, shared, capped, last))
    print("PASS G4 stop/resume, restart, credential rotation and audit without bearer secrets")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    cli = argparse.ArgumentParser()
    cli.add_argument("--legacy-image", help="Digest of a local Web image with #202 and finite keys only")
    cli.add_argument("--ui", action="store_true")
    args = cli.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        try:
            exercise(Path(temp), args.legacy_image, args.ui)
        finally:
            compose("down", "-v", "--rmi", "local")
