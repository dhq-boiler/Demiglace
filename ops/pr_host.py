"""One upstream PR/MR per linked request. All HTTP destinations derive from the operator binding."""
import json
import re
import ssl
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener
from uuid import UUID

from pr_git import BridgeError, ref, remote_url, require, sha


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(url, token, method="GET", body=None, ca=None, client=None):
    headers = {"Accept": "application/json", "User-Agent": "Demiglace-PR/1", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    payload = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    context = ssl.create_default_context(cafile=ca)
    if client:
        context.load_cert_chain(client["certificate"], client["key"])
    http = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=context))
    try:
        with http.open(Request(url, payload, headers, method=method), timeout=18) as reply:
            raw = reply.read(2**21 + 1)
            require(len(raw) <= 2**21, "limit")
            return json.loads(raw) if raw else {}
    except HTTPError as error:
        error.close()
        raise BridgeError({401: "denied", 403: "denied", 404: "missing", 409: "conflict",
                           422: "conflict", 429: "limit"}.get(error.code, "network")) from error
    except (OSError, ValueError) as error:
        raise BridgeError("network") from error


def position(path, side, line):
    if not path or not line:
        return None
    return dict(path=path, side=side, line=line)


def remark(key, author, kind, message, at, head=None, pos=None, resolved=None):
    return dict(id=key, author=author or "unknown", kind=kind, text=message or "", at=at, head=head,
                position=pos, resolved=resolved)


def marker(job_id):
    return "<!-- demiglace-pr-request:" + str(UUID(job_id)) + " -->"


def bounded(origin, text, size):
    raw = text.encode("utf-16-le")
    if len(raw) <= size*2:
        return text
    origin["truncated"] = True
    return raw[:(size-1)*2].decode("utf-16-le", errors="ignore") + "…"


def number(n):
    require(type(n) is int and 1 <= n <= 2147483647)
    return n


