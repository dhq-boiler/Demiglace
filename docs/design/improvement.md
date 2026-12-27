# 原本の追跡と改善依頼

[要件 G06・G07・F11](../requirements.md) ｜ [独立試験と判定](judiciary.md) ｜ [設計](governance-flow.md) ｜ [自己開発 #9](../self-development.md) ｜ Kudaki `gov-loop`

## 課題から調査を始める

人間用 API は以下すべて `/api/projects/{project}` からの相対パス。対象プロジェクトの権限を毎回確認する。

1. `GET /trace/issue/{issue}?direction=both&depth=2` を開く。返却された nodes の type と id が次の起点になる。links の from と to は原本同士の向きを保つ。
2. 判定に至った根拠なら verdict から in、要件変更の影響先なら requirement_version から out を指定する。各ノードは **type と id の組** で識別する。たとえば障害と課題には同じ UUID が使われる。
3. `GET /issues/{issue}/improvements` で現在の判定と未解決の依頼を確認する。過去の判定は `GET /issues/{issue}/findings` で時系列をたどる。履歴上の合格だけでは今も有効か分からない。
4. 手順版から調べるには `GET /trace/recipe_version/{issue}.{version}?direction=out&depth=1` を使う。手順版の version は確定時のダイジェスト、label は対象ビルドのハッシュ。原本は `GET /issues/{issue}/recipes/{version}` で取得し、digest と recipe.environment.buildHash を照合する。同じ手順版での再試行は executed_as で別々の replay_run に結び付く。
5. 録画から戻る場合は `GET /trace/video/{file}?direction=in&depth=1` の captures から試行を特定し、`GET /trace/replay_run/{run}?direction=in&depth=1` の executed_as から手順版に戻る。録画が閲覧可能なときだけ video の version を取得した MP4 の SHA-256 と照合する。手順版への関連は新しい試行と回帰登録時に作成される。導入前の全試行の索引再構築は行わない。
6. 障害時は release → incident → issue から原因を追う。incident の affects は発生版の要件、amended は改正先。障害課題に要件改正を紐付けるか、既存の回帰試験を固定して次のビルドを検証する。regression → regression_result → replay_run で再発の有無と実行記録を確認する。

### 追跡 API

|操作|入力と制限|
|---|---|
|GET /trace/{type}/{id}|direction は in・out・both、depth は1〜4。既定は both と1。最大200ノード、索引走査800件。truncated が真なら境界のノードを起点に再照会する。|
|MCP get_trace|read スコープ。type・id・direction・depth。添付本文の権限は付与しない。|
|POST /trace/links|管理者が from と to に各 {type,id}、relation に related・documents・tests のいずれかを指定する。自分自身、同一関連の二重登録、他案件は拒否する。|
|POST /trace/links/{id}/unlink|管理者が reason を指定。手動リンクだけ解除できる。GET /trace/links/{id} で解除者、時刻、理由を照合する。|
|POST /trace/documents|管理者が issue・kind（minutes、design、wbs）・reference・digest を送る。digest は原本の SHA-256。WBS は reference に Kudaki の作業 ID を指定する。工数や依存の編集は Kudaki 側で行う。|

原本、双方向の索引と監査記録を同一トランザクションで更新する。自動リンクは原本側の操作を監査に記録し、手動操作は trace.link と trace.unlink を別に記録する。自動登録の対象は導入後に保存した記録。旧データの一括索引作成は含まない。

### 閲覧と欠損の区別

|availability|扱い|
|---|---|
|available|参照可能な索引。外部原本は登録時に申告された参照を表す。|
|restricted|閲覧制限。監査人は追跡先の本文や題名を取得できない。監査参照は監査人が連鎖を照合するために使用する。|
|expired|保存期限満了。保護期間中の証拠は期限切れにしない。|
|deleted|削除理由と日時を確認する。物理削除前は日時が未確定の場合がある。|
|missing|証拠メタデータ欠落、保管先からの読み込み失敗、暗号化された原本の破損、ハッシュ不一致。|

通常添付は権限を確認後に復号・照合する。実装差分と司法証拠は管理者が整合性だけ確認できる。追跡経由で本文・ファイル名・秘密情報・未公開の試験手順は返さない。監査人は通常の閲覧権限と分け、監査ログから操作と拒否の経緯を検証する。

## CI と公開後の障害

- 環境管理者が `POST /trace/ci` で issue、run、commit（小文字40桁）、artifact（当該課題の提出ハッシュ）、outcome（pass・fail・cancelled）、passed、failed、logDigest を登録する。任意の repository と pull は GitHub の許可リストで制限する。同じリポジトリ・実行 ID の同内容再送は既存 ID を返し、差し替えは拒否する。CI は参考情報で、司法証拠に昇格しない。
- 管理と環境管理の権限を持つ人間が `POST /trace/releases` に issue、verdict、tag、approvalDigest を送る。現行の有効な合格と別途取得した公開承認記録のハッシュを紐付ける。公開済み版の台帳であり、デプロイは実行しない。
- 書込担当が `POST /trace/incidents` に release、issue（障害課題）、requirement、revision を送る。障害課題の foundVersion と公開タグ、および公開判定の対象要件版を照合する。

CI・文書・公開承認は明示取り込み。外部の原本を自動取得せず、申告内容の真偽やリンクの継続的な到達性も検証しない。GitHub の PR とコミットは取り込んだ組み合わせを参照する。実リポジトリへの投稿、クラウド起動、外部通知は行わない。

## 判定ごとの改善

判定時に改善依頼と担当向け通知を作る。初期期限は暫定で7日。元の記録を残し、結果を再評価するたびに新しい判定として記録する。

|判定|依頼と解決条件|
|---|---|
|不合格|実装担当へ修正依頼。司法が return で差し戻し、別の成果物と新たな試行で合格した後に管理者が解決する。|
|判定不能|司法へ補完依頼。欠落区分を検証し、再判定で有効な合格を得てから管理者が解決する。|
|再審議|議員へ付議。要件を確定し、新しい有効な合格を確認した後に議員が解決する。|
|合格|確認依頼のまま。要件改版や失効、方針変更、証拠破損、差し戻し、未解決の異議があれば現在の候補から外す。|

- `GET /issues/{issue}/improvements?page=0` は新しい順に20件。current.eligible が有効な合格の判定。担当AIは govern スコープの MCP get_improvements に issue と page を指定する。行政の応答には独立試験の区分別結果を含めない。
- `POST /issues/{issue}/appeals` は書込権限のある人間が最新の finding、reason、未来の due を指定する。同時に開ける異議は課題ごとに1件。異議の解決は議員だけが reason 付きで行う。議決や司法判定を直接変更しない。
- `POST /issues/{issue}/improvements/{request}/resolve` は reason と、新しい合格の finding を指定する。異議では finding を省略する。closed と解決理由は元の依頼と別に記録する。

[追跡の受入試験](../../ops/trace_test.py) ｜ [改善・障害・CI の試験](../../ops/cycle_test.py) ｜ [再検証と失効](../../ops/judiciary_test.py)

