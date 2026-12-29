"""In-process GitHub/GitLab responses. No hostname, credential or Git URL is opened outside the fixture."""
from contextlib import contextmanager
import json
from urllib.parse import urlsplit

from pr_connector import Connector
from pr_git import BridgeError, LocalGit
from pr_host import request


class Upstream:
    stamp = "2026-02-01T00:00:00Z"

    def __init__(self, provider, diff):
        self.gh = provider == "github"
        self.diff = diff
        self.api = "/repos/demo/linked" if self.gh else "/api/v4/projects/demo%2Flinked"
        self.pulls = self.api + ("/pulls" if self.gh else "/merge_requests")
        self.url = self.pulls + "/9"
        self.created = self.closed = self.merged = self.lost = self.changes = self.approved = False
        self.comments, self.lines, self.writes = [], [], []
        self.title = "修正"
        self.account = "reviewer"
        self.content = "提案の要点"

    def row(self):
        head = self.diff["head"]
        item = dict(id=529, title=self.title, draft=False, merge_commit_sha="e"*40 if self.merged else None)
        if self.gh:
            repo = dict(full_name="Demo/Second" if getattr(self, "imported", False) else "Demo/Linked")
            return dict(item, number=9, user=dict(login="dev"), body=self.content, merged=self.merged,
                        head=dict(sha=head, ref="feature", repo=repo), base=dict(sha=self.diff["base"], ref="main", repo=repo),
                        state="closed" if self.closed else "open", mergeable=True, mergeable_state="clean", node_id="PR9")
        return dict(item, iid=9, author=dict(username="dev"), description=self.content, sha=head,
                    project_id=7, source_project_id=7, target_project_id=7, created_at=self.stamp, updated_at=self.stamp,
                    source_branch="feature", target_branch="main", blocking_discussions_resolved=True,
                    diff_refs=dict(base_sha="c"*40, start_sha=self.diff["base"], head_sha=head),
                    state="merged" if self.merged else "closed" if self.closed else "opened",
                    head_pipeline=dict(status="success", sha=head), detailed_merge_status="mergeable")

    def __call__(self, url, token, method="GET", body=None):
        parsed = urlsplit(url)
        assert parsed.scheme == "https" and parsed.hostname == ("api.github.com" if self.gh else "gitlab.com")
        path = parsed.path
        if path == ("/user" if self.gh else "/api/v4/user"):
            name = "dev" if token == "dev-key" else self.account
            return dict(login=name, username=name)
        if method == "POST" and path == "/graphql" and "reviewThreads" in body["query"]:
            nodes = [dict(isResolved=True, comments=dict(nodes=[dict(databaseId=x["id"])])) for x in self.lines]
            return dict(data=dict(repository=dict(pullRequest=dict(reviewThreads=dict(nodes=nodes, pageInfo=dict(hasNextPage=False))))))
        if method == "GET":
            assert token == "read-key"
            if path == self.pulls:
                old = dict(self.row(), iid=3, number=3, body="previous", description="previous")
                return [old, self.row()] if self.created and "state=all" in parsed.query else [self.row()] if self.created else []
            if path == self.url:
                assert self.created
                return self.row()
            if self.gh:
                if path == self.api + "/issues/9/comments":
                    return self.comments
                if path == self.url + "/reviews":
                    if not self.approved and not self.changes:
                        return []
                    return [dict(id=84, user=dict(login="reviewer"), submitted_at=self.stamp, body="検証済み",
                                 state="APPROVED" if self.approved else "CHANGES_REQUESTED", commit_id=self.diff["head"])]
                if path == self.url + "/comments":
                    return self.lines
                if path.endswith("/status"):
                    return dict(state="success", total_count=1)
                if path.endswith("/check-runs"):
                    return dict(total_count=1, check_runs=[dict(status="completed", conclusion="success")])
            else:
                user = dict(id=42, username="reviewer")
                if path == self.url + "/approvals":
                    return dict(approved_by=[dict(user=user, approved_at=self.stamp)] if self.approved else [])
                if path == self.url + "/reviewers":
                    return [dict(user=user, state="requested_changes", created_at=self.stamp)] if self.changes else []
                if path == self.url + "/discussions":
                    return [dict(notes=[n]) for n in self.comments + self.lines]
            raise AssertionError(path)
        assert token in ("dev-key", "review-key")
        self.writes.append((method, path))
        if path == self.pulls:
            assert method == "POST" and not self.created
            assert body["head" if self.gh else "source_branch"] == "feature"
            assert not body.get("draft") and not body["title"].startswith("Draft: ")
            self.title, self.created = body["title"], True
            self.content = body["body" if self.gh else "description"]
            result = self.row()
        elif path == self.url + "/merge":
            assert method == "PUT" and body["sha"] == self.diff["head"]
            self.closed = self.merged = True
            result = self.row()
        elif path == self.url and method in ("PUT", "PATCH"):
            self.closed = body.get("state") == "closed" or body.get("state_event") == "close"
            result = self.row()
        elif path == self.url + "/reviews":
            assert body["commit_id"] == self.diff["head"]
            self.approved = body["event"] == "APPROVE"
            self.changes = not self.approved
            result = {}
        elif path == self.url + "/approve":
            assert body["sha"] == self.diff["head"]
            self.approved, self.changes = True, False
            result = {}
        elif path == "/api/graphql":
            assert "mergeRequestRequestChanges" in body["query"]
            self.changes, self.approved = True, False
            result = dict(data=dict(mergeRequestRequestChanges=dict(errors=[])))
        else:
            note = dict(id=len(self.comments) + len(self.lines) + 1, user=dict(login="reviewer"),
                        author=dict(username="reviewer"), created_at=self.stamp, body=body["body"])
            if path in (self.api + "/issues/9/comments", self.url + "/notes"):
                self.comments.append(note)
            else:
                assert path == self.url + ("/comments" if self.gh else "/discussions")
                if self.gh:
                    assert body["commit_id"] == self.diff["head"] and body["side"] == "RIGHT" and body["line"] == 1
                    note.update(body)
                else:
                    p = body["position"]
                    assert p["new_line"] == 1 and p["head_sha"] == self.diff["head"] and p["base_sha"] == "c"*40
                    note.update(position=p, resolvable=True, resolved=True)
                self.lines.append(note)
            result = note
        if self.lost:
            self.lost = False
            raise BridgeError("network")
        return result

    @contextmanager
    def git(self, binding, target, source, token):
        assert target == "main" and source == "feature" and token == "read-key"
        yield self

    def observe(self, target, source):
        return self.diff