class Host:
    def __init__(self, binding, transport=request):
        self.provider, self.path, self.target = binding["provider"], binding["path"], binding["target"]
        remote_url(self.provider, self.path)
        ref(self.target)
        self.transport, self.token = transport, binding["token"]
        self.actors = binding.get("actors", {})
        self.accounts = {a["name"].casefold(): str(UUID(k)) for k, a in self.actors.items()}
        require(len(self.accounts) == len(self.actors), "configuration")
        self.github = self.provider == "github"
        self.api = "https://api.github.com" if self.github else "https://gitlab.com/api/v4"
        self.repo = "/repos/" + self.path if self.github else "/projects/" + quote(self.path, safe="")
        self.pulls = self.repo + ("/pulls" if self.github else "/merge_requests")

    def get(self, path):
        return self.transport(self.api + path, self.token)

    def pages(self, path):
        for page in range(1, 5):
            query = ("&" if "?" in path else "?") + "per_page=100&page=" + str(page)
            rows = self.get(path + query)
            require(isinstance(rows, list) and len(rows) <= 100)
            yield from rows
            if len(rows) < 100:
                return
        raise BridgeError("limit")

    def graphql(self, token, query, **variables):
        endpoint = self.api + "/graphql" if self.github else "https://gitlab.com/api/graphql"
        data = self.transport(endpoint, token, "POST", {"query": query, "variables": variables})
        require(not data.get("errors") and data.get("data"), "denied")
        return data["data"]

    def identify(self, job):
        actor = self.actors.get(job["work"]["actor"])
        require(actor and actor.get("token") and actor.get("name"), "denied")
        user = self.transport(self.api + "/user", actor["token"])
        name = user["login" if self.github else "username"]
        require(name.casefold() == actor["name"].casefold(), "denied")
        return name, actor["token"]

    def existing(self, source, recovering=None):
        ref(source)
        query = dict(state="all" if recovering else ("open" if self.github else "opened"))
        if self.github:
            query.update(base=self.target)
        else:
            query.update(target_branch=self.target, source_branch=source)
        matches = []
        for row in self.pages(self.pulls + "?" + urlencode(query)):
            if recovering:
                description = row.get("body" if self.github else "description") or ""
                if not description.rstrip().endswith(marker(recovering)):
                    continue
            if self.github:
                if (row["head"].get("repo") or {}).get("full_name", "").casefold() != self.path:
                    continue
                if row["head"]["ref"] == source and row["base"]["ref"] == self.target:
                    matches.append(number(row["number"]))
            elif (row["source_project_id"] == row["target_project_id"] and
                  row["source_branch"] == source and row["target_branch"] == self.target):
                matches.append(number(row["iid"]))
        require(len(matches) <= 1, "duplicate")
        return matches[0] if matches else None

    def read(self, n):
        url = self.pulls + "/" + str(number(n))
        row = self.get(url)
        if self.github:
            require(row["number"] == n and row["base"]["ref"] == self.target and
                    row["base"]["repo"]["full_name"].casefold() == self.path and
                    (row["head"].get("repo") or {}).get("full_name", "").casefold() == self.path)
            state = "merged" if row["merged"] else "closed" if row["state"] == "closed" else (
                "draft" if row["draft"] else "open")
            source, head, base = row["head"]["ref"], sha(row["head"]["sha"]), sha(row["base"]["sha"])
            author, body = row["user"]["login"], row["body"]
        else:
            require(row["iid"] == n and row["target_branch"] == self.target and
                    row["source_project_id"] == row["target_project_id"] == row["project_id"])
            state = {"opened": "draft" if row["draft"] else "open", "closed": "closed",
                     "merged": "merged"}.get(row["state"])
            require(state)
            source, head, base = row["source_branch"], sha(row["sha"]), None
            author, body = row["author"]["username"], row.get("description")
        ref(source)
        require(source != self.target)
        merged = (row.get("merge_commit_sha") or row.get("squash_commit_sha") or head) if state == "merged" else None
        return dict(id=str(row["id"]), number=n, title=row["title"], body=body or "", author=author,
                    source=source, state=state, merged=merged), head, base, row

    def observe(self, n, git_diff):
        origin, head, base, row = self.read(n)
        url = self.pulls + "/" + str(n)
        live = origin["state"] in ("open", "draft")
        diff = git_diff(self.target, origin["source"]) if live else None
        if live:
            require(diff["head"] == head and (not base or diff["base"] == base))
        if self.github:
            notes = self.github_notes(n, url)
            checks = self.github_checks(head) if live else "none"
            mergeable = row.get("mergeable") is True and row.get("mergeable_state") in ("clean", "has_hooks")
        else:
            notes = self.gitlab_notes(row, url)
            pipeline = row.get("head_pipeline")
            checks = "none" if not pipeline else ("unknown" if pipeline.get("sha") != head else
                {"success": "pass", "failed": "fail", "canceled": "fail"}.get(pipeline["status"], "pending"))
            mergeable = row.get("detailed_merge_status") == "mergeable" and row.get("blocking_discussions_resolved") is True
        current, current_head, current_base, _ = self.read(n)
        require(current == origin and (current_head, current_base) == (head, base))
        require(len(notes) <= 300, "limit")
        origin["title"] = bounded(origin, origin["title"], 160)
        origin["body"] = bounded(origin, origin["body"], 12000)
        for note in notes:
            note["text"] = bounded(origin, note["text"], 8000)
            if note["kind"] == "approve":
                note["account"] = self.accounts.get(note["author"].casefold())
        origin.update(remarks=sorted(notes, key=lambda x: (x["at"], x["id"])), checks=checks, mergeable=mergeable)
        return {"origin": origin, "diff": diff}

    def github_checks(self, head):
        base = self.repo + "/commits/" + head
        status = self.get(base + "/status")
        result = self.get(base + "/check-runs?per_page=100")
        runs = result["check_runs"]
        require(len(runs) == result["total_count"], "limit")
        if status["total_count"] == 0 and not runs:
            return "none"
        if status["total_count"] and status["state"] in ("error", "failure") or any(
                x["status"] == "completed" and x["conclusion"] not in ("success", "neutral", "skipped") for x in runs):
            return "fail"
        if status["total_count"] and status["state"] != "success" or any(x["status"] != "completed" for x in runs):
            return "pending"
        return "pass"

    def github_notes(self, n, url):
        notes = []
        for row in self.pages(self.repo + "/issues/" + str(n) + "/comments"):
            notes.append(remark("c" + str(row["id"]), row["user"]["login"], "comment", row["body"], row["created_at"]))
        for row in self.pages(url + "/reviews"):
            if row["state"] == "PENDING":
                continue
            kind = {"APPROVED": "approve", "CHANGES_REQUESTED": "changes",
                    "DISMISSED": "dismissed"}.get(row["state"], "comment")
            if kind != "comment" or row.get("body"):
                notes.append(remark("r" + str(row["id"]), row["user"]["login"], kind, row.get("body"),
                                    row["submitted_at"], row.get("commit_id")))
        lines = list(self.pages(url + "/comments"))
        if not lines:
            return notes
        # A REST review comment alone cannot establish that a thread is resolved.
        who, repo = self.path.split("/")
        data = self.graphql(self.token, """query($who:String!, $repo:String!, $n:Int!){
          repository(owner:$who,name:$repo){pullRequest(number:$n){
          reviewThreads(first:100){pageInfo{hasNextPage} nodes{isResolved comments(first:1){nodes{databaseId}}}}}}}""",
                            who=who, repo=repo, n=n)
        threads = data["repository"]["pullRequest"]["reviewThreads"]
        require(not threads["pageInfo"]["hasNextPage"], "limit")
        done = {x["comments"]["nodes"][0]["databaseId"]: x["isResolved"]
                for x in threads["nodes"] if x["comments"]["nodes"]}
        for row in lines:
            pos = position(row["path"], row["side"].lower(), row.get("line") or row.get("original_line"))
            resolved = done.get(row.get("in_reply_to_id", row["id"]), False)
            notes.append(remark("l" + str(row["id"]), row["user"]["login"], "inline", row["body"], row["created_at"],
                                row["commit_id"] if row.get("line") else row.get("original_commit_id"), pos, resolved))
        return notes

    def gitlab_notes(self, row, url):
        notes = []
        for thread in self.pages(url + "/discussions"):
            for note in thread["notes"]:
                if note.get("system"):
                    continue
                location = note.get("position") or {}
                right = bool(location.get("new_line"))
                pos = position(location.get("new_path" if right else "old_path"), "right" if right else "left",
                               location.get("new_line" if right else "old_line"))
                notes.append(remark("d" + str(note["id"]), note["author"]["username"], "inline" if pos else "comment",
                                    note["body"], note["created_at"], location.get("head_sha"), pos,
                                    note.get("resolved", False) if note.get("resolvable") else None))
        approvals = self.get(url + "/approvals")
        for review in approvals["approved_by"]:
            user = review["user"]
            notes.append(remark("a" + str(user["id"]), user["username"], "approve", "",
                                review.get("approved_at") or row["created_at"]))
        for review in self.pages(url + "/reviewers"):
            if review["state"] == "requested_changes":
                user = review["user"]
                notes.append(remark("r" + str(user["id"]), user["username"], "changes", "",
                                    review.get("created_at") or row["updated_at"], row["sha"]))
        return notes

    def publish(self, job, token):
        ref(job["source"])
        ready = job["work"].get("publishReady") is True
        description = job["body"].rstrip() + "\n\n" + marker(job["work"]["id"])
        body = {"title": job["title"]}
        if self.github:
            body.update(head=job["source"], base=self.target, body=description, draft=not ready)
        else:
            if not ready and not re.match(r"^(?:draft:|\[draft\]|\(draft\))", body["title"], re.I):
                body["title"] = "Draft: " + body["title"]
            body.update(source_branch=job["source"], target_branch=self.target, description=description)
        result = self.transport(self.api + self.pulls, token, "POST", body)
        return number(result["number" if self.github else "iid"])

    def change(self, job, token, row):
        n, work = number(job["external"]), job["work"]
        url = self.pulls + "/" + str(n)
        action, message, pos = work["action"], work.get("text") or "", work.get("position")
        def send(method, resource, **body):
            return self.transport(self.api + resource, token, method, body)
        if action == "merge":
            result = send("PUT", url + "/merge", sha=sha(job["head"]))
            require(result.get("merged") if self.github else result.get("state") == "merged", "conflict")
        elif action == "comment":
            path = self.repo + f"/issues/{n}/comments" if self.github else url + "/notes"
            send("POST", path, body=message)
        elif action == "inline":
            right = pos["side"] == "right"
            if self.github:
                send("POST", url + "/comments", body=message, commit_id=sha(job["head"]),
                     path=pos["path"], side=pos["side"].upper(), line=pos["line"])
            else:
                refs = row["diff_refs"]
                require(refs["head_sha"] == job["head"])
                position = {key: sha(refs[key]) for key in ("base_sha", "start_sha", "head_sha")}
                position.update(position_type="text", new_path=pos["path"], old_path=pos["path"])
                position["new_line" if right else "old_line"] = pos["line"]
                send("POST", url + "/discussions", body=message, position=position)
        elif action in ("approve", "changes"):
            if self.github:
                send("POST", url + "/reviews", event="APPROVE" if action == "approve" else "REQUEST_CHANGES",
                     commit_id=sha(job["head"]), body=message)
            elif action == "approve":
                send("POST", url + "/approve", sha=sha(job["head"]))
            else:
                result = self.graphql(token, """mutation($path:ID!, $iid:String!){
                  mergeRequestRequestChanges(input:{projectPath:$path,iid:$iid}){errors}}""", path=self.path, iid=str(n))
                require(not result["mergeRequestRequestChanges"]["errors"], "denied")
        elif action == "ready":
            if self.github:
                result = self.graphql(token, """mutation($id:ID!){
                  markPullRequestReadyForReview(input:{pullRequestId:$id}){pullRequest{id}}}""", id=row["node_id"])
                require(result["markPullRequestReadyForReview"]["pullRequest"]["id"] == row["node_id"])
            else:
                title = re.sub(r"^(?:draft:|\[draft\]|\(draft\))\s*", "", row["title"], flags=re.I)
                require(title and title != row["title"], "unsupported")
                send("PUT", url, title=title)
        elif action in ("close", "reopen"):
            if self.github:
                send("PATCH", url, state="closed" if action == "close" else "open")
            else:
                send("PUT", url, state_event=action)
        else:
            raise BridgeError("unsupported")
