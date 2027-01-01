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
    "task-window": "監視と撤去に必要な残り時間が足りず、起動を見送り。",
    "task-history": "試験VMでタスク履歴の有効化を確認できず、起動を見送り。",
    "task-history-rollback": "試験VMで開始要求の成立とタスク履歴の復元を確認できず。",
    "task-history-restore": "開始要求の成立後、試験VMでタスク履歴の復元を確認できず。",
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
    "task-conflict": "タスクの成功と対象プロセスまたは停止記録が矛盾。",
    "result-steps": "結果票の読み取りまたは時刻の検査に失敗。",
    "result-frames": "合成画像の読み取りまたは形式の検査に失敗。",
}
STAGES = LEGACY.union(DIAGNOSTICS)
BEFORE_DISPATCH = frozenset({
    "identity", "download", "digest", "expand", "account", "reboot", "desktop",
    "task-setup", "task-register", "task-check", "task-start", "task-history", "task-history-rollback", "task-window",
})
REQUIRE_DIAGNOSTIC = ("task-progress", "app-progress-write", "task-conflict", "task-history-restore")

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


FIRST_READY = {
    "none": "未観測", "early": "5秒以内", "middle": "5秒超55秒未満",
    "near": "55秒以上66秒未満", "late": "66秒以上",
}
PROCESS = {
    "unseen": "未観測", "unavailable": "照合不能", "ambiguous": "複数一致",
    "seen": "起動を観測",
}
SESSION = {
    "same": "同じセッション", "different": "別セッション",
    "absent": "対象シェル未検出", "unknown": "不明",
}
REASONS = {
    "disabled": "照会時に履歴が無効",
    "unavailable": "履歴を取得できず", "none": "該当記録なし", "unmatched": "実行を特定できず",
    "terminated": "強制終了（理由不明）", "limit": "実行時間超過", "request": "停止要求",
    "battery": "バッテリーへ切替", "idle": "アイドル終了",
    "start-failed": "タスク開始失敗", "action-failed": "アクション開始失敗",
}
HISTORY = {"kept": "開始前から有効（設定変更なし）", "restored": "一時有効化後に復元済み", "failed": "復元未確認"}
MODULE_READ = {"none": "未観測", "ok": "照会済み", "partial": "一部照会不能", "unavailable": "照会不能"}
MODULES = {
    "fxr": "hostfxr", "policy": "hostpolicy", "clr": "CoreCLR", "jit": "JIT",
    "guest": "Guest.dll", "wpf": "PresentationFramework", "graphics": "WPF描画ライブラリ",
}


def _hex_code(value):
    return type(value) is str and re.fullmatch("[0-9A-F]{8}", value) is not None


def _valid_observation(data, observed):
    if type(data) is not dict:
        return False
    fields = {"running", "recent", "firstReady", "process", "session", "reason"}
    if "processExit" in data:
        if data.get("process") != "seen" or not _hex_code(data["processExit"]):
            return False
        fields.add("processExit")
    if set(data) != fields or type(data["running"]) is not bool or type(data["recent"]) is not bool:
        return False
    if observed != (data["running"] or data["recent"]) or not observed and data["firstReady"] != "none":
        return False
    return all(type(data[k]) is str and data[k] in labels for k, labels in (
        ("firstReady", FIRST_READY), ("process", PROCESS), ("session", SESSION), ("reason", REASONS)))


def _milliseconds(value):
    return type(value) is int and 0 <= value <= 1_800_000


def _valid_runtime(phase, runtime, observation):
    required = {"limitSeconds", "history", "moduleRead", "modules", "maxPollGapMs", "cleanupStop"}
    process_times = {"lastAliveMs", "exitSeenMs", "durationMs"}
    if type(runtime) is not dict or not required <= set(runtime) <= required | process_times | {"firstReadyMs"}:
        return False
    if type(runtime["limitSeconds"]) is not int or runtime["limitSeconds"] != 120:
        return False
    if type(runtime["cleanupStop"]) is not bool or (runtime["cleanupStop"] and phase == "done"):
        return False
    history, read = runtime["history"], runtime["moduleRead"]
    if type(history) is not str or history not in HISTORY or type(read) is not str or read not in MODULE_READ:
        return False
    if phase != "cleanup" and (history == "failed") != (phase == "task-history-restore"):
        return False
    modules = runtime["modules"]
    if type(modules) is not dict or not modules.keys() <= MODULES.keys():
        return False
    if modules and read not in ("ok", "partial"):
        return False
    if not all(_milliseconds(v) for v in modules.values()) or not all(
        _milliseconds(runtime[k]) for k in (set(runtime) - required) | {"maxPollGapMs"}
    ):
        return False
    ready = runtime.get("firstReadyMs")
    bucket = ("none" if ready is None else "early" if ready <= 5000 else "middle" if ready < 55000
              else "near" if ready < 66000 else "late")
    if bucket != observation["firstReady"]:
        return False
    if observation["process"] != "seen" and (read != "none" or process_times.intersection(runtime)):
        return False
    if read != "none" and "lastAliveMs" not in runtime:
        return False
    if "durationMs" in runtime and "exitSeenMs" not in runtime:
        return False
    if "exitSeenMs" in runtime and max([runtime.get("lastAliveMs", 0), *modules.values()]) > runtime["exitSeenMs"]:
        return False
    if phase == "done":
        if observation["process"] == "seen" and "exitSeenMs" not in runtime:
            return False
        if any(runtime.get(k, 0) > 130000 for k in ("firstReadyMs", "maxPollGapMs", "exitSeenMs")):
            return False
    return True


