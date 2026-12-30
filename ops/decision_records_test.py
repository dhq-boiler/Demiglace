"""Acceptance checks for decision records in a disposable Compose project."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from access_test import project_api


def exercise(compose, override, ui):
    compose("up", "--build", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    url = f"https://127.0.0.1:{port}"
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
    key, call = project_api(compose, port, tls)
    owner = key("owner")
    outsider = key("decisionoutsider")
    project = call(owner, "", "POST", dict(name="Decision record fixture"))["id"]
    other = "/" + call(owner, "", "POST", dict(name="Foreign decision fixture"))["id"]
    records = "/decision-records"

    def api(path, method="GET", body=None, status=200, user=owner):
        return call(user, "/" + project + path, method, body, status)

    def invite(name, roles):
        token = key(name)
        revision = api("/members")["revision"]
        api("/members/" + name, "PUT", dict(revision=revision, roles=roles, sensitive=[]), 204)
        api(f"/accept?revision={revision + 1}", "POST", status=204, user=token)
        return token

    writer = invite("decisionwriter", ["read", "write"])
    reader = invite("decisionreader", ["read"])
    publisher = invite("decisionpublisher", ["po", "read", "write"])
    people = {row["name"]: row["id"] for row in api("/issues")["candidates"]}
    fields = dict(title="Fixture issue with public history", body="Public issue description")
    issue = api("/issues", "POST", dict(fields=fields))
    related = api("/issues", "POST", dict(fields=dict(title="Related fixture issue")))
    foreign = call(owner, other + "/issues", "POST", dict(fields=dict(title="Foreign fixture issue")))
    path = "/issues/" + issue["id"]
    post = path + records
    query = records + "?issue=" + issue["id"]
    comment = "Public comment fixture"
    comment_id = api(path + "/comments", "POST", dict(text=comment))["id"]
    ordinary_entries = api(path)["entries"]

    charter = api("/constitution")
    api("/constitution", "PUT", dict(revision=charter["latest"], principles="## Fixture principle",
        reason="Fixture charter for decision evidence", quorum=2, requiredYes=1, separateAuthor=True,
        policyRevision=charter["policy"]["revision"], mandatory=charter["policy"]["mandatory"]))
    charter_revision = api("/constitution")["latest"]

    original = dict(
        requestId=str(uuid4()), revision=api(path)["item"]["revision"], category="architecture",
        title="DR171_PRIVATE_TITLE", context="Fixture for an architectural decision",
        question="DR171_PRIVATE_QUESTION: Which approach should we adopt?",
        options=["Keep titled entries", "Adopt a dedicated record"],
        answer="DR171_PRIVATE_ANSWER\nAdopt a dedicated record, with a reference to evidence.",
        summary="DR171_PRIVATE_SUMMARY: Use dedicated records.",
        consequences="Preserve the decision and evidence in the project history.",
        proposer="Decision writer fixture", decider=people["owner"], source="chat",
        sourceId="DR171_PRIVATE_SOURCE", recordedBy="Codex", decidedAt="2026-12-01T12:30:00+00:00",
        related=[related["id"]], documents=[dict(kind="charter", revision=charter_revision)],
        commits=["a1" * 20], tests=["DR171_PRIVATE_TEST"], supersedes=None,
    )

    def rows(user=owner):
        return {row["number"]: row for row in api(query, user=user)["items"]}

    def check_data(row, expected):
        assert {k: row["data"][k] for k in expected if k != "decidedAt"} == {
            k: value for k, value in expected.items() if k != "decidedAt"
        }
        timestamp = row["data"]["decidedAt"]
        if expected["decidedAt"] is None:
            assert timestamp is None
        else:
            assert datetime.fromisoformat(timestamp) == datetime.fromisoformat(expected["decidedAt"])

    api(query, status=401, user=None)
    api(query, status=404, user=outsider)
    api(post, "POST", original, 403, reader)
    assert not rows()
    number = api(post, "POST", original, user=writer)["number"]
    assert type(number) is int and number > 0
    first = rows(reader)[number]
    check_data(first, original)
    assert first["confirmedAt"] is None and first["supersededBy"] is None
    assert number in {row["number"] for row in api(records)["items"]}
    assert api(records + "?issue=" + related["id"])["items"][0]["number"] == number
    print("PASS G1 question, options, original answer, summary and source remain distinct", flush=True)

    def empty_post(route, headers, expected):
        req = Request(url + "/api/projects" + route, headers=headers, method="POST")
        try:
            response = urlopen(req, context=tls, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            assert response.status in expected, (route, response.status, expected)
            return response.headers, response.read()

    def browser_session(token):
        headers, body = empty_post("/session", {"Authorization": "Bearer " + token}, (200,))
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        assert cookie.startswith("__Host-demiglace=")
        return {"Authorization": "Session " + json.loads(body)["id"], "Cookie": cookie}

    def confirm_route(record):
        return f"{records}/{record}/confirm"

    confirm = confirm_route(number)
    api(confirm, "POST", status=403)
    api(confirm, "POST", status=401, user=None)
    owner_session = browser_session(owner)
    writer_session = browser_session(writer)
    empty_post("/" + project + confirm, writer_session, (403,))
    empty_post("/" + project + confirm, {"Authorization": owner_session["Authorization"]}, (401,))
    empty_post(other + confirm, owner_session, (404,))
    assert rows()[number]["confirmedAt"] is None
    empty_post("/" + project + confirm, owner_session, (200, 204))
    confirmed_at = rows()[number]["confirmedAt"]
    assert confirmed_at and datetime.fromisoformat(confirmed_at).tzinfo is not None
    print("PASS G2 write and read permissions, followed by confirmation in the decider's browser session", flush=True)

    assert api(post, "POST", original, user=writer)["number"] == number
    api(post, "POST", dict(original, summary="Conflicting retry"), 409, writer)
    updated = api(path, "PUT", dict(revision=original["revision"],
        fields=dict(fields, body="Updated public issue description")))
    api(post, "POST", dict(original, requestId=str(uuid4())), 409, writer)
    correction = dict(original, requestId=str(uuid4()), revision=updated["revision"],
        answer="DR171_PRIVATE_CORRECTION: Preserve links to evidence.", decidedAt=None, supersedes=number)
    current = api(post, "POST", correction, user=writer)["number"]
    assert current != number
    assert api(post, "POST", correction, user=writer)["number"] == current
    api(post, "POST", dict(correction, requestId=str(uuid4())), 409, writer)
    snapshot = rows(reader)
    assert set(snapshot) == {number, current}
    check_data(snapshot[number], original)
    check_data(snapshot[current], correction)
    assert snapshot[number]["supersededBy"] == current
    assert snapshot[number]["confirmedAt"] == confirmed_at
    assert snapshot[current]["supersededBy"] is None and snapshot[current]["confirmedAt"] is None

    def timeline():
        return api(path + "/timeline", user=reader)["items"]

    history = timeline()
    kinds = [event["kind"] for event in history if event["kind"] in ("decisionRecord", "decisionConfirmation")]
    assert kinds == ["decisionRecord", "decisionConfirmation", "decisionRecord"], kinds
    print("PASS G3 idempotent retries, stale revision and competing corrections, with original confirmation retained", flush=True)

    call(owner, other + post, "POST", original, 404)
    assert call(owner, other + records)["items"] == []
    assert api(records + "?issue=" + foreign["id"], user=reader)["items"] == []
    new_record = dict(correction, requestId=str(uuid4()), supersedes=None)
    api(post, "POST", dict(new_record, answer="api_key=synthetic-example"), 422, writer)
    try_foreign = dict(new_record, related=[foreign["id"]])
    api(post, "POST", try_foreign, 404, writer)
    related_post = "/issues/" + related["id"] + records
    api(related_post, "POST", dict(new_record, revision=related["revision"], related=[], supersedes=number), 409, writer)
    assert rows(reader) == snapshot and timeline() == history
    assert api(path, user=reader)["entries"] == ordinary_entries

    override.write_text(json.dumps({"services": {"web": {"environment": {
        "DG_PUBLIC_DOGFOODING_PROJECT": project,
    }}}}), encoding="utf-8")
    compose("up", "--no-build", "--no-deps", "--wait", "web")
    guest = api("/guest", user=publisher)
    plan = dict(revision=guest["revision"], publishers=[people["decisionpublisher"]], items=[
        dict(id=row["id"], revision=row["revision"], listed=row["id"] == issue["id"],
             body=row["id"] == issue["id"], history=row["id"] == issue["id"],
             comments=[comment_id] if row["id"] == issue["id"] else [], ai=False)
        for row in guest["items"]
    ])
    preview = api("/guest/preview", "POST", plan, user=publisher)
    api("/guest/publish", "POST", dict(revision=guest["revision"], preview=preview["id"]), user=publisher)
    with urlopen(url + "/public/dogfooding", context=tls, timeout=10) as response:
        public = response.read().decode()
    for html in (preview["html"], public):
        payload = re.search(r'<script id="guest-data" type="application/json">(.*?)</script>', html, re.S)
        items = json.loads(payload[1])["items"]
        assert [item["number"] for item in items] == [issue["number"]]
        dump = json.dumps(items)
        assert comment in dump and "Updated public issue description" in dump
        assert "created" in {event["kind"] for event in items[0]["events"]}
        assert "DR171_PRIVATE_" not in html
        for private in ("decisionRecord", "decisionConfirmation", related["id"]):
            assert private not in dump, private
    print("PASS G4 project isolation, evidence references, secret rejection and no decision records in comments or public history", flush=True)

    compose("restart", "web")
    compose("up", "--no-build", "--wait", "web")
    assert rows(reader) == snapshot and timeline() == history
    print("PASS decision records and their confirmation history survive restart", flush=True)

    if ui:
        fixture = dict(port=port, key=owner, project=project, issue=issue["number"], record=current)
        subprocess.run(["node", "ops/decision_records_ux.cjs"], check=True, timeout=90,
                       input=json.dumps(fixture).encode(),
                       env=dict(os.environ, NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())))


    capture_from_thread(api, related, project, people["owner"])
    for size in (0,161):
        api(post,"POST",dict(new_record, title="x"*size),400)
    for size in (1,159,160):
        api(post,"POST",dict(new_record, requestId=str(uuid4()), title="x"*size))
    print("PASS G1 title bounds 0, 1, 159, 160 and 161")


def capture_from_thread(api, issue, project, decider):
    import base64
    import hashlib
    import shutil
    from self_thread_test import FIXTURE
    env, parent = uuid4(), uuid4()
    uri = f"t3-thread://v2/{env}/{parent}"
    ref = "t3-v2." + base64.urlsafe_b64encode(env.bytes + parent.bytes).decode().rstrip("=")
    pin = api("/trace/documents", "POST", dict(issue=issue["id"], kind="minutes", reference=ref,
              digest=hashlib.sha256(uri.encode()).hexdigest().upper()))
    api("/trace/links", "POST", dict(relation="documents", **{"from": pin, "to": dict(type="issue", id=issue["id"])}))
    data = dict(requestId=str(uuid4()), number=issue["number"], revision=issue["revision"], category="architecture",
                context="One source of truth", title="原文保持", summary="要約", consequences="Evidence retained",
                position=32, kind="choice", message="質問原文？\n回答原文", options=["回答原文", "B"], proposer="agent",
                recordedBy="Codex", decidedAt=None, related=[], documents=[], commits=[], tests=[])
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        shutil.copyfile(Path(__file__).with_name("self-decision.ps1"), folder/"self-decision.ps1")
        (folder/"self-api.ps1").write_text(FIXTURE, encoding="utf8")
        (folder/"turn.json").write_text(json.dumps([data]), encoding="utf8")
        command = """[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
        [Console]::InputEncoding=[Text.UTF8Encoding]::new($false)
        $ErrorActionPreference='Stop'
        $saved=./self-decision.ps1 -Path turn.json -ThreadUri $env:THREAD -Record
        @{saved=$saved} | ConvertTo-Json -Compress"""
        result = None
        with subprocess.Popen(["pwsh","-NoProfile","-Command",command], cwd=folder, text=True, encoding="utf8",
                              env=dict(os.environ, THREAD=uri, T3CODE_THREAD_ID=str(parent), PROJECT=project),
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                for line in proc.stdout:
                    row = json.loads(line)
                    if "saved" in row:
                        result = row["saved"]
                        break
                    route, body = row["route"], row["data"]
                    if body:
                        assert route == f'issues/{issue["id"]}/decision-records'
                        assert body["question"] == "質問原文？" and body["answer"] == "回答原文"
                        assert body["decider"] == decider and "message" not in body
                    response = api("/"+route, "POST" if body else "GET", body)
                    proc.stdin.write(json.dumps(response)+"\n")
                    proc.stdin.flush()
                assert proc.wait(timeout=10) == 0 and result
            finally:
                if proc.poll() is None:
                    proc.kill()
        record = api(f'/decision-records?number={result["number"]}')["items"][0]
        assert record["data"]["thread"] == pin["id"] and record["confirmedAt"] is None
        path = f'/issues/{issue["id"]}/decision-records'
        api(path,"POST",dict(record["data"],requestId=str(uuid4())),409)
        api(path,"POST",dict(record["data"],requestId=str(uuid4()),thread="t3-v2.missing"),409)
        print("PASS G1 T3 selected answer capture, linked source, duplicate and missing thread", flush=True)



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ui", action="store_true")
    args = parser.parse_args()
    test_uuid = os.environ.get("DG_TEST_UUID")
    name = "dgtest" + UUID(test_uuid).hex if test_uuid else "dgdecision" + uuid4().hex
    env = dict(os.environ, DEMIGLACE_PORT="0")
    with tempfile.TemporaryDirectory() as folder:
        override = Path(folder) / "public.json"

        def compose(*args, failure=False):
            files = ["-f", "compose.yaml"]
            if override.exists():
                files.extend(["-f", str(override)])
            result = subprocess.run(["docker", "compose", "-p", name, *files, *args],
                                    env=env, stdout=subprocess.PIPE, text=True)
            assert (result.returncode != 0) == failure, args
            return result.stdout.strip()

        try:
            exercise(compose, override, args.ui)
        finally:
            compose("down", "-v", "--rmi", "local")


if __name__ == "__main__":
    main()
