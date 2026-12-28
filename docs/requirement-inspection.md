# 着手前の要件確認

管理者がメンバー画面で専用 AI 1 名に「要件インスペクション専用」を付与する。担当者は同じ目的の短期キーを発行する。課題の編集者は「着手前の要件インスペクション」で原文と必要な章を確認して依頼する。失効は1時間。実文書を利用する場合は送信範囲とモデル利用の許可を別途確認する。

専用の REST または MCP の get_inspection と answer_inspection を使う。ローカルで1回処理するときは、画面の2つの ID と、別途取得した証明書の拇印を指定する。

```powershell
./ops/inspection-agent.ps1 -Server $server -CertificateThumbprint $thumb -Token $secureToken -Issue $issue -RequestId $request -AllowModel
```

画面を更新し、引用と解釈別のテスト例を人が照合する。採用すると理由を発議の下書きに転記できる。Git 連携中は文書をリポジトリで変更してから発議する。見送り・保留にも理由を残す。引用の一致は指摘の正しさを保証しない。分析失敗や改版時は最新の原文で依頼し直す。
