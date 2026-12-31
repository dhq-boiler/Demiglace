"""A file-only grant for the acting PO keeps publication and client scopes independent."""
import json
import ssl
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unfinished_test import run_fixture


def exercise(compose, override, url, key, call):
    owner, peer = key("owner"), key("peer")
    project = "/" + call(owner, "", "POST", dict(name="PO files"))["id"]
    other = "/" + call(owner, "", "POST", dict(name="Separate"))["id"]
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(
        DG_PUBLIC_DOGFOODING_PROJECT=project[1:]))))), encoding="utf8")
    compose("up", "--no-build", "--no-deps", "--wait", "web")
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))

    def get(path, status=200, user=owner):
        return call(user, project + "/" + path, expect=status)

    def post(path, body):
        return call(owner, project + "/" + path, "POST", body)

    def publish():
        rev = get("guest")["revision"]
        plan = post("guest/preview", dict(revision=rev, publishers=[], items=[]))
        post("guest/publish", dict(revision=rev, preview=plan["id"]))

    def public():
        with urlopen(url + "/public/dogfooding", context=tls, timeout=10) as r:
            return r.read().split(b'<script id="guest-data" type="application/json">')[1].split(b'</script>')[0]

    def tools(token, status=200):
        payload = dict(id=1, jsonrpc="2.0", method="tools/list", params={})
        req = Request(url + "/mcp", json.dumps(payload).encode(),
                      {"Content-Type":"application/json", "Authorization":"Bearer " + token,
                       "MCP-Protocol-Version":"2025-06-18", "Accept":"application/json, text/event-stream"})
        try:
            response = urlopen(req, context=tls, timeout=10)
        except HTTPError as exc:
            response = exc
        with response:
            assert response.status == status
            if status == 200:
                raw = response.read().decode()
                data = next((s[6:] for s in raw.splitlines() if s.startswith("data: ")), raw)
                return {t["name"] for t in json.loads(data)["result"]["tools"]}

    roles = ["read","write","approve","environment","manage","po","pm"]
    def change(sensitive, actor=owner, expected=204, **extra):
        grant = dict(revision=get("members")["revision"], roles=roles, sensitive=sensitive)
        grant.update(extra)
        call(actor, project+"/members/owner", "PUT", grant, expected)
        return grant

    change([], displayName="Public alias")
    rev = get("members")["revision"]
    call(owner, project+"/members/peer", "PUT", dict(roles=["read"],sensitive=[],revision=rev),204)
    call(peer, project+"/accept?revision="+str(rev+1), "POST", expect=204)
    me = get("issues")["viewer"]
    publish()
    old = get("constitution")
    rules = old["policy"]
    call(owner, project+"/constitution", "PUT", dict(revision=old["latest"],principles="Approved principles",
         reason="Internal reason",quorum=2,requiredYes=1,separateAuthor=True,policyRevision=rules["revision"],
         mandatory=rules["mandatory"]))
    docs = "guest/documents"
    version = get(docs)["revision"]
    token = post(docs+"/charter/preview",dict(revision=version))["token"]
    post(docs+"/charter/publish",dict(revision=version,preview=token))
    policy = dict(revision=get("ai-transfer")["revision"],mode="public",excluded=[])
    preview = post("ai-transfer/preview",policy)
    post("ai-transfer",dict(policy,confirmed=True,preview=preview["preview"]))
    directory = get("issue-agents")
    call(owner, project+"/issue-agents", "PUT", dict(owner=me,name="reader-bot",permissions=["read"],
         revision=directory["revision"]))
    client = post("clients",dict(name="reader-bot",agentName="reader-bot",scopes=["read"],minutes=10))["token"]
    paths = {k:"attachments/"+post("attachments",dict(kind=k,data="YWJjZA=="))["id"] for k in ("file","log","video")}
    original = {k:get(k) for k in (docs,"ai-transfer","issue-agents","clients")}
    assert original[docs]["live"] and original["ai-transfer"]["active"]
    snapshot = public()
    assert b"Approved principles" in snapshot
    allowed = tools(client)
    assert "get_issue" in allowed
    get(paths["file"],403)
    change(["file"],peer,403)
    update = change(["file"])
    change(["file"],expected=409,revision=update["revision"])
    audit = get("audit/"+str(update["revision"]+1))
    assert audit["actor"] == audit["target"] == me and audit["action"] == "change"
    assert audit["grant"]["sensitive"] == ["file"] and audit["grant"]["displayName"]=="Public alias"
    assert get(paths["file"])==b"abcd"
    get(paths["log"],403)
    get(paths["video"],403)
    get(paths["file"],403,peer)
    assert not call(owner,other+"/members")["members"][me]["sensitive"]
    print("PASS G1 file-only self grant, audit, stale and non-manager rejection, other users, types and projects unaffected")
    assert public()==snapshot and all(get(k)==v for k,v in original.items())
    assert tools(client)==allowed
    get(paths["file"],401,client)
    print("PASS G2 public charter, PO policy, reader bot and client scopes preserved, private attachment unavailable to client")
    change([])
    assert not get(docs)["live"] and not get("clients") and not get("issue-agents")["items"][0]["permissions"]
    tools(client,401)
    get(paths["file"],403)
    call(owner,project+"/members/peer","PUT",dict(roles=["read","manage"],sensitive=[],revision=get("members")["revision"]),204)
    for changes in [dict(roles=roles+["run"]),dict(displayName="New name"),dict(until="2099-01-01T00:00:00Z"),{}]:
        change([],roles=roles,displayName="Public alias")
        publish()
        change(["file"] if changes else ["file","log"], **changes)
        assert not get(docs)["live"]
    change([])
    publish()
    change(["file"],peer)
    assert not get(docs)["live"]
    change([])
    publish()
    call(owner,project+"/members/peer","PUT",dict(roles=["read","manage","po"],sensitive=[],revision=get("members")["revision"]),204)
    assert get(docs,user=peer)["live"]
    change(["file"],roles=["manage","read"])
    assert not get(docs,user=peer)["live"]
    change([],roles=["manage","read"])
    simple = post("clients",dict(name="standalone",scopes=["read"],minutes=10))["token"]
    change(["file"],roles=["manage","read"])
    tools(simple,401)
    print("PASS G3 removal, simultaneous role, name, expiry or kind changes, another manager, PO replacement and non-PO self edits retain revocation")


if __name__ == "__main__":
    run_fixture(exercise)
