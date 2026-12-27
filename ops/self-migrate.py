"""Frozen one-time import plan. The running backlog does not read this file."""
import hashlib
import json
from pathlib import Path
import yaml

source = (Path(__file__).resolve().parents[1]/"docs/tasks.wbs.yaml").read_bytes()
digest = hashlib.sha256(source).hexdigest()
if digest != "9319c4cfcc96cb73cf3c7f6289914ef9f0159e9789aab4b7f1ec9dc66b243027":
    raise ValueError("unreviewed source")
groups = yaml.safe_load(source)["tasks"]
existing = {"gov-boot":1, "gov-cycle":1, "gov-gate":2, "gov-challenge":3, "gov-ops":4,
            "gov-identity":5, "gov-vote":6, "trace":6, "multi":6, "gov-do":7, "gov-check":8,
            "gov-loop":9, "gov-view":10, "gov-acceptance":11}
tasks = {}
for group in groups:
    for index, t in enumerate(group["children"]):
        key = t["id"]
        if key in tasks:
            raise ValueError("duplicate id")
        left = t["remainingHours"]
        deps = t.get("predecessorIds", [])
        body = [f"見積 {t['estimateHours']}h ／ 残り {left}h", f"旧ID {key} ／ {group['title']}"]
        if deps:
            body.append("移行時の先行作業　" + "、".join(deps))
        if key in ("value", "local-release"):
            body.append("保留中　人手調査の再開判断を待つ。")
        if not left:
            body.append("旧計画で完了。移行時の状態変更は新たな審査・承認を意味しない。")
        body.extend(["", t["notes"].strip()])
        if index == 0:
            body.extend(["", "移行時の工程メモ", group["notes"].strip()])
        body.append(f"\n移行元　Kudaki {digest[:12]} ／ {group['id']}/{key}")
        tasks[key] = dict(key=key, existing=existing.get(key), title=t["title"],
                          milestone=f"{group['title']} ｜ {key}", body="\n".join(body),
                          left=left, deps=deps)
ordered = []
while tasks:
    available = [t for t in tasks.values() if not set(t["deps"]).intersection(tasks)]
    if not available:
        raise ValueError("cycle")
    for t in available:
        if set(t["deps"]).difference(i["key"] for i in ordered):
            raise ValueError("unknown dependency")
        ordered.append(tasks.pop(t["key"]))
print(json.dumps(ordered))
