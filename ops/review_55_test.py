"""Recheck the evidence behind one debugger decision without a VM, raw logs or a debugger."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import review_50_test as aws


RECEIPT = "883eddbddd77a62214b4ba59e4e7e14575289a1dfb5e8aa8980b60c39e69ac08"
DECISION = "88a634c2f4feb8a9a6743369ef8ba3a74b7299a8b1b9ac3db30912a75a996299"


def require(ok):
    if not ok:
        raise ValueError("Invalid debugger decision evidence for #55")


def validate(data, source):
    aws.fields(data, "schema issue manualTrials automatedTrials rehearsals", ("captures", "observations"))
    require(data["schema"] == 1 and data["issue"] == 55)
    rows = data["captures"]
    require(type(rows) is list and len(rows) == 2)
    for row, issue, frames in zip(rows, (50, 54), (0, 8)):
        aws.fields(row, "issue frames videoFrames processExit taskExit restored", ("stepsMs",))
        require(row["issue"] == issue and row["frames"] == 4 and row["videoFrames"] == frames)
        require(row["processExit"] == row["taskExit"] == 0 and row["restored"] == 1)
        aws.sequence(row["stepsMs"], 5, 60000)
    require(all(rows[0][k] == source["save"][k] for k in ("stepsMs", "frames", "taskExit", "processExit", "restored")))
    counts = data["observations"]
    aws.fields(counts, "observedRuns unclassifiedRuns hostOrGuestFailures interrupted distinctAssessedCauses "
                       "determined needFurtherObservation conflictingCauses incompleteCauses")
    require(counts["observedRuns"] == len(rows))
    require(counts["determined"] == counts["distinctAssessedCauses"] == 1)
    require(not any(counts[k] for k in ("unclassifiedRuns", "conflictingCauses", "incompleteCauses",
                                         "needFurtherObservation")))
    require(counts["hostOrGuestFailures"] == source["failures"] and counts["interrupted"] == source["drills"])
    require(data["manualTrials"] == 2 and data["rehearsals"] == source["rehearsals"] + 1)
    require(data["automatedTrials"] == data["rehearsals"] + len(rows) + source["failures"] + source["drills"])


def read_receipt(root):
    path = root / "docs/review-55-receipt.json"
    require(path.is_file() and path.absolute() == path.resolve() and path.stat().st_size <= 4096)
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == RECEIPT)
    data = json.loads(raw)
    source = aws.read_receipt(root)
    validate(data, source)
    return data, source


def reject_changes(data, source):
    changes = [
        (("captures", 1, "issue"), 50), (("captures", 1, "videoFrames"), 0),
        (("captures", 0, "stepsMs", 2), data["captures"][0]["stepsMs"][2] + 1),
        (("captures", 1, "stepsMs", 3), 0), (("captures", 1, "taskExit"), False),
        (("observations", "determined"), 2), (("observations", "needFurtherObservation"), 1),
        (("observations", "conflictingCauses"), 1), (("observations", "incompleteCauses"), 1),
        (("observations", "unclassifiedRuns"), 1), (("observations", "interrupted"), 0),
        (("manualTrials",), 0), (("productRate",), 0), (("causeName",), "private"),
    ]
    for path, value in changes:
        copy = deepcopy(data)
        row = copy
        for key in path[:-1]:
            row = row[key]
        row[path[-1]] = value
        try:
            validate(copy, source)
        except ValueError:
            continue
        raise ValueError("Invalid decision evidence was accepted")
    return len(changes)


def review():
    root = Path(__file__).resolve().parents[1]
    data, source = read_receipt(root)
    # Only the decision and its limits are evidence. Later unrelated trials can change the rest of the page.
    doc = (root / "docs/design/aws-poc.md").read_text("utf8")
    section = doc.split('<a id="debugger-evidence"></a>')[1].split('<a id="aws-movie-results"></a>')[0].strip()
    require(hashlib.sha256(section.encode()).hexdigest() == DECISION)
    rejected = reject_changes(data, source)
    counts = data["observations"]
    a, b = data["captures"]
    print(f'PASS #55 check1: #50と#54の合成WPFで各4枚・時刻5点を照合。空タイトルの保存操作から想定例外まで'
          f'各{a["stepsMs"][2]}→{a["stepsMs"][3]}msと{b["stepsMs"][2]}→{b["stepsMs"][3]}ms。録画版は8フレーム。')
    print(f'PASS #55 check2: SaveDraftの同じ保存例外を対話デバッガなしで特定。観測{counts["observedRuns"]}回を'
          f'{counts["determined"]}原因に集約。値・順序の不足、未分類、記録不足、矛盾は各0。修正版は対照。')
    print(f'PASS #55 check3: 自動{data["automatedTrials"]}回のうち予行{data["rehearsals"]}回・起動実行失敗'
          f'{counts["hostOrGuestFailures"]}回・意図的中断{counts["interrupted"]}回を除外。別の初期試行'
          f'{data["manualTrials"]}回も診断材料が不足。')
    print(f'PASS #55 check4: 固定済みの匿名集計と#50の照合結果を突合。別課題、時刻改変、録画欠落、原因の重複・'
          f'矛盾、未知の項目など{rejected}通りの不正な記録を拒否。')
    print('PASS #55 check5: 判断記録を照合。実製品の必要率は未判定で導入見送り。別事例の値や順序が追加記録でも'
          '不足した場合のみ再検討。別途許可した隔離環境で対象・参照範囲・停止時間・権限と記録方法を定める。')


if __name__ == "__main__":
    review()
