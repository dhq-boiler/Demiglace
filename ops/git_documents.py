"""Publish only selected Markdown blobs to the read-only Demiglace Git documents mount."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from uuid import UUID

KINDS = ("requirements", "basic", "detailed")
MANUALS = ("design", "routine", "incident", "maintenance", "infrastructure", "recovery")


def git(repo, *args, data=None):
    result = subprocess.run(["git", "--no-replace-objects", "-C", str(repo), *args],
                            env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0"),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, input=data, timeout=90)
    if result.returncode:
        raise ValueError("Gitの取得に失敗しました。リポジトリ、権限、ブランチ、接続を確認してください。")
    return result.stdout


def valid_text(s, limit):
    return isinstance(s, str) and bool(s.strip()) and len(s.encode("utf-16-le")) <= limit*2 and not re.search(
        r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", s)


def valid_path(s):
    return valid_text(s, 240) and "\\" not in s and all(part not in ("", ".", "..") for part in s.split("/"))


def chapters(repo, commit, roots, kinds=KINDS):
    listing = git(repo, "ls-tree", "-r", "-z", commit, "--", *[":(literal)"+r for r in roots])
    entries = []
    for line in listing.split(b"\0"):
        if not line:
            continue
        meta, raw = line.split(b"\t", 1)
        if not raw.lower().endswith(b".md"):
            continue
        path = raw.decode("utf8")
        matches = [i for i, root in enumerate(roots) if path == root or path.startswith(root+"/")]
        if not matches:
            continue
        mode, kind, oid = meta.split()
        if mode not in (b"100644", b"100755") or kind != b"blob" or not valid_path(path):
            raise ValueError("通常のMarkdownファイルと安全な相対パスが必要です。")
        entries.append((max(matches, key=lambda i: len(roots[i])), path, oid))
    if not 1 <= len(entries) <= 96:
        raise ValueError("1版につき1〜96章を指定してください。")
    batch = b"".join(oid+b"\n" for _, _, oid in entries)
    sizes = git(repo, "cat-file", "--batch-check=%(objectsize)", data=batch).splitlines()
    if len(sizes) != len(entries) or any(int(s) > 144000 for s in sizes) or sum(map(int, sizes)) > 1200000:
        raise ValueError("章または文書全体が大きすぎます。")
    blobs = git(repo, "cat-file", "--batch", data=batch)
    files, offset, total = [], 0, 0
    for (index, path, oid), size in zip(entries, sizes):
        header, start = blobs.index(b"\n", offset), offset
        if blobs[start:header] != oid+b" blob "+size:
            raise ValueError("Gitオブジェクトを照合できません。")
        offset = header+1+int(size)+1
        body = blobs[header+1:offset-1].decode("utf8")
        length = len(body.encode("utf-16-le"))//2
        total += length
        if "\0" in body or not body.strip() or length > 48000 or total > 400000:
            raise ValueError("各章は空でないUTF-8の48,000文字以内、全体で400,000文字以内です。")
        if kinds == MANUALS:
            parts = path[len(roots[index])+1:].split("/")
            if len(parts) < 3 or not valid_text(parts[0],90) or not valid_text(parts[1],60):
                raise ValueError("手順書は種類別のフォルダーの下にサービス/環境/章.md で配置してください。")
        files.append(dict(kind=kinds[index], path=path, body=body))
    return files


def snapshot(config, previous=None):
    project = str(UUID(config["project"]))
    repo = Path(config["repository"]).resolve(strict=True)
    label, target, work = config["label"], config["target"], config.get("proposal")
    kinds = MANUALS if config.get("mode") == "runbooks" else KINDS
    roots = [config["paths"][k].rstrip("/") for k in kinds]
    if not valid_text(label, 80) or not all(map(valid_path, roots)) or len(set(roots)) != len(kinds):
        raise ValueError("表示名と、種類別に重複のない相対パスを指定してください。")
    if kinds == MANUALS and any(r.startswith(p+"/") for r in roots for p in roots):
        raise ValueError("手順書の種類ごとに別のフォルダーを指定してください。")
    branches = [target] if work is None else [target, work]
    if len(set(branches)) != len(branches):
        raise ValueError("統合先と作業ブランチは別にしてください。")
    for name in branches:
        if not valid_text(name, 160) or name.startswith("-"):
            raise ValueError("ブランチ名を確認してください。")
        git(repo, "check-ref-format", "refs/heads/"+name)
    remote = config.get("remote")
    source = str(repo)
    fetched = datetime.now(timezone.utc).isoformat()
    with tempfile.TemporaryDirectory() as tmp:
        if remote is not None:
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", remote):
                raise ValueError("リモート名を確認してください。")
            source = git(repo, "remote", "get-url", remote).decode("utf8").strip()
            if not (source.startswith(("https://", "ssh://", "file://")) or
                    re.match(r"^[\w.-]+@[\w.-]+:", source) or Path(source).is_absolute()):
                raise ValueError("Gitの接続方式を確認してください。")
            refs = ["refs/heads/"+name for name in branches]
            remote_refs = {ref.decode(): oid.decode() for oid,ref in
                           (line.split(b"\t",1) for line in git(repo,"ls-remote","--heads","--",source,*refs).splitlines())}
            if refs[0] not in remote_refs:
                raise ValueError("統合先のブランチを取得できません。")
            if work and refs[1] not in remote_refs:
                branches.remove(work)
            # Unchanged remote refs do not warrant downloading another full shallow tree.
            if (previous and previous["project"] == project and previous["roots"] == roots and
                    previous["repository"] == hashlib.sha256(source.encode()).hexdigest() and
                    [(t["branch"], t["commit"]) for t in previous["trees"]] ==
                    [(b, remote_refs["refs/heads/"+b]) for b in branches]):
                return dict(previous, label=label, fetchedAt=fetched)
            # Fetch into an isolated repository so no user refs, index or FETCH_HEAD are modified.
            repo = Path(tmp)
            git(repo, "init", "--bare", "--quiet")
            git(repo, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--depth=1", "--",
                source, *["refs/heads/"+b+":refs/heads/"+b for b in branches])
        elif work and ("refs/heads/"+work).encode() not in git(
                repo, "for-each-ref", "--format=%(refname)", "refs/heads/"+work).splitlines():
            branches.remove(work)
        trees = []
        for branch in branches:
            commit = git(repo, "rev-parse", "--verify", "refs/heads/"+branch+"^{commit}").decode().strip()
            trees.append(dict(branch=branch, commit=commit, files=chapters(repo, commit, roots, kinds)))
    return dict(project=project, label=label, repository=hashlib.sha256(source.encode()).hexdigest(),
                roots=roots, trees=trees, fetchedAt=fetched)


def write_export(directory, result, manuals=False):
    path = directory/(result["project"]+(".runbooks.json" if manuals else ".json"))
    temp = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf8", dir=directory, delete=False) as output:
            temp = Path(output.name)
            json.dump(result, output, ensure_ascii=False, separators=(",", ":"))
        temp.chmod(0o644)
        temp.replace(path)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def publish(config, directory, previous=None):
    project = str(UUID(config["project"]))
    if config.get("mode", "documents") not in ("documents", "runbooks"):
        raise ValueError("mode は documents または runbooks です。")
    manuals = config.get("mode") == "runbooks"
    try:
        result = snapshot(config, previous)
    except Exception:
        # Never leave a previous success looking fresh after a failed fetch.
        write_export(directory, dict(project=project, failed=True), manuals)
        raise
    write_export(directory, result, manuals)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--interval", type=int, default=0, help="poll every 30–600 seconds (default: once)")
    args = parser.parse_args()
    if args.interval and not 30 <= args.interval <= 600:
        parser.error("interval must be 30–600")
    args.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    previous = None
    while True:
        try:
            config = json.loads(args.config.read_text(encoding="utf-8-sig"))
            previous = publish(config, args.directory, previous)
            print("取得済み", *(t["commit"] for t in previous["trees"]), flush=True)
        except Exception as exc:
            print(str(exc) if type(exc) is ValueError else "取得に失敗しました。設定と保存先を確認してください。",
                  file=sys.stderr)
            if not args.interval:
                return 1
        if not args.interval:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
