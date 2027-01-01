"""Review the fixed, numeric #50 receipt without bringing the cloud kit or the original evidence into the worker."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path


RECEIPT = "ed51e3823b5e5d125d7ac4781216fbf0226361435fa43fecedaec94f9456b1c3"


def require(value):
    if not value:
        raise ValueError("Invalid technical evidence for #50")


def read_receipt(root):
    path = root / "docs/review-50-receipt.json"
    require(path.is_file() and path.absolute() == path.resolve() and path.stat().st_size <= 4096)
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == RECEIPT)
    result = json.loads(raw)
    validate(result)
    return result


def sequence(values, size, maximum):
    require(type(values) is list and len(values) == size)
    require(all(type(t) is int and 0 <= t <= maximum for t in values))
    require(all(a < b for a, b in zip(values, values[1:])))
    return values


def fields(row, names, vectors=()):
    require(type(row) is dict and row.keys() == set(names.split()) | set(vectors))
    require(all(type(row[k]) is int and 0 <= row[k] <= 10000 for k in names.split()))


def validate(receipt):
    fields(receipt, "schema issue reports rehearsals failures saves drills", ("save", "recovery"))
    require(receipt["schema"] == 1 and receipt["issue"] == 50)
    require(receipt["saves"] == receipt["drills"] == 1 and receipt["rehearsals"] >= 2)
    require(receipt["reports"] == receipt["rehearsals"] + receipt["failures"] + 2)
    save, drill = receipt["save"], receipt["recovery"]
    fields(save, "sent deleted closed frames taskExit processExit restored", ("empty", "stepsMs"))
    fields(drill, "sent deleted closed discarded bound verified stopped cleanupIntent observedSaves",
           ("empty", "restart"))
    require(save["frames"] == 4 and save["restored"] == 1 and save["taskExit"] == save["processExit"] == 0)
    sequence(save["stepsMs"], 5, 60000)
    for row in (save, drill):
        first, last = sequence(row["empty"], 2, 1799)
        require(row["sent"] < 600 and row["sent"] <= first <= last - 30)
        require(last <= row["deleted"] <= row["closed"] < 1800)
    before, after = sequence(drill["restart"], 2, 1799)
    require(drill["sent"] <= drill["discarded"] <= before)
    require(drill["sent"] <= drill["bound"] <= drill["verified"] <= before)
    require(after <= drill["stopped"] <= drill["cleanupIntent"] <= drill["empty"][0])
    require(drill["observedSaves"] == 0)


def reject_changes(receipt):
    changes = (
        ("save", "stepsMs", [1, 2, 4, 3, 5]), ("save", "frames", 3), ("save", "taskExit", 1),
        ("save", "processExit", False), ("save", "restored", 0), ("save", "empty", [456]),
        ("save", "empty", [456, 485]), ("save", "closed", 1800), ("save", "deleted", 493),
        ("recovery", "discarded", 83), ("recovery", "restart", [77, 84]),
        ("recovery", "restart", [82, 82]), ("recovery", "stopped", 83),
        ("recovery", "observedSaves", 1), ("recovery", "binding", "unredacted"),
        (None, "issue", 54), (None, "saves", 2), (None, "reports", 15),
        (None, "billed", 0), (None, "accepted", 1),
    )
    for section, key, value in changes:
        copy = deepcopy(receipt)
        (copy[section] if section else copy)[key] = value
        try:
            validate(copy)
        except ValueError:
            continue
        raise ValueError("Invalid evidence was accepted")
    boundary = deepcopy(receipt)
    boundary["save"].update(empty=[456, 486], closed=1799)
    validate(boundary)
    return len(changes)


def review():
    result = read_receipt(Path(__file__).resolve().parents[1])
    count = reject_changes(result)
    save, drill = result["save"], result["recovery"]
    first, second = save["empty"], drill["empty"]
    start, end = drill["restart"]
    _, _, invoked, observed, _ = save["stepsMs"]
    print(f'PASS #50 check1: 東京の合成WPFの照合済み結果票。保存ボタンの特定から空タイトルでの実行{invoked}ms、'
          f'SaveDraftの想定例外1回の検出{observed}msまでの順序、画面{save["frames"]}枚、タスク・プロセス終了値0と履歴復元を確認。')
    print(f'PASS #50 check2: 起動成功応答を{drill["discarded"]}秒で破棄。独立監視による資源照合{drill["verified"]}秒、'
          f'端末制御の再起動前後{start}・{end}秒で試行・許可枠・VM・ディスク・通信インターフェースが一致。起動再送なし、中断1回。')
    print(f'PASS #50 check3: 通常操作と中断で残存ゼロを各2回、間隔は{first[1]-first[0]}秒と{second[1]-second[0]}秒。'
          f'受付から一時環境の削除確認まで{save["deleted"]}秒と{drill["deleted"]}秒、どちらも30分未満。中断時の保存成否は未確認。')
    print(f'PASS #50 check4: 匿名集計の固定ハッシュを照合。欠落・順序逆転・別課題・二重計上・異常終了・29秒間隔・1800秒経過など'
          f'{count}件の不正な合成記録を拒否。30秒間隔・1799秒の境界を確認。')
    print(f'PASS #50 check5: #50の{result["reports"]}報を予行{result["rehearsals"]}・実行失敗{result["failures"]}・'
          '操作確認1・中断回収1に分離。#54の録画を含めず、実請求は#51、Spot中断・容量不足・実通知等の受入れは#62に留保。')


if __name__ == "__main__":
    review()
