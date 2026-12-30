# ローカル初版の配布判定

2026-12-27　**手元の評価用に配布可。一般公開は保留。** 人手による比較は依頼により延期。13組とも未計測であり、[導入判断](requirements.md#導入判断) の30%短縮は未判定。外部へのアップロードは実施していない。

## 基本4ロール対応版（2026-12-27）

[ローカル評価版 ZIP](../artifacts/release/demiglace-local-rc-2a6920118e4e.zip)（159,412,414 bytes）と [SHA-256](../artifacts/release/demiglace-local-rc-2a6920118e4e.zip.sha256)。ハッシュは `3b1e74cfb64b882d5b45026ab6d650685326973d0542e8f5212bfc4f1fbfc72d`。署名なし、一般公開は引き続き保留。

[配布試験の記録](../artifacts/rc-role-test.log)では、ZIPと同梱ファイル、4イメージID、初期管理者の作成、一般利用者への変更後も所属が残ること、同じ個人キーでの再昇格、合成課題と添付、端末登録を確認した。別の Compose プロジェクトに復元後、管理者権限とプロジェクト一覧、課題と添付、証明書更新、端末失効を確認した。試験元と復元先は撤去済み。導入にはこのZIP内の手順を使用する。

## 旧評価版の配布物と再検証

- [評価版 ZIP](../artifacts/release/demiglace-local-rc-a33d9d340434.zip)（157,397,813 bytes）と [SHA-256](../artifacts/release/demiglace-local-rc-a33d9d340434.zip.sha256)。ローカル生成物のためソースだけを移した場合は再生成が必要。
- SHA-256 は `48400cfe0190573942678927d7951f1afc503327a91e1e558d83e7ae401785c7`。改変検知用。発行者の電子署名はない。
- [同梱手順](local-release.md) に導入、初回ログイン、端末登録、停止、バックアップ、別プロジェクトへの復旧、対象外機能を記載。ZIPにイメージ4点、Compose設定、運用スクリプト、Windowsランナー、保存サンプル、SilverHamuライセンス、検査用ハッシュを収録。ホストのPython依存パッケージやVS、AIは別途必要。
- [生成](../ops/local_release.py) は Python 3.11 以降、Docker Desktop Linux amd64 とローカルの python:3.12-slim-bookworm イメージを用意し `python -X utf8 ops/local_release.py`。毎回固有タグを使う。[配布試験](../ops/local_release_test.py) は runner/requirements.txt と requests を導入後、信頼できる自前のZIPに対して `python -X utf8 ops/local_release_test.py ZIPのパス` を実行する。既存の通常環境を操作しない。

## 旧評価版の配布試験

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