def valid_diagnostic(phase, detail):
    if type(detail) is not dict or type(detail.get("taskObserved")) is not bool:
        return False
    checkpoint = detail.get("checkpoint")
    if type(checkpoint) is not str or checkpoint not in CHECKPOINTS:
        return False
    fields = {"taskObserved", "checkpoint"}
    observation = detail.get("observation")
    if "observation" in detail:
        if not _valid_observation(observation, detail["taskObserved"]):
            return False
        fields.add("observation")
    if "runtime" in detail:
        if observation is None or not _valid_runtime(phase, detail["runtime"], observation):
            return False
        fields.add("runtime")
    elif phase == "task-history-restore" or (observation and observation["reason"] == "disabled"):
        return False
    if set(detail) == fields:
        return phase in ("task-observe", "task-timeout", "cleanup", "task-history-restore")
    if set(detail) != fields | {"exitCode"}:
        return False
    code = detail["exitCode"]
    if not _hex_code(code):
        return False
    if phase in ("cleanup", "task-history-restore"):
        return True
    if code != "00000000":
        return phase == EXIT_PHASES.get(code, "task-exit")
    conflict = observation is not None and (
        observation["process"] == "ambiguous"
        or observation.get("processExit", "00000000") != "00000000"
        or observation["reason"] not in ("unavailable", "none", "unmatched"))
    if phase == "task-conflict":
        return conflict
    if phase == "done":
        return checkpoint == "receipt" and not conflict
    if phase == "task-progress":
        return checkpoint != "receipt"
    return phase in ("task-receipt", "result", "result-steps", "result-frames")


def valid_projection(row):
    if "diagnostic" not in row:
        return row.get("stage") not in REQUIRE_DIAGNOSTIC
    if row.get("mode") != "wpf" or not row.get("sent") or not row.get("receipt"):
        return False
    stage = row.get("stage")
    if row.get("operation") == "observed":
        return stage is None and valid_diagnostic("done", row["diagnostic"])
    return (row.get("operation") == "guest-failed" and type(stage) is str
            and stage in STAGES and valid_diagnostic(stage, row["diagnostic"]))


def _runtime_text(runtime):
    if not runtime:
        return ""
    pieces = [f"タスク制限{runtime['limitSeconds']}秒", "履歴は" + HISTORY[runtime["history"]]]
    for k, label in (("firstReadyMs", "初回終了候補"), ("maxPollGapMs", "最大照会間隔"),
                     ("lastAliveMs", "最終生存観測"), ("exitSeenMs", "終了観測"), ("durationMs", "プロセス実行時間")):
        if k in runtime:
            pieces.append(f"{label}{runtime[k]}ms")
    pieces.append("DLLは" + MODULE_READ[runtime["moduleRead"]])
    if runtime["modules"]:
        pieces.append("DLL初回観測 " + "、".join(
            f"{MODULES[k]} {ms}ms" for k, ms in sorted(runtime["modules"].items(), key=lambda p: (p[1], p[0]))))
    if runtime["cleanupStop"]:
        pieces.append("観測後の撤去時に停止要求")
    return "\n" + "、".join(pieces) + "。"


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
    if "observation" in detail:
        data = detail["observation"]
        task = {(True, True): "実行中を観測・実行時刻が一致", (True, False): "実行中を観測・時刻未確認",
                (False, True): "実行時刻のみ一致", (False, False): "実行記録は未確認"}
        process = PROCESS[data["process"]]
        if detail["checkpoint"] == "unknown":
            checkpoint = "記録なし（Main 到達は不明）"
        result = "未取得"
        if "processExit" in data:
            code = data["processExit"]
            result = "0x" + code
            # Scheduler status constants have no defined meaning as process return codes.
            if code in EXIT_HINTS and not code.startswith("000413"):
                result += f"（参考情報・{EXIT_HINTS[code]}）"
            elif code in EXIT_PHASES and code.startswith("004450"):
                result += "（" + DIAGNOSTICS[EXIT_PHASES[code]] + "）"
        return (f"タスクは{task[data['running'], data['recent']]}。終了候補の初回観測は{FIRST_READY[data['firstReady']]}。"
                f"タスクの最終結果は{value}。Guest.exe は{process}、プロセス終了値は{result}。"
                f"観測終了時の対話環境は{SESSION[data['session']]}。停止・失敗の記録は{REASONS[data['reason']]}。"
                f"合成アプリの最終到達点は{checkpoint}。" + _runtime_text(detail.get("runtime")))
    # Previously posted notes are deduplicated by their exact text.
    return f"タスク起動は{start}。{label}は{value}。合成アプリの最終到達点は{checkpoint}。"
