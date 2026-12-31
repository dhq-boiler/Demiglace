"""Exercise member and public lists against the same diagram in an isolated Docker project."""
import json
import os
import ssl
import subprocess
import tempfile
from pathlib import Path
from uuid import UUID, uuid4

from access_test import project_api


def browser_test(script, **fixture):
    env = dict(os.environ, NODE_PATH=str(Path("artifacts/ui/node_modules").resolve()))
    subprocess.run(["node", "ops/" + script], env=env, check=True, timeout=120, input=json.dumps(fixture).encode())


def run_fixture(exercise):
    name = "dgtest" + UUID(os.environ["DG_TEST_UUID"]).hex if "DG_TEST_UUID" in os.environ else "dgtickets" + uuid4().hex
    env = dict(os.environ, DEMIGLACE_PORT="0")
    with tempfile.TemporaryDirectory() as folder:
        override = Path(folder) / "settings.json"

        def compose(*args, failure=False):
            files = ["-f", "compose.yaml"]
            if override.exists():
                files.extend(["-f", str(override)])
            result = subprocess.run(["docker", "compose", "-p", name, *files, *args],
                                    env=env, stdout=subprocess.PIPE, text=True)
            assert (result.returncode != 0) == failure, args
            return result.stdout.strip()

        try:
            compose("up", "--build", "--wait", "web")
            port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
            tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
            key, call = project_api(compose, port, tls)
            exercise(compose, override, "https://127.0.0.1:" + port, key, call)
        finally:
            compose("down", "-v", "--rmi", "local")


def exercise(compose, override, url, key, call):
    owner = key("owner")
    project = call(owner, "", "POST", dict(name="Release tracker"))["id"]

    def api(path, method="GET", data=None, status=200):
        return call(owner, "/" + project + path, method, data, status)

    api("/members/owner", "PUT", dict(revision=api("/members")["revision"],
        roles=["manage", "read", "write", "po", "approve"], sensitive=[]), 204)
    flow = api("/issue-flow")
    closed, retired, custom = ["s" + str(i) * 12 for i in range(1, 4)]
    flow["nodes"] += [dict(id=closed, label="Archived", terminal=True),
                      dict(id=retired, label="Obsolete", terminal=True), dict(id=custom, label="未完了")]
    flow["edges"] += [{"from": source, "to": dest} for source, dest in [
        ("open", closed), ("open", retired), (closed, "working"), (retired, "working"),
        ("open", custom), (custom, "working"), ("working", closed)]]
    flow = api("/issue-flow", "PUT", flow)
    tag = api("/tags", "POST", dict(revision=0, label="Frontend", color="#23a799"))["items"][0]["id"]

    uid = api("/issues")["viewer"]

    def add(title, *actions, tagged=True, assignee=None):
        issue = api("/issues", "POST", dict(fields=dict(title=title, priority="high" if tagged else "normal",
            type="bug" if tagged else "task", tags=[tag] if tagged else [], assignee=assignee)))
        for action in actions:
            issue = api("/issues/" + issue["id"] + "/transition", "POST",
                        dict(action=action, reason="Fixture", revision=issue["revision"], flowRevision=flow["revision"]))
        return issue

    hidden = add("Internal only", tagged=False)
    add("Alpha backlog", tagged=False)
    add("Alpha build", "start")
    add("Beta delivery", "start", "review", assignee=uid)
    add("Routing", "go:" + custom, tagged=False)
    add("Alpha released", "start", "review", "complete")
    add("Alpha obsolete", "go:" + retired)
    reopen = add("Alpha archived", "go:" + closed)
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(DG_PUBLIC_DOGFOODING_PROJECT=project))))))
    compose("up", "--no-build", "--no-deps", "--wait", "web")
    state = api("/guest")
    rows = [dict(id=x["id"], revision=x["revision"], listed=x["id"] != hidden["id"],
                 body=False, history=False, comments=[], ai=False) for x in state["items"]]
    preview = api("/guest/preview", "POST", dict(revision=state["revision"], publishers=[uid], items=rows))
    api("/guest/publish", "POST", dict(revision=state["revision"], preview=preview["id"]))
    assert "Internal only" not in preview["html"]
    print("PASS G1 independent final states, same-name active status, private issue excluded")
    browser_test("unfinished_ux.cjs", url=url, project=project, key=owner, member=uid, tag=tag,
                 flow=flow["revision"], reopen=reopen["id"], closed=closed, revision=reopen["revision"])


if __name__ == "__main__":
    run_fixture(exercise)
