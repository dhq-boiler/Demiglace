"""#196. Desktop alerts in isolated user accounts, with no push subscriptions or external notification service."""
import json
import ssl
import subprocess as sp

from public_directory_test import compose, env, project_api, root


def exercise():
    compose("up", "--build", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
    key, api = project_api(compose, port, tls)
    owner, writer, reader, po, visitor = [key(n) for n in ("owner", "writer", "reader", "po_user", "visitor")]
    first, second = ["/" + api(owner, "", "POST", dict(name=name))["id"] for name in ("Test project", "Second")]
    route = first + "/notifications/desktop"

    def member(p, name, user, roles):
        rev = api(owner, p + "/members")["revision"]
        api(owner, p + "/members/" + name, "PUT", dict(revision=rev, roles=roles, sensitive=[]), 204)
        if any(x["id"] == p[1:] and x["grant"]["pending"] for x in api(user)["projects"]):
            api(user, p + "/notifications/desktop", expect=404)
            api(user, p + "/accept?revision=" + str(rev + 1), "POST", None, 204)

    member(first, "writer", writer, ["read", "write", "pm"])
    member(first, "po_user", po, ["po"])
    member(first, "reader", reader, ["read"])
    member(second, "writer", writer, ["read", "write"])
    api(None, route, expect=401)
    api(visitor, route, expect=404)
    api(po, second + "/notifications/desktop", expect=404)
    scopes = [api(k)["desktopScope"] for k in (owner, writer, reader, po)]
    assert len(set(scopes)) == 4 and all(len(s) == 64 for s in scopes)
    assert api(writer, route) == dict(scope=scopes[1], targets=[])
    assert api(writer, second + "/notifications/desktop")["scope"] == scopes[1]
    print("PASS G1 private account preferences, missing sign-in, invitations and project boundaries")

    def review(user):
        issue = api(user, first + "/issues", "POST", dict(fields=dict(title="PRIVATE_SUBJECT", body="PRIVATE_TEXT")))
        path = first + "/issues/" + issue["id"] + "/transition"
        for n, action in enumerate(("start", "review"), 1):
            api(owner, path, "POST", dict(revision=n, action=action, flowRevision=0))

    review(writer)
    inbox = first + "/notifications"
    before = api(writer, inbox)
    assert before["total"] == 1 and before["seen"] == 0
    signal = api(writer, route)["targets"]
    assert len(signal) == 1 and signal[0]["kind"] == "issue" and signal[0]["number"] == 1
    assert not any(x in json.dumps(signal) for x in ("PRIVATE", "writer", "owner", "notice", "title"))
    assert api(writer, inbox) == before
    assert api(po, route)["targets"] == api(reader, route)["targets"] == []
    assert api(writer, second + "/notifications/desktop")["targets"] == []
    print("PASS G2 personal unread targets only, no text, names or read side effects")
    sp.run(["node", "ops/desktop_notifications_ux.cjs"], input=json.dumps(dict(
        url="https://127.0.0.1:" + port, first=first, second=second, owner=owner, writer=writer, reader=reader,
        po=po)), text=True, cwd=root, env=env, check=True, timeout=180)


if __name__ == "__main__":
    try:
        exercise()
    finally:
        compose("down", "-v", "--rmi", "local")
