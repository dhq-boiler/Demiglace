"""Score paired active time only after every case has valid evidence in both arms."""
import argparse
import csv
import json
import re
from decimal import Decimal, DecimalException, localcontext
from pathlib import Path
from statistics import median

DOCS = Path(__file__).resolve().parents[1] / "docs"
CASE_COUNT = 13
ARMS = ("usual", "demiglace")
STATUSES = ("pending", "notReproduced", "inconclusive", "reproduced")
RESULT_FIELDS = ("status", "active_seconds", "evidence")
CSV_FIELDS = ("case", "arm", *RESULT_FIELDS)


class InputError(ValueError):
    pass


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError("JSONの項目が重複しています")
        result[key] = value
    return result


def load_manifest(docs):
    try:
        lines = (docs / "acceptance-value.jsonl").read_text(encoding="utf-8-sig").splitlines()
        manifest = [json.loads(line, object_pairs_hook=unique_object) for line in lines]
    except (ValueError, OSError, RecursionError):
        raise InputError("事例一覧を読み込めません") from None
    cases = set()
    for item in manifest:
        if not isinstance(item, dict):
            raise InputError("事例一覧の形式が不正です")
        case, repo, versions = (item.get(key) for key in ("case", "repo", "versions"))
        if (not isinstance(case, str) or not case.strip() or case in cases
                or not isinstance(repo, str) or not repo.strip()
                or not isinstance(versions, list) or len(versions) != 2
                or any(not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{40}", v) for v in versions)
                or versions[0] == versions[1]):
            raise InputError("事例一覧に重複または不正な事例・版があります")
        cases.add(case)
    if len(cases) != CASE_COUNT:
        raise InputError(f"事例一覧には{CASE_COUNT}件が必要です")
    return manifest


def load_csv(path):
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file, strict=True)
            if sorted(reader.fieldnames or ()) != sorted(CSV_FIELDS):
                raise InputError("CSVの列名に重複または不足があります")
            rows = list(reader)
            if any(None in row or None in row.values() for row in rows):
                raise InputError("CSVのデータ列数が不正です")
            return rows
    except (csv.Error, UnicodeError, OSError):
        raise InputError("CSVを読み込めません") from None


def validate_result(row):
    status, elapsed, evidence = (row[field] for field in RESULT_FIELDS)
    if status not in STATUSES or not isinstance(elapsed, str) or not isinstance(evidence, str):
        raise InputError("状態・実働秒・証跡の形式が不正です")
    if status == "pending":
        if elapsed.strip() or evidence.strip():
            raise InputError("未実施の行に計測値があります")
        return None
    if not elapsed.strip() and status != "reproduced":
        return None
    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", elapsed.strip()):
        raise InputError("実働秒が不正です")
    try:
        seconds = Decimal(elapsed)
    except DecimalException:
        raise InputError("実働秒が不正です") from None
    if not seconds.is_finite() or seconds < 0:
        raise InputError("実働秒が不正です")
    if status == "reproduced":
        if not seconds or not evidence.strip():
            raise InputError("再現の記録に正の実働秒と証跡の参照先が必要です")
        return seconds
    return None


def evaluate(rows, cases):
    if len(cases) != CASE_COUNT or len(set(cases)) != CASE_COUNT:
        raise InputError(f"集計には異なる{CASE_COUNT}事例が必要です")
    expected = {(case, arm) for case in cases for arm in ARMS}
    times = {arm: {} for arm in ARMS}
    counts = {arm: dict.fromkeys(STATUSES, 0) for arm in ARMS}
    for index, row in enumerate(rows, 1):
        key = row["case"], row["arm"]
        if key not in expected:
            raise InputError(f"CSV・集計データの{index}件目に重複または対象外の組があります")
        expected.remove(key)
        try:
            seconds = validate_result(row)
        except InputError as error:
            raise InputError(f"集計データの{index}件目: {error}") from None
        arm = row["arm"]
        counts[arm][row["status"]] += 1
        if seconds is not None:
            times[arm][row["case"]] = seconds
    if expected:
        raise InputError("集計データに不足している組があります")
    paired = len(times["usual"].keys() & times["demiglace"].keys())
    print(f"比較可能な事例 {paired}/{CASE_COUNT}組")
    for arm, label in zip(ARMS, ("従来", "Demiglace")):
        record = counts[arm]
        print(f'{label}　再現 {record["reproduced"]}　未再現 {record["notReproduced"]}　'
              f'判定不能 {record["inconclusive"]}　未実施 {record["pending"]}')
    if paired != CASE_COUNT:
        print("未判定　全件で両方式の有効な証拠と実測時間が必要")
        return None
    usual, current = (median(times[arm].values()) for arm in ARMS)
    with localcontext() as context:
        context.prec = max(context.prec, len(usual.as_tuple().digits) + 2)
        threshold = usual * Decimal("0.70")
    met = current <= threshold
    reduction = (1 - current / usual) * 100
    rounded = f"{reduction:.4g}"
    label = f"{rounded}%"
    if Decimal(rounded) == 30:
        label = "30%未満" if current > threshold else "30%超" if current < threshold else "30%"
    print(f"従来 {usual}秒 / Demiglace {current}秒 / 短縮率（概算）{label} / 30%目標 {'達成' if met else '未達'}")
    return met


def score_exit_code(result):
    return 2 if result is None else 0 if result else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("path", nargs="?", type=Path, default=DOCS / "acceptance-time.csv")
    args = parser.parse_args()
    try:
        cases = [item["case"] for item in load_manifest(DOCS)]
        return score_exit_code(evaluate(load_csv(args.path), cases))
    except InputError as error:
        print(f"未判定　{error}")
    except DecimalException:
        print("未判定　実働秒を集計できません")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
