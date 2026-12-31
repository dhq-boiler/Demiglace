# ローカル初版の配布判定

## Web 1.0.64 の評価版（2027-01-01）

**作成端末での評価に限定し、正式配布を保留する。** [人手による調査時間の比較](acceptance-value.md)は0/13組で、[導入判断](requirements.md#導入判断)の30%短縮は未判定。実測した証跡と誤合格の有無を確認してから配布可否を判断する。[初見の利用者による観察](first-use.md)も参加者0人で、実案件の時間短縮とは別に評価する。

| 確認対象 | 合成環境で確認したこと |
|---|---|
| [ZIPの検査と導入](local-release.md) | ZIP、同梱ファイル、Linux amd64の4イメージを照合。ファイル破損・検査値の重複・余分なCompose設定を拒否し、ビルドとイメージ取得を禁止して起動した。 |
| 退避と復元 | 同一PC上の別のComposeプロジェクトに復元し、管理者権限・所属・課題・添付の保持、証明書の更新、端末と連携キーの失効を確認した。 |
| 復元に失敗した場合 | 破損したバックアップでは復元用ボリュームを作成せず、既存の復元先への上書きも拒否した。元の環境で添付を再取得し、試験後に両環境を撤去した。 |

再検証にはソース一式を含むGitリポジトリ、ローカルのDocker Desktop（Linux amd64）、PowerShell 7、Python 3.11以降、[端末の依存パッケージ](../runner/requirements.txt)と requests を使う。初期化用の `mcr.microsoft.com/dotnet/aspnet:10.0` と退避用の `python:3.12-slim-bookworm` はローカルに用意する。

1. リポジトリのルートで `python -X utf8 ops/local_release.py` を実行する。生成したZIPと同名の `.sha256` を手元に保管する。署名は付かない。
2. 生成した信頼できるZIPに対し、`python -X utf8 ops/local_release_test.py ZIPのパス` を実行する。試験用のデータと環境は本来の評価環境から分離される。

## 過去の配布判定（2026-12-27）

当時の人手比較は延期し、手元での評価に限定した。以下の生成物とログは作成端末にのみ保存している。

### 基本4ロール対応版

`artifacts/release/demiglace-local-rc-2a6920118e4e.zip`（159,412,414 bytes）のSHA-256は `3b1e74cfb64b882d5b45026ab6d650685326973d0542e8f5212bfc4f1fbfc72d`。署名なし、一般公開は引き続き保留。

配布試験（`artifacts/rc-role-test.log`）では、ZIPと同梱ファイル、4イメージID、初期管理者の作成、一般利用者への変更後も所属が残ること、同じ個人キーでの再昇格、合成課題と添付、端末登録を確認した。別の Compose プロジェクトに復元後、管理者権限とプロジェクト一覧、課題と添付、証明書更新、端末失効を確認した。試験元と復元先は撤去済み。

### 旧評価版の配布物と再検証

- `artifacts/release/demiglace-local-rc-a33d9d340434.zip`（157,397,813 bytes）。ローカル生成物のためソースだけを移した場合は再生成が必要。
- SHA-256 は `48400cfe0190573942678927d7951f1afc503327a91e1e558d83e7ae401785c7`。改変検知用。発行者の電子署名はない。
- [同梱手順](local-release.md) に導入、初回ログイン、端末登録、停止、バックアップ、別プロジェクトへの復旧、対象外機能を記載。ZIPにイメージ4点、Compose設定、運用スクリプト、Windowsランナー、保存サンプル、SilverHamuライセンス、検査用ハッシュを収録。ホストのPython依存パッケージやVS、AIは別途必要。
- [生成](../ops/local_release.py) は Python 3.11 以降、Docker Desktop Linux amd64 とローカルの python:3.12-slim-bookworm イメージを用意し `python -X utf8 ops/local_release.py`。毎回固有タグを使う。[配布試験](../ops/local_release_test.py) は runner/requirements.txt と requests を導入後、信頼できる自前のZIPに対して `python -X utf8 ops/local_release_test.py ZIPのパス` を実行する。既存の通常環境を操作しない。

### 旧評価版の配布試験

試験元 dgreleasea385f9b2ceff4c1faf2e985bcd4fe794、復元先 dgrelease9754d6f9b8e1429b8360e6e34f12bb67。同一PC上で空の一時フォルダーに展開。ZIPと内部ファイルのハッシュ、収録ファイル一覧、docker load 後の4イメージID、保存サンプル3版の整合性を確認した。

ビルドとpullを禁止した状態でループバックに起動。利用者作成、合成課題登録、添付の読出し、同梱ランナーでの登録、暗号化バックアップの作成・認証、別プロジェクトへの復元に成功。元の個人キーで課題IDと添付内容の一致、HTTPS証明書の変更、旧端末の失効を確認した。両試験環境を撤去し、通常環境の3サービスが healthy であることを確認した。

## 既存の受入記録と制約

下表は開発時の試験範囲。配布ZIPで全試験を再実行したものではない。

|必須機能・受入項目|根拠と範囲|
|---|---|
|F01〜03、A01|[復元](acceptance-a01.md)、[一覧・応答性](acceptance-quality.md)。別物理機での復元はソース版で確認済み。|
|F04、F09、A10〜11|[権限、停止、GitHub、MCP](acceptance-safety.md)。外部投稿は模擬先で検証。|
|F05〜08、F14〜15、A02・06・13・14|[AI調査、比較、録画、再実行](acceptance-flow.md)。自動再生の保証範囲は固定保存サンプル。|
|A03〜05|[Kudaki](acceptance-a03.md) のフォーカス単発失敗、[Kata](acceptance-a04.md) のPro操作未検証、[STREAM DIRECTOR](acceptance-a05.md) の実機依存に留意。|
|A12|[操作性](acceptance-quality.md)。読み上げはアクセシビリティツリーで確認、実音声は未確認。|
|F16、A15|[監査](operations.md#system-audit) とWBSの監査試験記録。外部への記録保全は運用で行う。|
|導入効果|[不具合13件](acceptance-value.md)。合成負例の誤合格0/26。人手比較の再開後に短縮率を評価し、公開可否を再判定する。|
