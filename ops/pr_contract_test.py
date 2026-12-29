"""Synthetic transports exercise the remote command line and both provider payloads offline."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import pr_git
from pr_git import BridgeError, RemoteGit
import pr_git_test
from pr_host import Host, marker


class BranchTransport(unittest.TestCase):
    def setUp(self):
        fixture = pr_git_test.LocalGitTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.work = TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.swap = False
        self.source = fixture.bare.as_uri()
        self.url = "https://github.com/example/demo.git"
        original = pr_git.run

        def fixture_only(repo, *args, **kw):
            if kw.get("env"):
                self.assertIn(self.url, args)
                self.assertNotIn("credential-for-fixture", " ".join(args))
                self.assertEqual(kw["env"]["GIT_ALLOW_PROTOCOL"], "https")
                self.assertNotIn("GIT_CONFIG_COUNT", pr_git.git_env())
                kw["env"] = dict(pr_git.git_env(), GIT_ALLOW_PROTOCOL="file")
                if args[0] == "push" and self.swap:
                    fixture.git("update-ref", "refs/heads/main", fixture.root, fixture.base)
                args = tuple(self.source if arg == self.url else arg for arg in args)
            return original(repo, *args, **kw)

        adapter = patch.object(pr_git, "run", fixture_only)
        adapter.start()
        self.addCleanup(adapter.stop)

    def local_transport(self, target_only=False):
        path = Path(self.work.name)/str(uuid4())
        path.mkdir()
        return RemoteGit(path, "github", "example/demo", "main", "feature", "credential-for-fixture",
                         target_only=target_only)

    def test_lease_stops_racing_target_even_when_new_tip_would_fast_forward(self):
        git = self.local_transport()
        diff = git.observe("main", "feature")
        self.swap = True
        with self.assertRaises(BridgeError):
            git.merge("main", "feature", diff, str(uuid4()))
        self.assertEqual(self.fixture.git("rev-parse", "main"), self.fixture.root)

    def test_receipt_recovery_needs_only_target_after_source_removed(self):
        git = self.local_transport()
        diff = git.observe("main", "feature")
        identity = str(uuid4())
        commit = git.merge("main", "feature", diff, identity)
        self.fixture.git("update-ref", "-d", "refs/heads/feature", diff["head"])
        current = self.local_transport(target_only=True)
        result = current.merged("main", dict(uncertain=dict(action="merge", id=identity), **diff))
        self.assertEqual(result, dict(diff=diff, merged=commit))
        self.assertIsNone(current.merged("main", dict(uncertain=dict(action="merge", id=str(uuid4())), **diff)))

    def test_account_url_and_token_cannot_be_derived_from_submitted_branch(self):
        for path in ["../demo", "example/demo?other", "example/demo.git", "example@other/demo", "example//demo"]:
            with self.assertRaises(BridgeError):
                pr_git.remote_url("github", path)
        with self.assertRaises(BridgeError):
            pr_git.remote_url("other", "example/demo")


class Authority(unittest.TestCase):
    def test_default_publication_is_draft_and_recovery_excludes_reused_branch(self):
        for provider in ["github", "gitlab"]:
            with self.subTest(provider=provider):
                github = provider == "github"
                identity = str(uuid4())
                job = dict(title="提案", source="feature", body="検証内容", work=dict(id=identity))
                sent = []
                def transport(url, token, method="GET", data=None):
                    if method == "POST":
                        sent.append(data)
                        return {"number": 14, "iid": 14}
                    self.assertNotIn("head=", url)
                    prior = dict(number=6, iid=6, source_branch="feature", target_branch="main",
                                 source_project_id=6, target_project_id=6,
                                 head=dict(ref="feature", repo=dict(full_name="ExAmPlE/Demo")), base=dict(ref="main"),
                                 body="past", description="past")
                    return [prior, dict(prior, number=14, iid=14, body=marker(identity), description=marker(identity))]
                api = Host(dict(provider=provider, path="example/demo", target="main", token="reader"), transport)
                self.assertEqual(api.publish(job, "writer"), 14)
                self.assertEqual(len(sent), 1)
                if github:
                    self.assertIs(sent[0]["draft"], True)
                else:
                    self.assertEqual(sent[0]["title"], "Draft: 提案")
                self.assertIn(marker(identity), sent[0]["body" if github else "description"])
                self.assertEqual(api.existing("feature", identity), 14)
                self.assertIsNone(api.existing("feature", str(uuid4())))
                with self.assertRaisesRegex(BridgeError, "duplicate"):
                    api.existing("feature")

    def test_unmapped_reviews_cannot_claim_current_gitlab_head(self):
        def transport(url, token):
            if url.endswith("/approvals"):
                return {"approved_by": [dict(user=dict(username="someone", id=4))]}
            return []
        api = Host(dict(provider="gitlab", path="group/demo", target="main", token="reader"), transport)
        results = api.gitlab_notes(dict(sha="a"*40, created_at="2025-01-01T00:00:00Z"), "/mr")
        self.assertIsNone(results[0]["head"])

    def test_multiple_members_cannot_share_one_upstream_identity(self):
        with self.assertRaises(BridgeError):
            Host(dict(provider="github", path="team/demo", target="main", token="reader",
                      actors={str(uuid4()): {"name": "dev"}, str(uuid4()): {"name": "DEV"}}))


if __name__ == "__main__":
    unittest.main()
