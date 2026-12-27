# 手元の AI 起動と VS 接続の実験

2026-12-26 ｜ [要件定義書](../../docs/requirements.md) L01・L03・A02 ｜ Kudaki の agent-poc

**判定は条件付き採用。** 登録した操作を専用ランナーが実行し、手元の Codex CLI が観測結果を読み取って報告する。既知の例外に対して、手作業でプロンプトを転記せずに発生位置とスタックを返せた。AI による任意の画面操作や、Web の課題への書き戻しは今回の成功範囲に含まない。

## 技術選定

| 候補 | 堅牢性・保守性・表現力の判断 |
|---|---|
| C# / .NET 10 / ASP.NET Core | 採用。nullable と警告のエラー化、実行期限とキャンセル、型付きの観測結果を一つの言語で扱える。ASP.NET Core は今回のローカル MCP と将来の Docker 上の API に使い、Windows 依存を端末側に閉じ込める。 |
| TypeScript / Node.js | Web UI と非同期処理に向く。今回の WPF・VS 周辺は別言語との境界が増える。Web UI の候補として残す。 |
| Rust / Axum | 所有権による資源管理は有力。既存の .NET デスクトップ資産との接続や診断を二つの言語で保守するコストが増える。 |

WPF は再現対象だけに使用する。業務画面の表現力は、この実験では比較できない。Web UI はタイムライン、動画同期、キーボード操作の試作で選定する。選定は資産と開発手順に基づくもので、言語間の性能比較は行っていない。

## 再現方法

Windows、PowerShell 7、.NET 10 SDK とデスクトップランタイム、VS 2026 Community の Exp に導入済みの vs-mcp、隣接する Unofficial-VS-MCP の scripts が必要。Agent では Node.js、ユーザー単位の npm 版 Codex CLI、既存のログインと gpt-6.2-sol の利用枠も使う。モデル処理は外部で行われるため、この合成サンプル専用とする。

リポジトリのルートでいずれかを実行する。

```powershell
./experiments/agent-poc/run.ps1 -Mode Evidence
./experiments/agent-poc/run.ps1 -Mode Cancel
./experiments/agent-poc/run.ps1 -Mode Agent
```

Evidence は AI を使わず診断する。Cancel は開始から約 1.5 秒後に期限を発火させる。Agent は既定の一括実行。毎回 artifacts 以下に新しい ID のディレクトリを作る。before.png は操作直前の画面、evidence.json は観測値、report.md は AI の報告。実験用の生成物は Git 管理外。

## 結果と制約

- [Fixture](Fixture/Program.cs) の保存ボタンを vs-mcp の ui_find_elements で一意に特定し、ui_capture_window と ui_click を実行した。隔離デスクトップで既定描画の画像が空白だったため、サンプルをソフトウェア描画に限定した。画像の内容は目視確認。実製品での描画方式は未検証。
- [Probe](Runner/Probe.cs) で VS の停止とスタックを取得した。実機の拡張には debug_exception_snapshot がなく、debug_get_callstack の行番号は 0 だったため、固定した例外情報と StackTrace から行番号を取得した。任意式は受け付けない。英語の行表記に依存するため、他の言語設定・シンボル欠落時は要検証。
- 非対話 CLI に操作用 MCP を直接渡した試行は承認画面を使えず中止。採用案では [Runner](Runner/Program.cs) が VS を停止してから、ループバックのランダムな URL で記録済みの観測だけを MCP 公開する。無効 URL の拒否を確認。ログイン済み CLI で成功し、例外型、メソッド、発生行を観測と照合した。ランダム URL は本番の端末認証を代替しない。
- 最終 Agent 実行 a3e3e30c041049ef8f3fe7e3aec5e70b は System.InvalidOperationException、Demiglace.Fixture.Program.SaveDraft、Program.cs:28 で一致した。メッセージは Draft title is empty.。保存時に空文字を渡すサンプルの挙動と一致する。
- Cancel では証跡を成功扱いせず、隔離 VS の終了を確認。実行中の CLI 自体の強制終了、認証失効、二重押下、端末オフライン、例外のない対象、実製品、MP4 保存は未検証。A02 全体の受入は後続工程で行う。

次の replay-poc では、同じ初期データで不具合版・修正版・再発版を比較し、録画ありとなしを別群で測定する。観測不足を未再現や修正成功と判定しないことを優先する。
