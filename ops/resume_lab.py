"""Prepare an offline exercise from synthetic, explicitly released assignment packets."""
from hashlib import sha256
import argparse
import json
from pathlib import Path
import shutil
import ssl
from urllib.request import Request, urlopen
from uuid import uuid4

from unfinished_test import run_fixture


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def make_records(compose, override, url, key, call, enriched, users):
    tls = ssl.create_default_context(cadata=compose("exec", "-T", "web", "cat", "/vault/server.pem"))
    owner, po = users
    base = "/" + call(owner, "", "POST", {"name": "Notes, disposable exercise"})["id"]

    def api(route, data=None, method="POST", actor=owner, status=200):
        return call(actor, base + route, "GET" if data is None else method, data, status)

    def post(route, headers, data=None):
        payload = None if data is None else json.dumps(data).encode()
        req = Request(url + "/api/" + route, payload, {"Content-Type": "application/json", **headers}, method="POST")
        with urlopen(req, context=tls, timeout=20) as r:
            body = r.read()
            return r.headers, json.loads(body) if body else None

    def session(user):
        headers, data = post("projects/session", {"Authorization": "Bearer " + user})
        return {"Authorization": "Session " + data["id"], "Cookie": headers["Set-Cookie"].split(";", 1)[0]}

    v = api("/members")["revision"]
    api("/members/lab-owner", dict(revision=v, roles=["po", "read"], sensitive=[]), "PUT", status=204)
    call(po, base + "/accept?revision=" + str(v+1), "POST", expect=204)
    person, publisher = session(owner), session(po)
    uid = next(x["id"] for x in api("/issues")["candidates"] if x["name"] == "owner")
    target = dict(name="lab-agent", owner=uid)
    api("/issue-agents", dict(target, permissions=["dispatch"], revision=0), "PUT")
    token = api("/clients", dict(name="lab-agent", agentName="lab-agent", scopes=["dispatch"], minutes=10))["token"]
    api("/assignment-routes", dict(revision=0, directory=1, targets=dict(feature=target)), "PUT")
    charter = api("/constitution")
    api("/constitution", dict(revision=charter["latest"], principles="## 保存保証\n同じ識別子のメモは再試行しても一件だけ残す。検証はメモリ内の架空のデータに限る。",
        reason="保存試験の制約", quorum=2, requiredYes=1, separateAuthor=True, policyRevision=charter["policy"]["revision"],
        mandatory=charter["policy"]["mandatory"]), "PUT")
    rows = []
    for index, (name, version) in enumerate([("N7", "r24"), ("F8", "r31"), ("Q3", "r12"), ("X2", "r8")]):
        ticket = api("/issues", dict(fields=dict(title="メモの二重保存を防ぐ", type="feature", assignee=uid,
            agentName="lab-agent", body="試作の保存処理は実装途中。\n- [ ] 同じメモを再送しても保存は一件\n- [ ] 切断後の再送でも一件に保つ")))
        route = "/issues/" + ticket["id"]
        def decision(summary, prior=None):
            number = api(route + "/decision-records", dict(requestId=str(uuid4()), revision=ticket["revision"],
                category="architecture", title="検証の範囲", context="合成課題", options=[],
                answer="PRIVATE_ANSWER_MUST_NOT_ESCAPE", summary=summary, consequences="ローカル試験", proposer="fixture",
                decider=uid, source="manual", sourceId=str(uuid4()), recordedBy="fixture",
                related=[], documents=[], commits=[], tests=[], supersedes=prior))["number"]
            post("projects" + base + f"/decision-records/{number}/confirm", person)
            return number
        if enriched:
            n = decision("保存は現在の方式を維持。合成試験の結果を記録してから、人が次の工程を決める。")
            if index == 0:
                decision("試験方針を訂正。試験対象の版を担当者が再指定するまでは結果を保留する。", n)
            if index != 3:
                chapter = api(route + "/handoffs/sections?filter=%E4%BF%9D%E5%AD%98")["items"][0]["key"]
                api(route + "/handoffs", dict(requestId=str(uuid4()), draftVersion=0, note=dict(
                    revision=ticket["revision"], artifact="notes", version=version,
                    achieved="同じ識別子を一件にまとめる保存処理を実装した。", outcome="pass",
                    test="接続中に同じ保存を三度試し保存一件を確認済み。", remaining="切断を挟む場合は未確認。",
                    next="未送信メモを再接続後に同期して再送し、行数とキューを確認する。",
                    pending="合成試験を行うかどうかの判断待ち。" if index == 2 else None,
                    decision=n, section=chapter)))
        packet = api(route + "/work-context", actor=po)
        share = packet["share"]
        assert share["digest"]
        post("projects" + base + route + "/work-context", publisher, dict(version=share["version"],
            digest=share["digest"], confirmed=True))
        _, job = post("integration/assignment/claim", {"Authorization": "Bearer " + token}, {})
        assert job["available"] and job["issue"] == ticket["id"] and job["context"] == packet["brief"]
        row = {k: job.get(k) for k in ("type", "title", "body", "expected", "context")}
        row.update(case=name, version=version)
        data = encoded(row)
        assert not any(secret.encode() in data for secret in (base[1:], token, ticket["id"], uid, "PRIVATE_ANSWER_MUST_NOT_ESCAPE"))
        rows.append(row)
    return rows


def prepare(root):
    if not __debug__:
        raise RuntimeError("This exercise requires assertions")
    root = root.resolve()
    root.mkdir(exist_ok=False, parents=True)
    rules = Path(__file__).with_name("resume_rubric.json").read_bytes()
    (root / "rubric.pin").write_text(sha256(rules).hexdigest(), encoding="ascii")
    def extract(*args):
        key = args[3]
        users = key("owner"), key("lab-owner")
        for name, enriched in (("one", False), ("two", True)):
            records = make_records(*args, enriched, users)
            dest = root / name
            dest.mkdir()
            (dest / "records.json").write_bytes(encoded(records))
            for part in ("resume_probe.py", "resume_task.md"):
                shutil.copyfile(Path(__file__).with_name(part), dest / part)
    run_fixture(extract)
    print("Ready", root, "rubric", sha256(rules).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    prepare(args.folder)