def linked(site, provider):
    reviewer = site.reviewer
    path = site.repos
    repo = site.call(path, dict(provider=provider, path="demo/linked", target="main", mode="linked"))
    binding = site.connect(repo)
    site.create(repo)
    dev_id = site.detail()["actor"]
    rev_id = site.detail(actor=reviewer)["actor"]
    binding.update(token="read-key", allowPost=True, actors={dev_id: dict(name="dev", token="dev-key"),
                                                           rev_id: dict(name="reviewer", token="review-key")})
    fake = Upstream(provider, LocalGit(site.bare.bare).observe("main", "feature"))
    worker = Connector(binding, transport=fake, git=fake.git)
    def failed():
        try:
            worker.once()
        except BridgeError:
            return
        raise AssertionError("expected a failure")
    def send(action, key=None, **kw):
        site.act(action, key, confirm=True, **kw)
        assert worker.once() and not worker.once()

    site.act("publish", expect=409)
    fake.lost = True
    site.act("publish", confirm=True, publishReady=True)
    failed()
    assert len(fake.writes) == 1 and site.detail()["item"]["uncertain"]["action"] == "publish"
    site.act("publish", expect=409, confirm=True)
    send("sync")
    d = site.detail()
    assert d["item"]["external"] == 9 and d["item"]["state"] == "open" and not d["item"]["uncertain"]
    site.call(site.pr, dict(repository=repo["id"], repositoryRevision=repo["revision"], external=9, issues=[site.issue]), 409)
    site.act("approve", expect=403, confirm=True)
    site.act("comment", reviewer, 409, text="確認前")
    fake.account = "dev"
    site.act("approve", reviewer, confirm=True)
    failed()
    assert len(fake.writes) == 1 and site.detail()["item"]["error"] == "denied"
    fake.account = "reviewer"
    send("sync")
    original = fake.content
    fake.content = "長い説明" * 4000
    send("sync")
    assert "truncated" in site.detail()["gate"]["blockers"]
    site.act("approve", reviewer, 409, confirm=True)
    site.act("pass", reviewer, 409, text="全文が見えない")
    assert len(fake.writes) == 1
    fake.content = original
    send("sync")
    fake.lost = True
    site.act("comment", reviewer, text="二重送信を防ぐ", confirm=True)
    failed()
    assert not worker.once() and len(fake.comments) == 1
    site.act("comment", reviewer, 409, text="再送", confirm=True)
    site.act("acknowledge", expect=409, text="未照合", confirm=True)
    send("sync")
    assert site.detail()["data"]["origin"]["remarks"][0]["text"] == "二重送信を防ぐ"
    site.act("acknowledge", text="原本上の投稿を確認", confirm=True)
    send("inline", reviewer, text="この行です", position=dict(path="共通.txt", line=1, side="right"))
    send("changes", reviewer, text="再確認")
    d = site.detail()
    assert d["gate"]["changes"] == ["reviewer"]
    assert not d["item"]["votes"] and not d["item"]["threads"]
    assert any(r["kind"] == "inline" and r["position"]["line"] == 1 for r in d["data"]["origin"]["remarks"])
    def revise_before_receipt(url, secret, method, body, ca, client):
        if body["action"] == "finish":
            endpoint = site.root + "/issues/" + site.issue
            issue = site.call(endpoint)["item"]
            site.call(endpoint, dict(revision=issue["revision"], fields=dict(title="ログインの確認 " + provider)), method="PUT")
        return request(url, secret, method, body, ca, client)

    site.act("approve", reviewer, confirm=True)
    assert Connector(binding, http=revise_before_receipt, transport=fake, git=fake.git).once()
    assert not site.detail()["gate"]["approved"]
    send("sync")
    assert not site.detail()["gate"]["approved"]
    send("approve", reviewer)
    assert site.detail()["gate"]["approved"] == ["reviewer"]
    site.act("pass", reviewer, text="外部統合の再現確認")
    assert not site.detail()["gate"]["blockers"]
    fake.title = "外部で変更 <script>throw 42</script>"
    site.act("merge", reviewer, text="承認後に外部更新", confirm=True)
    failed()
    assert not fake.merged and not site.detail()["item"]["uncertain"]
    send("sync")
    assert site.detail()["item"]["title"] == fake.title and not site.detail()["gate"]["verified"]
    assert not site.detail()["gate"]["approved"]
    site.act("sync")
    assert Connector(dict(binding, actors={}), transport=fake, git=fake.git).once()
    assert not site.detail()["gate"]["approved"]
    send("sync")
    assert not site.detail()["gate"]["approved"]
    send("close")
    assert site.detail()["item"]["state"] == "closed"
    site.act("reopen", confirm=True)
    duplicate = dict(repository=repo["id"], repositoryRevision=repo["revision"], source="feature",
                     issues=[site.issue], title="再開との競合")
    site.call(site.pr, duplicate, 409)
    fake.lost = True
    failed()
    assert site.detail()["item"]["uncertain"]["action"] == "reopen"
    site.call(site.pr, duplicate, 409)
    send("sync")
    assert site.detail()["item"]["state"] == "open" and not site.detail()["item"]["uncertain"]
    assert not site.detail()["gate"]["approved"]
    send("approve", reviewer)
    site.act("pass", reviewer, text="再照合")
    send("merge", reviewer, text="原本に統合")
    assert site.detail()["item"]["state"] == "merged" and len(fake.comments) == 1
    assert site.detail()["archived"]["head"] == fake.diff["head"]
    assert site.call(site.root + "/issues/" + site.issue)["item"]["state"] == "open"
    assert len([path for method, path in fake.writes if path.endswith("/merge")]) == 1
    result = json.dumps(site.detail())
    assert not any(k in result for k in ("read-key", "dev-key", "review-key"))
    before = len(fake.writes)
    other = site.call(path, dict(provider=provider, path="demo/second", target="main", mode="linked"))
    second = site.connect(other)
    site.create(other, external=7, source=None)
    site.act("bind", external=9)
    fake.gh = provider == "github"
    fake.title = "別リポジトリの記録"
    fake.api = fake.api.replace("linked", "second")
    fake.pulls = fake.pulls.replace("linked", "second")
    fake.url = fake.url.replace("linked", "second")
    fake.imported = True
    second.update(token="read-key")
    site.act("sync")
    assert Connector(second, transport=fake, git=fake.git).once()
    assert site.detail()["item"]["title"] == fake.title and len(fake.writes) == before
    print("PASS G4", provider, "origin only, user identity, revision during approval, lost reopen, stale review and explicit merge", flush=True)
