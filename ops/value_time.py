"""Score paired active time only after every case has valid evidence in both arms."""
import csv
import json
import sys
from decimal import Decimal
from pathlib import Path
from statistics import median

DOCS = Path(__file__).resolve().parents[1] / "docs"


def evaluate(rows, cases):
    expected = {(case, arm) for case in cases for arm in ("usual", "demiglace")}
    times = {"usual": [], "demiglace": []}
    counts = {arm: dict(pending=0, notReproduced=0, inconclusive=0, reproduced=0) for arm in times}
    for row in rows:
        key = row["case"], row["arm"]
        if key not in expected:
            raise ValueError(key)
        expected.remove(key)
        arm = row["arm"]
        status = row["status"]
        counts[arm][status] += 1
        if status == "reproduced":
            seconds = Decimal(row["active_seconds"])
            if not seconds.is_finite() or seconds <= 0 or not row["evidence"].strip():
                raise ValueError(key)
            times[arm].append(seconds)
    if expected:
        raise ValueError(expected)
    print(counts)
    if not cases or any(len(t)!=len(cases) for t in times.values()):
        print("未判定　全件で両方式の有効な証拠と実測時間が必要")
        return None
    usual, current = median(times["usual"]), median(times["demiglace"])
    met = current <= usual * Decimal("0.70")
    print(f"従来 {usual}秒 / Demiglace {current}秒 / 短縮率 {(1-current/usual):.2%} / 30%目標 {met}")
    return met


if __name__ == "__main__":
    report = (DOCS/"acceptance-value.jsonl").read_text(encoding="utf-8-sig")
    cases = [json.loads(line)["case"] for line in report.splitlines()]
    if len(set(cases))!=len(cases) or not 10<=len(cases)<=20:
        raise ValueError("Invalid case manifest")
    path = Path(sys.argv[1]) if len(sys.argv)>1 else DOCS/"acceptance-time.csv"
    with path.open(encoding="utf-8-sig",newline="") as file:
        result = evaluate(csv.DictReader(file),cases)
    sys.exit(2 if result is None else 0 if result else 1)
