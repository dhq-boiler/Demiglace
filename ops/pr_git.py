"""Read objects without checking out the submitted tree. Only an explicit merge advances a ref."""
import base64
import os
from pathlib import Path
import re
import subprocess
import tempfile
from uuid import UUID

from justice_env import child_env


class BridgeError(Exception):
    pass


def require(ok, error="changed"):
    if not ok:
        raise BridgeError(error)


def ref(branch):
    require(isinstance(branch, str) and branch != "HEAD" and ".." not in branch and
            re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./-]{0,159}", branch) and
            all(p and not p.startswith(".") and not p.lower().endswith((".", ".lock"))
                for p in branch.split("/")), "configuration")
    return "refs/heads/" + branch


def sha(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{40}", value))
    return value


def git_env():
    return dict(child_env(), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
                GIT_ALLOW_PROTOCOL="", GIT_OPTIONAL_LOCKS="0", GIT_ATTR_NOSYSTEM="1", LC_ALL="C",
                GIT_AUTHOR_NAME="Demiglace", GIT_COMMITTER_NAME="Demiglace",
                GIT_AUTHOR_EMAIL="pulls@demiglace.invalid", GIT_COMMITTER_EMAIL="pulls@demiglace.invalid")


def run(repo, *args, data=b"", env=None, conflict=False, limit=1024*1024):
    cmd = ["git", "--no-replace-objects", "--literal-pathspecs", "-C", str(repo),
           "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false",
           "-c", "credential.helper=", "-c", "http.followRedirects=false", *args]
    try:
        with tempfile.TemporaryFile() as output:
            result = subprocess.run(cmd, input=data, stdout=output, stderr=subprocess.DEVNULL,
                                    env=env or git_env(), timeout=75)
            if result.returncode == 1 and conflict:
                return None
            require(not result.returncode, "network" if env else "changed")
            require(output.tell() <= limit, "limit")
            output.seek(0)
            return output.read()
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise BridgeError("timeout" if isinstance(exc, subprocess.TimeoutExpired) else "configuration") from exc


def text(data):
    try:
        return data.decode("utf-8")
    except UnicodeError as exc:
        raise BridgeError("unsupported") from exc


def message(job_id):
    return "Merge Demiglace request " + str(UUID(job_id))


class LocalGit:
    def __init__(self, repo):
        self.path = Path(repo).resolve(strict=True)
        require(self.git("rev-parse", "--is-bare-repository") == "true" and
                Path(self.git("rev-parse", "--absolute-git-dir")).resolve() == self.path and
                self.git("rev-parse", "--show-object-format") == "sha1", "configuration")

    def git(self, *args, **kwargs):
        return text(run(self.path, *args, **kwargs)).strip()

    def tips(self, target, source):
        require(source != target, "configuration")
        return tuple(sha(self.git("rev-parse", "--verify", ref(name) + "^{commit}")) for name in (target, source))

    def tree(self, base, head):
        value = run(self.path, "merge-tree", "--write-tree", sha(base), sha(head), conflict=True)
        return None if value is None else sha(text(value).strip())

    def changes(self, base, head):
        tree = self.tree(base, head)
        start = sha(self.git("merge-base", base, head))
        log = run(self.path, "log", "--topo-order", "--reverse", "--max-count=201", "--encoding=UTF-8",
                  "-z", "--format=%H%x00%an%x00%s", base + ".." + head, "--")
        commits = []
        if log:
            entries = text(log[:-1]).split("\0")
            require(len(entries) % 3 == 0 and len(entries) <= 600, "limit")
            for i in range(0, len(entries), 3):
                commits.append(dict(sha=sha(entries[i]), author=entries[i+1], subject=entries[i+2]))
        flags = ["diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-color", "--no-relative"]
        paths = run(self.path, *flags, "--name-status", "-z", start, head, "--")
        names = text(paths[:-1]).split("\0") if paths else []
        require(len(names) <= 200 and len(names) % 2 == 0, "limit")
        files = []
        size = 0
        for i in range(0, len(names), 2):
            code, path = names[i:i+2]
            require(code in ("M", "T", "D", "A") and len(path) <= 512 and
                    not any(ord(c) < 32 for c in path), "unsupported")
            status = {"A": "added", "D": "removed"}.get(code, "modified")
            raw = run(self.path, *flags, "--unified=3", start, head, "--", path)
            size += len(raw)
            require(size <= 240*1024, "limit")
            offset = raw.find(b"\n@@ ")
            # Git may suppress a patch for a binary file, a mode change, or a type replacement.
            binary = b"\nBinary files " in raw or code == "T"
            patch = "" if offset < 0 or binary else text(raw[offset+1:])
            files.append(dict(path=path, status=status, patch=patch, binary=binary))
        return dict(base=base, head=head, tree=tree, conflict=tree is None, commits=commits, files=files)

    def observe(self, target, source):
        base, head = self.tips(target, source)
        diff = self.changes(base, head)
        require((base, head) == self.tips(target, source))
        return diff

    def candidate(self, target, source, diff, job_id):
        base, head = self.tips(target, source)
        require((base, head) == (diff["base"], diff["head"]))
        tree = self.tree(base, head)
        require(tree and tree == diff["tree"] and diff["files"] and diff["commits"], "conflict")
        return sha(self.git("commit-tree", tree, "-p", base, "-p", head, "-m", message(job_id)))

    def merge(self, target, source, diff, job_id):
        commit = self.candidate(target, source, diff, job_id)
        # Two independent update-ref processes would leave a window for the proposal to move.
        commands = ("start\n"
                    f"verify {ref(source)} {diff['head']}\n"
                    f"update {ref(target)} {commit} {diff['base']}\n"
                    f"create refs/demiglace/merges/{UUID(job_id)} {commit}\n"
                    "prepare\ncommit\n")
        self.git("update-ref", "--stdin", data=commands.encode("ascii"))
        return commit

    def merged(self, target, job):
        old = job.get("uncertain")
        if not old or old["action"] != "merge":
            return None
        base, head = sha(job["base"]), sha(job["head"])
        tip = sha(self.git("rev-parse", "--verify", ref(target)))
        commit = self.git("log", "-1", "--first-parent", "--fixed-strings", "--grep=" + message(old["id"]),
                          "--format=%H", base + ".." + tip, "--")
        if not commit:
            return None
        identity = self.git("show", "-s", "--format=%T %P %s", sha(commit))
        require(identity == f"{sha(job['tree'])} {base} {head} {message(old['id'])}")
        return {"diff": self.changes(base, head), "merged": commit}


def remote_url(provider, path):
    require(provider in ("github", "gitlab") and len(path) <= 160 and
            re.fullmatch(r"[a-z0-9_][a-z0-9_.-]*(/[a-z0-9_][a-z0-9_.-]*)+", path) and
            not path.endswith(".git"), "configuration")
    return f"https://{provider}.com/{path}.git"


class RemoteGit(LocalGit):
    def __init__(self, folder, provider, path, target, source, token, *, target_only=False):
        self.url = remote_url(provider, path)
        self.refs = [ref(target)] if target_only else [ref(target), ref(source)]
        require(source != target, "configuration")
        self.env = dict(git_env(), GIT_ALLOW_PROTOCOL="https")
        if token:
            user = "x-access-token" if provider == "github" else "oauth2"
            auth = base64.b64encode((user + ":" + token).encode()).decode("ascii")
            self.env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraHeader",
                            GIT_CONFIG_VALUE_0="Authorization: Basic " + auth)
        run(folder, "init", "--bare", "--template=", "--object-format=sha1", ".")
        run(folder, "fetch", "--no-tags", "--no-recurse-submodules", self.url,
            *(name + ":" + name for name in self.refs), env=self.env)
        super().__init__(folder)

    def merge(self, target, source, diff, job_id):
        commit = self.candidate(target, source, diff, job_id)
        current = self.git("ls-remote", "--refs", self.url, *self.refs, env=self.env)
        require(set(current.splitlines()) == {diff["base"] + "\t" + ref(target), diff["head"] + "\t" + ref(source)})
        # The first parent is the approved base. The explicit lease prevents even a fast-forward race.
        self.git("push", "--no-verify", "--porcelain", "--recurse-submodules=no",
                 "--force-with-lease=" + ref(target) + ":" + diff["base"], self.url,
                 commit + ":" + ref(target), env=self.env)
        return commit
