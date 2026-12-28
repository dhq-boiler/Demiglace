"""Local #88 trial. All writes target a fresh synthetic Git repository."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


class Blocked(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


MAIN = "refs/heads/main"
LOG = "refs/demiglace/history"
ZERO = "0" * 40


class Trial:
    def __init__(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_AUTHOR_NAME="Trial", GIT_AUTHOR_EMAIL="trial@example.invalid",
                        GIT_COMMITTER_NAME="Trial", GIT_COMMITTER_EMAIL="trial@example.invalid")
        self.git("init", "--bare", "--template=", "--object-format=sha1", "-b", "main")
        self.empty = self.git("mktree")
        self.git("update-ref", MAIN, self.commit(self.empty, "initial"))

    def git(self, *args, data=""):
        # Git's update-ref stdin protocol needs LF even on Windows.
        p = subprocess.run(["git", *args], cwd=self.root, env=self.env, input=data.encode(),
                           capture_output=True)
        if p.returncode:
            if args[0] == "merge-tree" and p.returncode == 1:
                raise Blocked("conflict")
            if args[0] == "update-ref" and "--stdin" in args:
                raise Blocked("transaction rejected: " + p.stderr.decode(errors="replace"))
            raise RuntimeError(p.stderr)
        return p.stdout.decode().strip()

    def commit(self, tree, message, *parents):
        return self.git("commit-tree", tree, *(x for p in parents for x in ("-p", p)),
                        "-F", "-", data=message)

    def ref(self, name):
        return self.git("rev-parse", "--verify", name)

    def snapshot(self):
        tip = self.git("for-each-ref", "--format=%(objectname)", LOG)
        if not tip:
            return ZERO, {"branches": {}, "prs": {}}
        return tip, json.loads(self.git("show", "-s", "--format=%B", tip))

    def save(self, tip, state, event, *commands):
        state["event"] = event
        new = self.commit(self.empty, json.dumps(state, sort_keys=True),
                          *([] if tip == ZERO else [tip]))
        # Separate writes could leave a moved main without an audit record.
        self.git("update-ref", "--stdin", data="\n".join(
            [*commands, f"update {LOG} {new} {tip}", ""]))

    def claim(self, branch, worker, owner=None):
        tip, s = self.snapshot()
        self.git("check-ref-format", "refs/heads/" + branch)
        require(branch != "main" and branch not in s["branches"], "occupied")
        base = self.ref(MAIN)
        s["branches"][branch] = dict(worker=worker, owner=owner, start=base)
        self.save(tip, s, "claim", f"create refs/heads/{branch} {base}", f"verify {MAIN} {base}")

    def stop(self, branch, worker):
        tip, s = self.snapshot()
        b = s["branches"][branch]
        require(b["worker"] == worker, "wrong worker")
        ref = "refs/heads/" + branch
        b["stop"] = self.ref(ref)
        self.save(tip, s, "stop", f"verify {ref} {b['stop']}")

    def handover(self, branch, worker, owner=None):
        tip, s = self.snapshot()
        b = s["branches"][branch]
        ref = "refs/heads/" + branch
        head = self.ref(ref)
        require(b.get("stop") == head, "stop required")
        s["branches"][branch] = dict(worker=worker, owner=owner, start=head, previous=b)
        self.save(tip, s, "handover", f"verify {ref} {head}")

    def submit(self, pr, branch, issues, requires=()):
        tip, s = self.snapshot()
        require(branch in s["branches"] and issues and pr not in s["prs"], "invalid PR")
        require(all(p["branch"] != branch for p in s["prs"].values()), "duplicate branch")
        require(all(k in s["prs"] for k in requires), "unknown dependency")
        s["prs"][pr] = dict(branch=branch, issues=issues, requires=requires, status="open")
        self.save(tip, s, "submit")

    def withdraw(self, pr):
        tip, s = self.snapshot()
        p = s["prs"][pr]
        require(p["status"] == "open", "closed")
        p["status"] = "withdrawn"
        self.save(tip, s, "withdraw")

    def candidate(self, s, pr, rules):
        p = s["prs"][pr]
        require(p["status"] == "open", "closed")
        require(all(s["prs"][k]["status"] == "merged" for k in p["requires"]), "dependency")
        branch = p["branch"]
        actor = s["branches"][branch]
        require("stop" not in actor, "stopped")
        base, head = self.ref(MAIN), self.ref("refs/heads/" + branch)
        require(self.git("rev-list", "-1", head, "--not", base), "already integrated")
        tree = self.git("merge-tree", "--write-tree", base, head)
        require(tree != self.ref(base + "^{tree}"), "no change; reconcile")
        return dict(pr=pr, branch=branch, actor=actor, issues=p["issues"], base=base,
                    head=head, tree=tree, rules=rules)

    @staticmethod
    def checks(c):
        return f"verify refs/heads/{c['branch']} {c['head']}", f"verify {MAIN} {c['base']}"

    def combined(self, state, order, rules):
        require(len(order) >= 2 and len(set(order)) == len(order), "order")
        base = parent = self.ref(MAIN)
        parts = []
        included = set()
        for pr in order:
            item = state["prs"][pr]
            require(item["status"] == "open", "closed")
            require(all(k in included or state["prs"][k]["status"] == "merged"
                        for k in item["requires"]), "dependency")
            branch = item["branch"]
            actor = state["branches"][branch]
            require("stop" not in actor, "stopped")
            head = self.ref("refs/heads/" + branch)
            tree = self.git("merge-tree", "--write-tree", parent, head)
            require(tree != self.ref(parent + "^{tree}"), "no change; reconcile")
            parts.append(dict(pr=pr, branch=branch, head=head, actor=actor, issues=item["issues"], tree=tree))
            # The next merge needs both parents, but transient commit timestamps are not evidence.
            parent = self.commit(tree, "trial " + pr, parent, head)
            included.add(pr)
        return dict(base=base, parts=parts, tree=parts[-1]["tree"], rules=rules)

    def record_combined(self, candidate, judge, passed, evidence):
        tip, state = self.snapshot()
        order = [part["pr"] for part in candidate["parts"]]
        current = self.combined(state, order, candidate["rules"])
        require(current == candidate, "stale")
        require(evidence and type(passed) is bool, "incomplete")
        checks = [f"verify {MAIN} {current['base']}"]
        for part in current["parts"]:
            self.independent(part["actor"], judge)
            checks.append(f"verify refs/heads/{part['branch']} {part['head']}")
        state["combined"] = dict(candidate=current, judge=judge, passed=passed,
                                 evidence=evidence, digest=hashlib.sha256(evidence.encode()).hexdigest())
        self.save(tip, state, "combined", *checks)

    @staticmethod
    def independent(actor, judge):
        while actor:
            require(judge and judge not in (actor["worker"], actor["owner"]), "role")
            actor = actor.get("previous")

    def record(self, candidate, judge, passed, evidence):
        tip, s = self.snapshot()
        c = self.candidate(s, candidate["pr"], candidate["rules"])
        require(c == candidate, "stale")
        self.independent(c["actor"], judge)
        require(evidence and type(passed) is bool, "incomplete")
        s["prs"][c["pr"]]["result"] = dict(candidate=c, judge=judge, passed=passed,
            evidence=evidence, digest=hashlib.sha256(evidence.encode()).hexdigest())
        self.save(tip, s, "record", *self.checks(c))

    def integrate(self, pr, rules, *, before_write=None):
        tip, s = self.snapshot()
        p = s["prs"][pr]
        if p["status"] == "merged":
            return p["merge"]
        c = self.candidate(s, pr, rules)
        result = p.get("result", {})
        require(result.get("candidate") == c and result["passed"], "retest")
        merge = self.commit(c["tree"], "synthetic " + pr, c["base"], c["head"])
        p.update(status="merged", merge=merge)
        if before_write:
            before_write()
        self.save(tip, s, "merge", self.checks(c)[0], f"update {MAIN} {merge} {c['base']}")
        return merge

    def remaining(self, issue):
        return {k: p["status"] for k, p in self.snapshot()[1]["prs"].items()
                if issue in p["issues"] and p["status"] != "merged"}

    def history(self):
        return [json.loads(line) for line in self.git("log", "--format=%s", LOG).splitlines()]

    def audit(self, merge):
        for state in self.history():
            if state["event"] == "merge":
                for p in state["prs"].values():
                    if p.get("merge") == merge:
                        return p["result"]
        raise KeyError(merge)
