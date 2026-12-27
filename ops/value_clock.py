"""Record real operator time, keeping the solution and the other arm out of the prompt."""
import argparse
import csv
import json
import time
from pathlib import Path

from value_time import DOCS, evaluate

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
        if command not in ("p","y","n","i"):
            continue
        elapsed += now() - start
        if command != "p":
            break
        ask("休止中　Enterで再開 ")
        start = now()
    evidence = ""
    while command=="y" and not evidence:
        evidence = ask("証跡の参照先（秘密値や個人名は除く）> ").strip()
    return dict(status={"y":"reproduced","n":"notReproduced","i":"inconclusive"}[command],
                active_seconds=f"{elapsed:.3f}",evidence=evidence)


def session(folder, operator):
    manifest = [json.loads(x) for x in (DOCS/"acceptance-value.jsonl").read_text(encoding="utf8").splitlines()]
    with (DOCS/"acceptance-time.csv").open(encoding="utf-8-sig",newline="") as f:
        rows = list(csv.DictReader(f))
    cases = [r["case"] for r in manifest]
    if cases!=list(REPORTS) or len(rows)!=2*len(cases):
        raise ValueError("Unexpected case list")
    for index, item in enumerate(manifest):
        pair = rows[2*index:2*index+2]
        if {r["arm"] for r in pair}!={"usual","demiglace"} or any(
                r["case"]!=item["case"] or r["status"]!="pending" for r in pair):
            raise ValueError("Invalid template")
        for who, row in zip("AB", pair):
            path = folder/f"{who}-{index+1:02}.json"
            expected = dict(case=item["case"],arm=row["arm"],version=item["versions"][0],operator=who)
            if path.exists():
                if operator=="score":
                    data = json.loads(path.read_text(encoding="utf8"))
                    if any(data[k]!=v for k,v in expected.items()):
                        raise ValueError(path)
                    for k in ("status","active_seconds","evidence"):
                        row[k] = data[k]
            elif operator==who:
                print(f"{index+1}/{len(cases)}　{row['arm']}")
                result = measure(f"{item['repo']} {expected['version']}\n{REPORTS[item['case']]}")
                folder.mkdir(parents=True,exist_ok=True)
                with path.open("x",encoding="utf8") as f:
                    json.dump(dict(expected,**result),f,ensure_ascii=False)
                print("記録済み",path)
                return 0
    if operator!="score":
        print("担当分は記録済み")
        return 0
    result = evaluate(rows,cases)
    return 2 if result is None else 0 if result else 1


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operator",choices=["A","B","score"])
    parser.add_argument("--folder",type=Path,default=DOCS.parent/"artifacts/value-time")
    args = parser.parse_args()
    raise SystemExit(session(args.folder,args.operator))
