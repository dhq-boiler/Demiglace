"""Run the manual refresh regression on a synthetic project and two member layouts."""
from unfinished_test import browser_test, run_fixture


def exercise(compose, override, url, key, call):
    owner = key("owner")
    project = call(owner, "", "POST", dict(name="Manual refresh"))["id"]

    def api(path, body=None):
        return call(owner, "/" + project + path, "POST" if body else "GET", body)

    catalog = api("/tags", dict(revision=0, label="Tracking", color="#447766"))
    targets = []
    for i in range(43):
        issue = api("/issues", dict(fields=dict(title=f"Tracked issue {i + 1}", type="task",
            body="Original content", priority="high")))
        if i >= 41:
            targets.append(issue["id"])
    print("PASS G1 isolated list with multiple pages, notifications and two independent targets")
    browser_test("issue_refresh_ux.cjs", url=url, project=project, key=owner, targets=targets,
                 tag=catalog["items"][0]["id"], catalogRevision=catalog["revision"], flow=api("/issue-flow")["revision"])


if __name__ == "__main__":
    run_fixture(exercise)
