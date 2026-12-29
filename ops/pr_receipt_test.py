"""Long-running boundary test with the real lease on a disposable Web and a local bare Git."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep

from pr_connector import Connector
from pr_git import LocalGit
from pr_test import Site


def receipt(site):
    repo = site.call(site.repos, dict(provider="github", path="example/receipt", target="main"))
    binding = dict(site.connect(repo), bare=str(site.bare.bare))
    worker = Connector(binding)
    site.create(repo, draft=False)
    site.act("sync")
    assert worker.once()
    site.act("approve", site.reviewer)
    site.act("pass", site.reviewer, text="対象の先端と結果を確認")
    site.act("merge", site.reviewer, text="ローカルで統合を実施し受領のみ遅延", confirm=True)
    job = worker.call("claim")
    assert job["available"] and job["work"]["action"] == "merge"
    git = LocalGit(site.bare.bare)
    data = {"diff": git.observe("main", "feature")}
    worker.authorize(job, data)
    data["merged"] = git.merge("main", "feature", data["diff"], job["work"]["id"])
    number = site.number
    endpoint = site.repos + "/" + repo["id"] + "/connector"
    finish = dict(action="finish", id=job["work"]["id"], number=number, observation=data)
    site.act("cancel", site.reviewer, 409)
    assert not worker.once()
    print("PASS authorized local update, second claim and early cancellation refused", flush=True)

    site.create(repo, source="test-lease", draft=False)
    site.act("sync")
    pending = worker.call("claim")
    assert pending["available"] and pending["number"] == site.number
    expires = datetime.fromisoformat(pending["work"]["until"].replace("Z", "+00:00"))
    print("Awaiting the server deadline for both receipts", expires.isoformat(), flush=True)
    # A mocked clock would not exercise the server's time and persisted authorization together.
    sleep(max(0, (expires-datetime.now(timezone.utc)).total_seconds())+2)
    site.call(endpoint, dict(action="finish", id=pending["work"]["id"], number=site.number,
                            observation={"diff": data["diff"]}), 409, binding["secret"])
    assert not worker.once() and site.detail()["item"]["error"] == "timeout"
    print("PASS expired unapproved read rejected and cleared", flush=True)
    site.call(endpoint, finish, 200, binding["secret"])
    site.call(endpoint, finish, 409, binding["secret"])
    item = site.detail(number)["item"]
    assert item["state"] == "merged" and not item["uncertain"] and not item["work"]
    assert item["merged"] == data["merged"] == site.bare.git("rev-parse", "main")
    assert site.call(site.root + "/issues/" + site.issue)["item"]["state"] == "open"
    print("PASS late authorized receipt recorded once, no integration retry, issue stays open", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    with TemporaryDirectory() as tmp:
        site = Site()
        try:
            site.setup(Path(tmp))
            receipt(site)
        finally:
            if hasattr(site, "bare"):
                site.bare.doCleanups()
            site.compose("down", "-v", "--rmi", "local")
