"""Failure codes shared by the result validator and the offline issue reporter."""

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
    "result-steps": "結果票の読み取りまたは時刻の検査に失敗。",
    "result-frames": "合成画像の読み取りまたは形式の検査に失敗。",
}
STAGES = LEGACY.union(DIAGNOSTICS)
