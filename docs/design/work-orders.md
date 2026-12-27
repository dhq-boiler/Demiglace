# 行政AIの作業委託と中断

[要件 G03](../requirements.md) ｜ [役割の委任](governance.md) ｜ [人間の議決](legislation.md) ｜ [自己開発 #7](../self-development.md) ｜ Kudaki `gov-do`

## 何ができるか

監督AIが承認済み要件の作業を順番付きの手順に分け、G02で割り当てた実装AIに委託する。担当、要件版とハッシュ、課題版、先行課題、作業ID、締切と利用枠を一緒に固定する。管理者は課題詳細の「行政AIの作業委託」を開き「委託状況を更新」で最新値を確認できる。中断する場合は理由を記入して要求し、停止確認後にもう一度更新する。

作業ID（wbs）は参照用の文字列。自己開発では dg-56 のように課題番号を使い、旧Kudaki IDは既存の委託で保持する。実在確認と工数の自動同期は未実装。モデルの起動、手順の生成、コマンドと入力の選別は呼び出し側が担う。ローカル検証に外部の課金APIは使わない。

## 委託から提出まで

課題に限定した `govern` キーで `POST /api/integration/work` または MCP `work_order` を使う。全操作に `issue` と `action` が必要。plan は課題の revision、status 以外の後続操作は受け取った order（応答の id）と version を送る。競合時は status を取り直す。

1. 人間が要件を承認し、実装AIが `govern_issue start`。監督AIが次の形式で plan を送る。先行課題は完了済み、関連要件は現行版が全て承認済み、少なくとも1件の現行版に対象課題が必要。期限は全担当キーの有効期間内に収める。
2. 実装AIが claim。着手は1件だけ成功する。長い処理は60秒のリース内に heartbeat を送る。progress で完了手順数 done と今回消費した tokens・yen を報告する。
3. submit には全手順完了、変更後の files（path と content）、selfTest、tokens、yen が必要。提出は最大64ファイルで、メタデータを含む保存用JSONは1 MiB以内。暗号化して保管し、監督AIだけが inspect で内容を確認できる。
4. 監督AIの `govern_issue review` 時に課題版、担当、要件、期限、保存期限、提出物のハッシュを再確認する。自己試験は独立試験に算入しない。司法による差し戻し後は新しい課題版で再計画する。要件に紐付けたことのない従来課題は提出必須の対象外。

```json
{
  "issue": "00000000-0000-0000-0000-000000000001",
  "action": "plan", "revision": 3, "wbs": "gov-do",
  "tasks": ["変更", "自己試験"], "allowed": ["src/"], "denied": ["src/private/"],
  "seconds": 120, "maxAttempts": 2, "maxCalls": 4, "maxTokens": 1000, "maxYen": 10
}
```

## 停止条件と復旧

|状況|結果と運用|
|---|---|
|通常の失敗|fail に理由と消費量を記録。試行・利用枠が残る場合のみ waiting に戻る。再着手は明示的な claim が必要。|
|取消|監督の cancel または管理者の中断要求。待機中は即時 cancelled。実行中は stopping にし、実装側が片付けて stopped を返すまで確認待ち。|
|期限・失効・改版・利用枠・提出範囲の違反|追加の進行を拒否し、管理者と閲覧可能な起票者に通知。実行中は停止確認を待つ。|
|通信断によるリース切れ・バックアップ復元|未完了の委託を blocked とし、結果不明のまま自動再実行しない。実行端末と記録を照合する。自動解除はない。|

同じ課題版には再計画できない。停止後に作業を改めて委託するときは担当の再委任など正当な改版が必要。結果不明の案件は原因を解決してから別課題で扱う。管理者は `/api/projects/{project}/issues/{issue}/work` で状態を取得し、末尾の `/cancel` に order・version・reason を POST する。

環境管理者は `/api/projects/{project}/issues/work-limits` の GET と PUT で revision・concurrent・monthlyYen を管理する。初期値は同時4件、月3,000円の仮設定。UTCの計画月に見積上限を全額予約し、中断しても枠を戻さない。calls は progress・fail・submit の消費報告単位。金額・トークン・残量区分は申告値であり、実請求額の保証やクラウド起動の許可には使えない。

## 隔離実行と検証

[実行例](../../ops/governance_race_test.py) は [手元のランナー](../../ops/work_runner.py) に選別済みのテキストとコマンドを渡す。課題本文を直接実行しない。事前にローカルの Docker に python:3.12-slim-bookworm が必要。外部通信とホストマウントを無効化し、実作業を非rootで最大30秒実行する。512エントリ、合計2 MiB以内のUTF-8ファイル追加・変更に限定。リンク・削除・範囲外の変更を拒否する。ファイル名検査と一部の秘密鍵形式の拒否では機密情報を網羅できない。資格情報や機密の入った入力は渡さない。API提出だけでは隔離環境で実行したことを証明できない。

- `python -X utf8 ops/work_sandbox_test.py -v` で隔離、期限、取消と後片付けを検査。
- `python -X utf8 ops/verify.py` で REST・MCP、競合、権限、停止、実提出、既存機能を回帰検査。Chrome と playwright-core がある環境で環境変数 DG_WORK_UI を 1 にすると管理画面の検査も行う。
