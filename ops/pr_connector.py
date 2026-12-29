"""Operator-owned, per-repository worker. The default invocation consumes at most one queued request."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import sys
import tempfile
import time
from urllib.parse import urlsplit
from uuid import UUID

from pr_git import BridgeError, LocalGit, RemoteGit, ref, remote_url, require
from pr_host import Host, bounded, request


@contextmanager
def checkout(binding, target, source, token, *, target_only=False):
    if binding.get("bare"):
        yield LocalGit(Path(binding["bare"]))
    else:
        with tempfile.TemporaryDirectory(prefix="dgpr-") as folder:
            yield RemoteGit(folder, binding["provider"], binding["path"], target, source, token, target_only=target_only)


class Connector:
    def __init__(self, binding, *, http=request, transport=request, git=checkout):
        self.binding = binding
        base = urlsplit(binding["server"])
        require(base.scheme == "https" and base.hostname and base.path in ("", "/") and
                not (base.username or base.password or base.query or base.fragment), "configuration")
        self.project = str(UUID(binding["project"]))
        self.repo = str(UUID(binding["repository"]))
        self.endpoint = f"https://{base.netloc}/api/projects/{self.project}/pulls/repositories/{self.repo}/connector"
        remote_url(binding["provider"], binding["path"])
        ref(binding["target"])
        require(binding["mode"] in ("independent", "linked") and binding["secret"].startswith("dp1."), "configuration")
        require(not binding.get("bare") or binding["mode"] == "independent", "configuration")
        self.http, self.git = http, git
        self.host = Host(binding, transport) if binding["mode"] == "linked" else None

    def call(self, action, job=None, **fields):
        data = dict(action=action, **fields)
        if job:
            data.update(number=job["number"], id=job["work"]["id"])
        return self.http(self.endpoint, self.binding["secret"], "POST", data, self.binding.get("ca"),
                         self.binding.get("client"))

    def authorize(self, job, observation=None):
        require(datetime.fromisoformat(job["work"]["until"].replace("Z", "+00:00")) >
                datetime.now(timezone.utc) + timedelta(seconds=5), "timeout")
        require(self.call("authorize", job, observation=observation).get("authorized") is True, "denied")

    def independent(self, job):
        action = job["work"]["action"]
        require(action in ("merge", "sync"), "denied")
        target, source = self.binding["target"], job["source"]
        token = self.binding.get("token")
        if action == "merge":
            require(self.binding.get("allowMerge") is True, "denied")
            if not self.binding.get("bare"):
                token = self.binding.get("actors", {}).get(job["work"]["actor"], {}).get("token")
                require(token, "denied")
        if action == "sync" and (job.get("uncertain") or {}).get("action") == "merge":
            # The source may already have been removed by the time the receipt is recovered.
            with self.git(self.binding, target, source, token, target_only=True) as git:
                receipt = git.merged(target, job)
                if receipt:
                    return receipt
        with self.git(self.binding, target, source, token) as git:
            diff = git.observe(target, source)
            result = {"diff": diff}
            if action == "merge":
                self.authorize(job, result)
                result["merged"] = git.merge(target, source, diff, job["work"]["id"])
            return result

    def linked(self, job):
        work, n = job["work"], job["external"]
        action = work["action"]
        host = self.host

        def diff(target, source):
            with self.git(self.binding, target, source, self.binding["token"]) as git:
                return git.observe(target, source)

        if action == "sync":
            if n is None:
                require((job.get("uncertain") or {}).get("action") == "publish")
                n = host.existing(job["source"], recovering=job["uncertain"]["id"])
                if n is None:
                    return {}
            return host.observe(n, diff)
        require(self.binding.get("allowPost") is True and
                (action != "merge" or self.binding.get("allowMerge") is True), "denied")
        user, token = host.identify(job)
        if action == "publish":
            require(n is None and not host.existing(job["source"]), "duplicate")
            self.authorize(job)
            n = host.publish(job, token)
        else:
            observation = host.observe(n, diff)
            origin = observation["origin"]
            require(origin["id"] == job["originId"] and origin["source"] == job["source"])
            if action in ("changes", "approve", "merge"):
                require(origin["author"].casefold() != user.casefold(), "denied")
            current, head, base, raw = host.read(n)
            current["title"] = bounded(current, current["title"], 160)
            current["body"] = bounded(current, current["body"], 12000)
            require(all(origin.get(k) == value for k, value in current.items()) and
                    (job["head"] is None or (head == job["head"] and (not base or base == job["base"]))))
            self.authorize(job, observation)
            host.change(job, token, raw)
            if action == "approve":
                self.approver = user
        return host.observe(n, diff)

    def once(self):
        job = self.call("claim")
        if not job.get("available"):
            return False
        try:
            repo = job["repo"]
            require(job["project"] == self.project and repo["id"] == self.repo and
                    all(repo[k] == self.binding[k] for k in ("provider", "path", "target", "mode")), "configuration")
            self.approver = None
            observation = self.linked(job) if self.host else self.independent(job)
            self.call("finish", job, observation=observation, upstreamActor=self.approver)
        except (BridgeError, OSError, KeyError, TypeError, ValueError, IndexError) as exc:
            cause = str(exc) if isinstance(exc, BridgeError) else "unavailable"
            # A lost receipt is reconciled by reading upstream. Never re-enter the write here.
            try:
                self.call("fail", job, error=cause)
            except BridgeError:
                pass
            raise BridgeError(cause) from exc
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--serve", action="store_true")
    options = parser.parse_args()
    while True:
        try:
            config = json.loads(options.config.read_text(encoding="utf-8"))
            done = Connector(config).once()
            if done:
                print("PR connector: processed", flush=True)
            if not options.serve:
                return 0
        except (BridgeError, OSError, KeyError, TypeError, ValueError) as error:
            reason = str(error) if isinstance(error, BridgeError) else "configuration"
            print("PR connector: " + reason, file=sys.stderr, flush=True)
            if not options.serve:
                return 1
        time.sleep(5)


if __name__ == "__main__":
    raise SystemExit(main())
