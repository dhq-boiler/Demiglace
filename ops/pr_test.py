"""PR end-to-end tests. Only randomly named Compose projects and synthetic repositories are used."""
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from pr_connector import Connector
from pr_git import BridgeError
from pr_host import request
from pr_git_test import LocalGitTest


class Site:
    def __init__(self):
        self.project = ("dgtest" + UUID(os.environ["DG_TEST_UUID"]).hex
                        if "--scope" in sys.argv else "dgpr" + uuid4().hex)
        self.env = dict(os.environ, DEMIGLACE_PORT="0")
        self.env.setdefault("NODE_PATH", str(Path("artifacts/ui/node_modules").resolve()))

    def compose(self, *args):
        return subprocess.check_output(["docker", "compose", "-p", self.project, *args],
                                       env=self.env, text=True).strip()

    def setup(self, folder):
        self.compose("up", "--build", "--wait")
        self.port = self.compose("port", "silverhamu", "8443").split(":")[-1]
        self.server = "https://127.0.0.1:" + self.port
        ca = folder / "ca.pem"
        ca.write_text(self.compose("exec", "-T", "web", "cat", "/vault/server.pem") + "\n", encoding="ascii")
        self.ca = str(ca)
        self.tls = ssl.create_default_context(cafile=self.ca)
        def account(command, name):
            return self.compose("exec", "-T", "web", "dotnet", "Demiglace.dll", "user", command, name)
        self.admin = account("create-admin", "prauthor")
        self.reader = account("create", "prreader")
        self.reviewer = account("create", "prreviewer")
        self.writer = account("create", "prwriter")
        self.id = self.call("", {"name": "開発チーム"})["id"]
        self.root = "/" + self.id
        self.call(self.root + "/workspace-display", dict(revision=0, level=2, extras=[]), method="PUT")
        self.pr = self.root + "/pulls"
        self.repos = self.pr + "/repositories"
        for name, role, key in [("prreader", ["read"], self.reader), ("prwriter", ["write"], self.writer),
                                ("prreviewer", ["write", "run", "approve", "environment"], self.reviewer)]:
            rev = self.revision()
            self.call(self.root + "/members/" + name, dict(revision=rev, roles=role, sensitive=[]), 204, method="PUT")
            self.call(self.root + f"/accept?revision={rev+1}", {}, 204, key)
        self.issue = self.ticket("ログイン時の入力検証")
        self.issue2 = self.ticket("エラー表示を改善")
        self.foreign = self.call("", {"name": "分離先"})["id"]
        self.other = self.ticket("別プロジェクト", "/" + self.foreign)
        self.bare = LocalGitTest()
        self.bare.setUp()
        self.binding = None

    def revision(self):
        return next(p["revision"] for p in self.call("")["projects"] if p["id"] == self.id)

    def ticket(self, title, project=None):
        return self.call((project or self.root) + "/issues", dict(fields=dict(title=title, body="再現と確認")))["id"]

    def call(self, path, data=None, expect=200, token=None, method=None):
        req = Request(self.server + "/api/projects" + path, json.dumps(data).encode() if data is not None else None,
                      {"Authorization": "Bearer " + (token or self.admin), "Content-Type": "application/json"}, method=method)
        try:
            reply = urlopen(req, timeout=12, context=self.tls)
        except HTTPError as exc:
            reply = exc
        with reply:
            assert reply.status == expect, (path, (data or {}).get("action"), reply.status, expect)
            raw = reply.read()
            return json.loads(raw) if raw else None

    def connect(self, repo):
        path = self.repos + "/" + repo["id"] + "/connection"
        cmd = dict(action="enable", revision=repo["revision"], confirm=True)
        self.call(path, cmd, 403, self.writer)
        result = self.call(path, cmd)
        repo.update(result["repository"])
        return dict(server=self.server, ca=self.ca, project=self.id, repository=repo["id"],
                    secret=result["secret"], allowMerge=True, **{k: repo[k] for k in ("provider", "path", "target", "mode")})

    def detail(self, n=None, actor=None):
        return self.call(self.pr + "/" + str(n or self.number), token=actor)

    def act(self, action, actor=None, expect=200, **kwargs):
        detail = self.detail()
        payload = dict(action=action, revision=detail["item"]["revision"], pin=detail["gate"]["pin"])
        payload.update(kwargs)
        return self.call(self.pr + "/" + str(self.number), payload, expect, actor)

    def create(self, repo, **args):
        data = dict(repository=repo["id"], repositoryRevision=repo["revision"], issues=[self.issue],
                    source="feature", title="入力エラーの修正", body="関連するバリデーションを見直す")
        data.update(args)
        self.number = self.call(self.pr, data)["number"]
        self.call(self.pr, data, 409)
        return self.number

    def independent(self):
        assert not self.call(self.pr)["repositories"]
        self.call(self.pr, expect=403, token=self.reader)
        self.call(self.pr + "?issue=" + self.other, expect=404)
        reg = dict(provider="github", path="example/Product", target="main")
        self.call(self.repos, reg, 403, self.writer)
        for path in ["../private", "https://other.example/source", "example/product.git"]:
            self.call(self.repos, dict(reg, path=path), 400)
        repo = self.call(self.repos, reg)
        assert repo["mode"] == "independent" and not repo["enabled"]
        self.call(self.repos, dict(reg, path="example/product", mode="linked"), 409)
        create = dict(repository=repo["id"], repositoryRevision=1, issues=[self.issue], title="PR", source="main")
        self.call(self.pr, create, 400)
        self.call(self.pr, dict(create, source="feature", external=7), 400)
        self.call(self.pr, dict(create, source="feature", issues=[self.other]), 404)
        self.call(self.pr, dict(create, source="feature", issues=[self.issue]*2), 400)
        self.create(repo)
        path = self.pr + "/" + str(self.number)
        self.call(path, expect=403, token=self.reader)
        self.call("/" + self.foreign + "/pulls/1", expect=404)
        self.call(self.repos, dict(reg, repository=repo["id"], revision=1, mode="linked"), 409)
        self.act("sync", expect=409)
        self.binding = dict(self.connect(repo), bare=str(self.bare.bare))
        worker = Connector(self.binding)
        assert "dp1." not in json.dumps(self.call(self.pr))
        endpoint = self.repos + "/" + repo["id"] + "/connector"
        self.call(endpoint, {"action": "claim"}, 401, self.admin)
        self.call("/" + self.foreign + "/pulls/repositories/" + repo["id"] + "/connector",
                  {"action": "claim"}, 401, self.binding["secret"])
        old = self.binding["secret"]
        self.binding = dict(self.connect(repo), bare=str(self.bare.bare))
        assert self.binding["secret"] != old
        self.call(endpoint, {"action": "claim"}, 401, old)
        worker = Connector(self.binding)
        self.act("link", issue=self.other, expect=404)
        self.act("link", issue=self.issue2)
        self.act("link", issue=self.issue2, expect=409)
        assert self.call(self.pr + "?issue=" + self.issue2)["items"][0]["number"] == self.number
        self.act("reviewer", reviewer=self.detail()["actor"], expect=403)
        self.act("reviewer", reviewer=self.detail(actor=self.reviewer)["actor"])
        inbox = self.call(self.root + "/notifications", token=self.reviewer)["items"]
        assert any(e["notice"]["action"] == "prReview" and e["notice"]["version"] == 1 for e in inbox)
        self.act("ready")
        self.act("sync")
        self.act("sync", expect=409)
        assert worker.once() and not worker.once()
        d = self.detail()
        assert d["data"]["diff"]["head"] == self.bare.head and not d["data"].get("origin")
        self.act("approve", expect=403)
        self.act("pass", text="自己判定", expect=403)
        self.act("approve", self.writer, 403)
        self.act("merge", self.reviewer, 409, text="承認前", confirm=True)
        print("PASS G1 default independent, duplicate, authority, tenant, one-to-many, runner isolation", flush=True)
        pin = d["gate"]["pin"]
        pos = dict(path="共通.txt", line=1, side="right")
        self.act("inline", self.reviewer, 400, position=dict(pos, line=45), text="行外")
        self.act("inline", self.reviewer, 400, position=dict(pos, path="binary.bin"), text="範囲外")
        thread = self.act("inline", self.reviewer, position=pos, text="入力の上限は？")["revision"]
        self.act("reply", text="境界試験を追加しました", thread=thread)
        self.act("resolve", expect=403, thread=thread)
        self.act("changes", self.reviewer, text="再検証をお願いします")
        self.act("pass", self.reviewer, text="単体テスト 12件合格")
        assert {"threads", "changes", "approval"} <= set(self.detail()["gate"]["blockers"])
        self.act("resolve", self.reviewer, thread=thread)
        self.act("approve", self.reviewer)
        assert not self.detail()["gate"]["blockers"]
        self.act("merge", self.reviewer, 409, text="要確認")
        self.act("sync")
        assert worker.once() and self.detail()["gate"]["pin"] == pin
        self.act("comment", self.writer, 409, revision=1, text="古い画面")
        self.act("merge", self.reviewer, text="両方の先端を確認", confirm=True)
        changed = self.bare.commit("改版", {"追記.txt": b"abc\n"}, self.bare.head)
        self.bare.git("update-ref", "refs/heads/feature", changed)
        try:
            worker.once()
            raise AssertionError("stale candidate merged")
        except BridgeError:
            assert self.bare.git("rev-parse", "refs/heads/main") == self.bare.base
        self.act("sync")
        assert worker.once()
        d = self.detail()
        assert d["item"]["threads"][0]["pin"] != d["gate"]["pin"]
        assert d["item"]["edition"] == 2 and self.call(path + "/editions/1")["diff"]["head"] == self.bare.head
        self.call(path + "/editions/1", expect=403, token=self.reader)
        assert not d["gate"]["approved"] and not d["gate"]["verified"]
        self.act("approve", self.reviewer, 409, pin=pin)
        self.act("approve", self.reviewer)
        self.act("pass", self.reviewer, text="改版の回帰 OK")
        self.call(self.root + "/issues/" + self.issue2, dict(revision=1, fields=dict(title="新要件")), method="PUT")
        assert not self.detail()["gate"]["verified"]
        self.act("sync")
        self.call(self.root + "/automation", dict(revision=0, action="stop"))
        assert not worker.once()
        self.act("comment", text="停止中", expect=409)
        self.call(self.root + "/automation", dict(revision=1, action="resume"))
        assert not worker.once() and self.detail()["item"]["error"] == "changed"
        self.act("sync")
        assert worker.once()
        self.act("close", text="一時保留")
        self.act("reopen", text="課題更新後に再確認")
        self.act("approve", self.reviewer)
        self.act("pass", self.reviewer, text="最新要件と試験 13件合格")
        self.act("merge", self.reviewer, text="全件合格", confirm=True)
        self.act("merge", self.reviewer, 409, text="連打", confirm=True)
        def lost(url, secret, method, body, ca, client):
            if body["action"] == "finish":
                raise BridgeError("network")
            return request(url, secret, method, body, ca, client)
        try:
            Connector(self.binding, http=lost).once()
            raise AssertionError("lost merge response")
        except BridgeError:
            assert self.detail()["item"]["uncertain"]["action"] == "merge"
        after_merge = self.bare.git("rev-parse", "main")
        self.bare.git("update-ref", "-d", "refs/heads/feature", changed)
        self.act("sync")
        assert worker.once() and not worker.once() and after_merge == self.bare.git("rev-parse", "main")
        self.bare.git("update-ref", "refs/heads/feature", changed)
        d = self.detail()
        assert d["item"]["state"] == "merged" and d["item"]["merged"] == self.bare.git("rev-parse", "main")
        self.act("reopen", text="再開", expect=409)
        assert self.call(self.root + "/issues/" + self.issue)["item"]["state"] == "open"
        history = self.call(self.root + "/issues/" + self.issue + "/timeline")["items"]
        assert "統合済み" in [x for x in history if x["kind"] == "changeRequest"][-1]["text"]
        print("PASS G2/G3 line anchors, votes, fresh refs, proof, stop, review, merge and separate issue state", flush=True)
        self.bare.git("update-ref", "refs/heads/main", self.bare.base)
        self.create(repo, title="入力例とテストの追加", draft=False)
        self.act("sync")
        assert worker.once()
        self.act("inline", self.reviewer, position=pos, text="空欄の場合も確認してください。")
        self.act("comment", text="検証用のリポジトリで確認中です。")
        self.ui_number = self.number


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    with TemporaryDirectory() as tmp:
        site = Site()
        print(site.project, flush=True)
        try:
            site.setup(Path(tmp))
            site.independent()
            if "--independent" not in sys.argv:
                from pr_fixture import linked
                for provider in ("github", "gitlab"):
                    linked(site, provider)
            if "--ui" in sys.argv:
                subprocess.run(["node", "ops/pr_ux.cjs", site.project, site.port, tmp, site.id, str(site.ui_number), site.foreign],
                               input=json.dumps([site.admin, site.reviewer]), env=site.env, text=True, check=True)
        finally:
            if hasattr(site, "bare"):
                site.bare.doCleanups()
            site.compose("down", "-v", "--rmi", "local")
