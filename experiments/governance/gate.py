"""DG-001. Offline policy only. Identities and bindings must come from trusted records."""
from dataclasses import dataclass, asdict
from hashlib import sha256
from typing import Literal
import re
import json


@dataclass(frozen=True)
class Scope:
    project: str
    requirement: str
    revision: str
    artifact: str


@dataclass(frozen=True)
class Mandate:
    scope: Scope
    humans: frozenset[str]
    quorum: int
    approvals: frozenset[str]
    approved_revision: str
    builders: frozenset[str]
    supervisors: frozenset[str]
    judges: frozenset[str]
    required: tuple[str, ...]


@dataclass(frozen=True)
class Evidence:
    scope: Scope
    check: str
    judge: str
    outcome: str
    digest: str


@dataclass(frozen=True)
class Decision:
    status: Literal["合格", "不合格", "判定不能", "再審議"]
    reason: str


def evidence_digest(scope: Scope, check: str, judge: str, outcome: str, content: bytes) -> str:
    header = json.dumps([asdict(scope),check,judge,outcome],sort_keys=True,separators=(",",":"))
    return sha256(header.encode()+b"\0"+content).hexdigest()


def identifier(value: object) -> bool:
    return type(value) is str and bool(value) and value == value.strip()


def principal_set(group: object) -> bool:
    return type(group) is frozenset and all(type(person) is str for person in group)


def decide(m: Mandate, rows: list[Evidence], blobs: dict[str, bytes]) -> Decision:
    if type(m) is not Mandate or type(m.scope) is not Scope:
        return Decision("判定不能", "検証範囲の形式が不正")
    scope = m.scope
    # A sequence would use ordering for <= and could count one voter twice.
    if not principal_set(m.humans) or not principal_set(m.approvals):
        return Decision("再審議", "有権者または承認票の形式が不正")
    if (not identifier(scope.revision) or not identifier(m.approved_revision) or
            m.approved_revision != scope.revision or
            type(m.quorum) is not int or m.quorum < 1 or
            not m.approvals <= m.humans or len(m.approvals) < m.quorum):
        return Decision("再審議", "現在の要件版の人間承認が不足")
    groups = [m.humans, m.builders, m.supervisors, m.judges]
    # A bare string iterates as characters but accepts substrings in membership checks.
    if not all(principal_set(group) for group in groups[1:]):
        return Decision("判定不能", "担当者一覧の形式が不正")
    principals = [name for group in groups for name in group]
    if (not all(groups) or not all(map(identifier, principals))
            or len(principals) != len(set(principals))):
        return Decision("判定不能", "担当未設定または兼任")
    if (not identifier(scope.project) or not identifier(scope.requirement) or
            type(scope.artifact) is not str or not re.fullmatch("[0-9a-f]{64}",scope.artifact) or
            type(m.required) is not tuple or not m.required or not all(map(identifier, m.required)) or
            len(set(m.required)) != len(m.required)):
        return Decision("判定不能", "検証範囲が不完全")
    if type(rows) is not list or type(blobs) is not dict:
        return Decision("判定不能", "証拠一覧の形式が不正")
    results = {}
    for row in rows:
        if (type(row) is not Evidence or type(row.scope) is not Scope or
                not all(map(identifier, (row.judge, row.check, row.outcome, row.digest)))):
            return Decision("判定不能", "証拠の形式が不正")
        if row.scope != scope or row.judge not in m.judges:
            return Decision("判定不能", "対象または検証者の不一致")
        if row.check not in m.required or row.check in results:
            return Decision("判定不能", "検証項目の不一致または重複")
        content = blobs.get(row.digest)
        if (type(content) is not bytes or not content or row.outcome not in ("pass","fail") or
                evidence_digest(scope,row.check,row.judge,row.outcome,content) != row.digest):
            return Decision("判定不能", "証拠欠落・破損または結果未確定")
        results[row.check] = row.outcome
    if set(results) != set(m.required):
        return Decision("判定不能", "必須検証が不足")
    if "fail" in results.values():
        return Decision("不合格", "受入条件に未達")
    return Decision("合格", "独立検証の必須項目を充足")

