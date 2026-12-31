"""Record real operator time, keeping the solution and the other arm out of the prompt."""
import argparse
import json
import os
import stat
import tempfile
import time
from decimal import DecimalException
from pathlib import Path

from value_time import (
    ARMS, DOCS, RESULT_FIELDS, InputError, evaluate, load_csv, load_manifest,
    score_exit_code, unique_object, validate_result,
)

REPORTS = {
    "save": "2文書を編集してタブを切り替え、保存した文書と未保存表示を確認する。",
    "scroll": "起動時にウィンドウが出ない。例外と発生箇所を特定する。",
    "rate": "プロセス音声の速度がおかしい。44.1 kHzの入力条件で形式を確認する。",
    "output": "デバイス入力とプロセス入力をスピーカーにつないでも音が出ない。開始時の挙動を確認する。",
    "theme": "暗いテーマで入出力ノードのファイル名が読みにくい。テーマ変更時の表示を比較する。",
    "tools": "AIへの接続操作の送信が拒否される。送信直前の定義と呼び戻しを確認する。",
    "LongFunctionDispatchTableTests": "同じ登録処理を繰り返すメソッドの長さに関する警告を調べる。",
    "DataClassDetectorExemptionTests": "転送用の型に対するデータクラス警告を調べる。",
    "GlobalDataDetectorEnumTests": "C++/CLIの列挙型にグローバルデータの警告が出る。",
    "LongFunctionDetectorHresultChainTests": "HRESULTの確認を繰り返す処理で長大関数の警告が出る。",
    "DuplicatedCodeDetectorCppOverloadTests": "C++の同名オーバーロードに重複コードの警告が出る。",
    "LongParameterListDetectorExemptionTests": "外部関数の宣言に対する引数過多の警告を調べる。",
    "LargeClassDetectorExemptionTests": "インターフェイスに対する巨大クラスの警告を調べる。",
}


def measure(report, ask=input, now=time.monotonic):
    ask("Enterで報告を開き計測開始 ")
    start = now()
    print(report)
    elapsed = 0
    while True:
        command = ask("p 休止 / y 証拠取得 / n 未再現 / i 判定不能 > ").strip().lower()
        if command not in ("p", "y", "n", "i"):
            continue
        elapsed += now() - start
        if command != "p":
            break
        ask("休止中　Enterで再開 ")
        start = now()
    evidence = ""
    while command == "y" and not evidence:
        evidence = ask("証跡の参照先（秘密値や個人名は除く）> ").strip()
    return dict(status={"y": "reproduced", "n": "notReproduced", "i": "inconclusive"}[command],
                active_seconds=f"{elapsed:.3f}", evidence=evidence)


def load_assignments(docs):
    manifest = load_manifest(docs)
    rows = load_csv(docs / "acceptance-time.csv")
    cases = [r["case"] for r in manifest]
    if cases != list(REPORTS) or len(rows) != 2 * len(cases):
        raise InputError("事例一覧と計測票が一致しません")
    assignments = []
    for index, item in enumerate(manifest):
        pair = rows[2 * index:2 * index + 2]
        expected_order = ARMS if index % 2 == 0 else ARMS[::-1]
        if tuple(row["arm"] for row in pair) != expected_order or any(
                row["case"] != item["case"] or row["status"] != "pending"
                or row["active_seconds"] or row["evidence"] for row in pair):
            raise InputError(f"計測票の{index + 1}組目の割り当てが不正です")
        for who, row in zip("AB", pair):
            filename = f"{who}-{index + 1:02}.json"
            expected = dict(case=item["case"], arm=row["arm"], version=item["versions"][0], operator=who)
            assignments.append((filename, expected, item["repo"], row))
    return assignments, cases


def read_record(path, expected):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    try:
        if not stat.S_ISREG(mode):
            raise InputError("通常のファイルが必要です")
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        if not isinstance(data, dict) or data.keys() != (expected.keys() | set(RESULT_FIELDS)):
            raise InputError("記録項目が一致しません")
        if any(data[field] != value for field, value in expected.items()):
            raise InputError("担当・事例・方式・対象版が割り当てと一致しません")
        elapsed = data["active_seconds"]
        if data["status"] == "pending" or not isinstance(elapsed, str) or not elapsed.strip():
            raise InputError("完了済みの計測記録が必要です")
        validate_result(data)
        return {field: data[field] for field in RESULT_FIELDS}
    except InputError as error:
        raise InputError(f"{path.name}: {error}") from None
    except (ValueError, OSError, RecursionError):
        raise InputError(f"{path.name}: JSONの記録を読み込めません") from None


def write_record(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    file = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp",
            delete=False)
    temporary = Path(file.name)
    try:
        with file:
            json.dump(data, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        # POSIX の rename は既存の宛先を上書きする。
        if os.name == "nt":
            os.rename(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def session(folder, operator, docs=DOCS):
    try:
        assignments, cases = load_assignments(docs)
        if operator == "score":
            expected_names = {filename for filename, _, _, _ in assignments}
            if any(path.name not in expected_names for path in folder.glob("*")
                   if path.suffix.lower() == ".json"):
                raise InputError("集計フォルダーに割り当て外のJSONがあります")
            for filename, expected, _, row in assignments:
                data = read_record(folder / filename, expected)
                if data is not None:
                    row.update(data)
            return score_exit_code(evaluate([row for _, _, _, row in assignments], cases))

        missing = []
        for filename, expected, repo, _ in assignments:
            if expected["operator"] == operator and read_record(folder / filename, expected) is None:
                missing.append((filename, expected, repo))
        if not missing:
            print("担当分は記録済み")
            return 0
        filename, expected, repo = missing[0]
        print(f"{int(filename[2:4])}/{len(cases)}　{expected['arm']}")
        result = measure(f"{repo} {expected['version']}\n{REPORTS[expected['case']]}")
        validate_result(result)
        write_record(folder / filename, dict(expected, **result))
        print("記録済み", filename)
        return 0
    except (EOFError, KeyboardInterrupt):
        print("計測を中断しました。担当のコマンドで再開できます")
    except FileExistsError:
        print("保存先は記録済みです。担当のコマンドで状態を再確認してください")
    except InputError as error:
        print(f"未判定　{error}")
    except (OSError, DecimalException):
        print("未判定　記録の読み書きまたは集計に失敗しました")
    return 2


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operator", choices=["A", "B", "score"])
    parser.add_argument("--folder", type=Path, default=DOCS.parent / "artifacts/value-time")
    args = parser.parse_args()
    raise SystemExit(session(args.folder, args.operator))
