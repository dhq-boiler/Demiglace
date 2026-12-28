# 課題の AI 翻訳

編集できる参加者が、課題の詳細で「AI翻訳 / Translate」を開き、件名・本文・期待結果・実際の結果・手順のうち1項目と翻訳先を選びます。ブラウザーの言語を候補にします。確認欄に表示した原文だけを依頼します。機密情報は送らないでください。憲法本文から言語や操作を推測しません。

依頼者には最新1件の原文と参考訳を併記します。承認や課題本文の変更には使いません。数値・否定・固有名詞を原文と照合してください。期限は1時間です。依頼中に取り消すと、それ以降の取得・回答を拒否します。取得済みの内容は回収できません。改版、担当権限の変更、停止後は古い訳を使いません。

## 専用担当の運用

管理者が「翻訳専用」だけを付与した担当を1つ登録し、担当の所有者が翻訳専用キーを発行します。設定だけで送信や課金は始まりません。送信許可がある場合のみ、担当が画面の Issue と Request を照合して実行します。契約枠がない場合は実行しません。

```powershell
./ops/translation-agent.ps1 -Server $origin -CertificateThumbprint $certificate -Token $secureToken -Issue $issue -RequestId $request -AllowModel
```

既存契約の gpt-6.2-sol を低い推論設定で1回使用します。自動再試行や上位モデルへの切り替えはありません。Web、アプリ、プラグイン、シェルを無効にし、原文と翻訳先をモデルへ渡します。翻訳連携の認証情報やプロジェクトの他の資料は渡しません。失敗時は画面で更新し、原文と依頼状態を確認します。REST の `/api/integration/translation/get` と `/api/integration/translation/answer`、MCP の `get_translation` と `answer_translation` でも同じ権限・依頼IDを照合します。
