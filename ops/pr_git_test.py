import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from pr_git import BridgeError, LocalGit


class LocalGitTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.bare = Path(directory.name) / "fixture.git"
        self.env = {
            key: value for key, value in os.environ.items()
            if not key.upper().startswith("GIT_")
        }
        self.env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_AUTHOR_NAME="Fixture Author",
            GIT_AUTHOR_EMAIL="author@example.invalid",
            GIT_COMMITTER_NAME="Fixture Author",
            GIT_COMMITTER_EMAIL="author@example.invalid",
        )
        self.raw_git("init", "--bare", "--initial-branch=main", str(self.bare))
        self.root = self.commit(
            "root", {"共通.txt": b"original\n", "remove.txt": b"remove me\n"}
        )
        self.base = self.commit("target change", {"target.txt": b"target\n"}, self.root)
        self.head = self.commit(
            "提案の変更",
            {"共通.txt": b"updated\n", "remove.txt": None,
             "追加.txt": b"added\n", "binary.bin": b"\x00\xff\x01"},
            self.root,
        )
        self.git("update-ref", "refs/heads/main", self.base)
        self.git("update-ref", "refs/heads/feature", self.head)
        self.local = LocalGit(self.bare)

    def raw_git(self, *args, data=None):
        return subprocess.run(
            ["git", *args], input=data, check=True, capture_output=True,
            env=self.env, cwd=self.bare.parent,
        ).stdout.decode("utf-8").strip()

    def git(self, *args, data=None):
        return self.raw_git("--git-dir", str(self.bare), *args, data=data)

    def commit(self, subject, changes, parent=None):
        if parent is None:
            self.git("read-tree", "--empty")
        else:
            self.git("read-tree", parent)
        for path, content in changes.items():
            if content is None:
                entry = f"0 {'0' * len(parent)}\t{path}\n"
                self.git("update-index", "--index-info", data=entry.encode("utf-8"))
            else:
                blob = self.git("hash-object", "-w", "--stdin", data=content)
                self.git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
        tree = self.git("write-tree")
        parents = ["-p", parent] if parent is not None else []
        return self.git("commit-tree", tree, *parents, data=(subject + "\n").encode("utf-8"))

    def observe(self):
        return self.local.observe("main", "feature")

    def test_observe_reports_feature_changes_since_merge_base(self):
        diff = self.observe()
        self.assertEqual((diff["base"], diff["head"]), (self.base, self.head))
        self.assertFalse(diff["conflict"])
        self.assertEqual(diff["commits"], [
            {"sha": self.head, "subject": "提案の変更", "author": "Fixture Author"}
        ])
        files = {file["path"]: file for file in diff["files"]}
        self.assertEqual({path: file["status"] for path, file in files.items()}, {
            "共通.txt": "modified", "追加.txt": "added",
            "remove.txt": "removed", "binary.bin": "added",
        })
        for path, lines in {
            "共通.txt": ("-original", "+updated"),
            "追加.txt": ("+added",),
            "remove.txt": ("-remove me",),
        }.items():
            with self.subTest(path=path):
                self.assertFalse(files[path]["binary"])
                self.assertTrue(files[path]["patch"].startswith("@@"))
                for line in lines:
                    self.assertIn(line, files[path]["patch"].splitlines())
        self.assertTrue(files["binary.bin"]["binary"])
        self.assertEqual(files["binary.bin"]["patch"], "")

    def test_merge_advances_target_to_a_two_parent_commit(self):
        diff = self.observe()
        merged = self.local.merge("main", "feature", diff, str(uuid4()))
        self.assertEqual(self.git("rev-parse", "refs/heads/main"), merged)
        self.assertEqual(self.git("rev-parse", "refs/heads/feature"), self.head)
        self.assertEqual(self.git("show", "-s", "--format=%P", merged).split(),
                         [self.base, self.head])
        self.assertEqual(self.git("rev-parse", f"{merged}^{{tree}}"), diff["tree"])
        self.assertEqual(self.git("show", f"{merged}:target.txt"), "target")
        self.assertEqual(self.git("show", f"{merged}:共通.txt"), "updated")

    def test_merge_rejects_a_replaced_target_or_proposal_ref(self):
        for branch, original in (("main", self.base), ("feature", self.head)):
            with self.subTest(branch=branch):
                diff = self.observe()
                replacement = self.commit("replacement", {"new.txt": b"new\n"}, self.root)
                ref = f"refs/heads/{branch}"
                self.git("update-ref", ref, replacement, original)
                try:
                    self.assert_merge_rejected(
                        diff, replacement if branch == "main" else self.base
                    )
                finally:
                    self.git("update-ref", ref, original, replacement)

    def test_conflicting_changes_have_no_tree_and_cannot_be_merged(self):
        conflicting_base = self.commit("conflict", {"共通.txt": b"conflict\n"}, self.base)
        self.git("update-ref", "refs/heads/main", conflicting_base, self.base)
        diff = self.observe()
        self.assertTrue(diff["conflict"])
        self.assertIsNone(diff["tree"])
        self.assert_merge_rejected(diff, conflicting_base)

    def test_revision_syntax_is_rejected_in_either_branch(self):
        diff = self.observe()
        for target, proposal in (("main~1", "feature"), ("main", "feature~1"),
                                 ("--all", "feature"), ("main", "--all")):
            with self.subTest(target=target, proposal=proposal):
                with self.assertRaises(BridgeError):
                    self.local.observe(target, proposal)
                self.assert_merge_rejected(diff, self.base, target, proposal)

    def assert_merge_rejected(self, diff, target_sha, target="main", proposal="feature"):
        with self.assertRaises(BridgeError):
            self.local.merge(target, proposal, diff, str(uuid4()))
        self.assertEqual(self.git("rev-parse", "refs/heads/main"), target_sha)


if __name__ == "__main__":
    unittest.main()
