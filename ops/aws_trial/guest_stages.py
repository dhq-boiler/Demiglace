"""Failure codes shared by the result validator and the offline issue reporter."""

import re

# Previously delivered notes are identified by the hash of the entire text.
LEGACY = frozenset(
    {
        "identity",
        "download",
        "digest",
        "expand",
        "account",
        "reboot",
        "desktop",
        "exercise",
        "result",
        "cleanup",
        "task-setup",
        "task-register",
        "task-check",
        "task-start",
        "task-observe",
        "task-timeout",
        "task-exit",
        "task-receipt",
    }
)
DIAGNOSTICS = {
    "task-not-run": "待機期限までタスクは未実行。",
    "task-path": "Windows がファイルまたはパスの不在を報告。",
    "task-access": "Windows がアクセス拒否を報告。",
    "app-start": "合成アプリで WPF の初期化中に停止。",
    "app-target": "対象ウィンドウまたは保存ボタンを確認できず。",
    "app-render": "対象の描画または PNG への変換中に停止。",
    "app-overlay": "同名ウィンドウの重なりの検査中に停止。",
    "app-isolation": "別のウィンドウを重ねる前後で対象の描画が不一致。",
    "app-save": "保存操作の呼び出し中に停止。",
    "app-exception": "保存操作で想定した例外を 1 回だけ検出する条件を満たさず。",
    "app-guard": "対象の変更を検出して収録を止める検査に失敗。",
    "app-frame-write": "画像の書き込み中に停止。",
    "app-receipt-write": "結果票の書き込み中に停止。",
    "app-output-exists": "出力先に同名ファイルがあり、上書きせず停止。",
    "app-output-denied": "出力ファイルの作成を拒否されたため停止。",
    "app-shutdown": "合成アプリの終了処理中に停止。",
    "app-progress-write": "合成アプリの到達点を書き込めず停止。",
    "task-progress": "結果票の完成までの到達記録を確認できず。",
    "result-steps": "結果票の読み取りまたは時刻の検査に失敗。",
    "result-frames": "合成画像の読み取りまたは形式の検査に失敗。",
}
STAGES = LEGACY.union(DIAGNOSTICS)
BEFORE_DISPATCH = frozenset({
    "identity", "download", "digest", "expand", "account", "reboot", "desktop",
    "task-setup", "task-register", "task-check", "task-start",
})

CHECKPOINTS = {
    "unknown": "記録なし（起動の有無は不明）",
    "invalid": "記録を検証できず",
    "entry": "合成アプリ起動",
    "rendered": "対象の初回描画完了",
    "save-requested": "保存ボタンの呼び出し完了",
    "exception": "保存時に想定した例外を1回検出",
    "receipt": "結果票の作成完了",
}

EXIT_PHASES = {
    "00041303": "task-not-run",
    "00041301": "task-timeout",
    "80070002": "task-path",
    "80070003": "task-path",
    "80070005": "task-access",
    "00445001": "app-start",
    "00445002": "app-target",
    "00445003": "app-render",
    "00445004": "app-overlay",
    "00445005": "app-isolation",
    "00445006": "app-save",
    "00445007": "app-exception",
    "00445008": "app-guard",
    "00445009": "app-frame-write",
    "0044500A": "app-receipt-write",
    "0044500B": "app-output-exists",
    "0044500C": "app-output-denied",
    "0044500D": "app-shutdown",
    "0044500E": "app-progress-write",
}

# LastTaskResult can be a scheduler status or the process's own return value.
EXIT_HINTS = {
    "00000000": "正常終了の値",
    "00041301": "タスク実行中",
    "00041303": "タスク未実行",
    "00041306": "タスクの強制終了",
    "80070002": "ファイルが見つからない",
    "80070003": "パスが見つからない",
    "80070005": "アクセス拒否",
    "8007010B": "ディレクトリ名が無効",
    "C0000005": "メモリアクセス違反",
    "C000007B": "実行イメージの形式が無効",
    "C0000135": "必要な DLL が見つからない",
    "E0434352": ".NET の例外",
}


def valid_diagnostic(phase, detail):
    if type(detail) is not dict or type(detail.get("taskObserved")) is not bool:
        return False
    checkpoint = detail.get("checkpoint")
    if type(checkpoint) is not str or checkpoint not in CHECKPOINTS:
        return False
    if set(detail) == {"taskObserved", "checkpoint"}:
        return phase in ("task-observe", "task-timeout", "cleanup")
    if set(detail) != {"taskObserved", "checkpoint", "exitCode"}:
        return False
    code = detail["exitCode"]
    if type(code) is not str or not re.fullmatch("[0-9A-F]{8}", code):
        return False
    if phase == "cleanup":
        return True
    if code != "00000000":
        return phase == EXIT_PHASES.get(code, "task-exit")
    if phase == "done":
        return checkpoint == "receipt"
    if phase == "task-progress":
        return checkpoint != "receipt"
    return phase in ("task-receipt", "result", "result-steps", "result-frames")


def valid_projection(row):
    if "diagnostic" not in row:
        return row.get("stage") not in ("task-progress", "app-progress-write")
    if row.get("mode") != "wpf" or not row.get("sent") or not row.get("receipt"):
        return False
    stage = row.get("stage")
    if row.get("operation") == "observed":
        return stage is None and valid_diagnostic("done", row["diagnostic"])
    return (row.get("operation") == "guest-failed" and type(stage) is str
            and stage in STAGES and valid_diagnostic(stage, row["diagnostic"]))


def diagnostic_text(phase, detail):
    if not valid_diagnostic(phase, detail):
        raise ValueError("invalid task diagnostic")
    start = "確認済み" if detail["taskObserved"] else "未確認"
    checkpoint = CHECKPOINTS[detail["checkpoint"]]
    value = "未取得"
    label = "終了値"
    if "exitCode" in detail:
        code = detail["exitCode"]
        if code in ("00041301", "00041303"):
            label = "最終状態値"
        value = "0x" + code
        hint = EXIT_HINTS.get(code)
        if hint:
            value += f"（参考情報・{hint}）"
        elif phase == "cleanup" and code in EXIT_PHASES:
            value += "（" + DIAGNOSTICS[EXIT_PHASES[code]] + "）"
    return f"タスク起動は{start}。{label}は{value}。合成アプリの最終到達点は{checkpoint}。"
