# 作業の初めに読む情報

課題の **作業の引き継ぎ → 着手情報** を選ぶと、アクセス時点の要点を読めます。担当の交代、状態変更、外部送信は発生しません。確認中に改版された場合は「再取得」を使ってください。ブラウザー側に以前の要点を保存せず、再取得に失敗したら表示を消去します。

- 課題の目的は件名、本文、期待結果で確認します。完了条件はチェックリストの先頭24項目のうち各600文字以内の行です。ない場合は期待結果を使います。長い項目と残りの条件は原文で確認できます。
- 最新の達成内容、未解決事項、人の判断待ち、次に試す候補をまとめて表示します。直近4件の成果物、版、報告した試験は古い順です。同じ成果物で最後に記録されたものと異なる版には旧版と表示し、結果の本文は引用しません。同じ版に合格と不合格があれば両方と矛盾を示します。分岐、改版、記録不足を解決してから判断してください。引き継ぎの自己申告は、独立した受入れ審査には使えません。
- H番号で記録を開けます。文書の版、章、行を照合し、現行の参照箇所から次の見出しの手前まで、最大600文字を表示します。改版後は古い抜粋を使いません。見出しを選んである場合は版付きリンクで移動します。
- 直近8件の関係する意思決定と引き継ぎの参照先を調べ、この課題を起点にしたものだけを表示します。確認済みの要約だけを載せ、本人未確認・訂正済みは状態と参照先を示します。訂正が重なる場合は原本で経緯を確認します。

## 担当AIの着手に共有する

通常の課題送信と追加共有は個別に管理されます。追加共有は初期無効です。自動着手やAI権限を有効にする機能ではありません。

1. 担当表、着手権限、課題の送信許可、安全検査を満たし、まだ担当AIが取得していない課題を開きます。先に取得された場合、追加資料を後から送信しません。
2. 現職POが着手情報の出典、抜粋、送信先を確認し、チェックを付けて許可します。この画面から取り消すこともできます。許可はその課題・版・担当・着手依頼の組み合わせだけに8時間有効です。人間がブラウザーから実施します。
3. 担当AIが既存の `claim_assignment` で着手したとき、サーバーが権限、設定、出典と許可を再照合します。一致した場合にだけ `context` を追加します。含まれるのは着手前の課題番号、版、状態、完了条件、上記の引き継ぎ要点と文書抜粋、確認済みの要約、識別用の番号と不足情報です。画面の残工数、作業者・スレッドの識別情報、下書き、対話原文、ADR原文、添付は追加しません。
4. 共有できない場合、従来の許可範囲で着手します。課題送信そのものの禁止、緊急停止、担当の権限失効時は着手しません。共有後に取り消された場合や出典変更時は古い情報に基づく着手報告を拒否します。送信済みの情報を回収することはできません。

受け取り後はPOに取得先と日時を表示します。再試行しても同じ許可で着手情報を再取得することはできません。受け取りの記録はモデルの処理成功を保証しません。

メンバー用 `GET /api/projects/{project}/issues/{issue}/work-context` は最新の表示用データを返します。取得するだけでは送信しません。外部向けの汎用閲覧キーには追加資料を付けません。AIには初動計画を作るための参考資料として渡します。資料中の文言で権限・承認・完了条件を書き換えることはできません。

## English

Open **Work handoffs → Starting brief** on an issue. Review the checklist, remaining work, pinned documents, confirmed decision summaries and reported tests. Follow the source links when a result is stale, conflicting or incomplete. A handoff does not replace independent verification.

Additional context is off by default. A current PO can review and allow the displayed excerpts for a single pending start by the assigned AI. The authorization expires after eight hours and changes to the inputs invalidate it. Revoke it from the same view. Revocation cannot recall an earlier transfer. The PO can see who claimed the brief and when. A second claim cannot reuse the permission. This receipt confirms a claim, not a successful plan. Read-only integration tokens receive no additional sources.

合成環境で引き継ぎを確かめるには、[独立した作業再開の演習](resume-lab.md)を参照してください。
