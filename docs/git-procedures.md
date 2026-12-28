# 製品のGit検証手順

初版の対象は Linux 版 python:3.12-slim-bookworm と標準ライブラリで動く合成試験。製品の参照コミットから指定したファイルを product/ に、手順の参照コミットからテストと合成入力を verify.py と fixture.json に展開する。Git の作業ツリーや課題本文のコマンドは使用しない。手順の宣言は製品リポジトリの .demiglace/verification.json で管理する。

```json
{
  "project": "<プロジェクトUUID>",
  "image": "sha256:<承認したローカルイメージIDの64桁>",
  "files": ["product.py"],
  "test": "checks/verify.py",
  "fixture": "checks/data.json",
  "cleanup": "discard",
  "evidence": "observed.json",
  "checks": [{"key":"issue","label":"2件を表示","expected":"2"}]
}
```

1. 管理・承認権限を持つ人が手順とコード、機密情報の有無、課題側の条件と並び、固定イメージを確認する。出力は公開可能な文字列の実測値のみ。例は `{"issue":"2"}`。Gitの手順自体に権限はない。
2. 「Gitの検証手順と実行証跡」で両コミットを1回だけ承認する。承認者が下記を実行し、認証情報はプロンプトで入力する。自動取得を行わないため指定のローカルリポジトリに両版が必要。社内CAは --ca で指定できる。
3. 1時間以内に開始する。専用ランナーはネットワークなしの使い捨てコンテナで試験する。許可取消や緊急停止を確認して実行を打ち切り、結果受理時にも再検査する。中断や不明時はサーバーの状態とコンテナの回収を確認し、再承認する。

```powershell
python -B -X utf8 ops/git_procedure.py $repo $hostName $project $issue $request
```

履歴には課題版、対象、手順、項目キー、期待・実測値と判定を残す。#109 の証跡表示に渡せる最小単位で、画像の保存やデータベースの接続は含めない。結果は承認者のランナーによる報告。AIへの委任権限、独立審査、完了承認は別に管理する。
