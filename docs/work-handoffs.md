# 作業を引き継ぐ

課題を開き、**作業の引き継ぎ → 引き継ぎを書く** を選びます。課題を読む権限があるメンバーだけが公開済みの記録を読めます。記録と下書きには編集権限が必要です。一般公開の課題でも、この記録はメンバー画面だけに出ます。

1. 何ができたか、どの成果物のどの版かを書きます。Git なら完全なコミット ID、手元のファイルなら版を一意に識別できる値を使います。
2. 試験結果と根拠を書きます。未実施の場合は「未検証」にし、何が足りないかを書きます。未解決事項と、次に1回だけ実行する作業を分けます。
3. 人の判断待ちは別欄に書きます。判断済みの内容は、この課題が起点の意思決定記録の番号で参照します。本人未確認と訂正済みの表示を確認します。記録を残しても承認にはなりません。
4. 該当する文書がある場合、現行版の該当章を選びます。見出しで検索できます。同名の見出しは版、章番号、行で見分けます。章全体を選ぶ場合は行番号のない項目を選びます。
5. 作業スレッドが紐付いている場合は元と先を指定できます。スレッドが未定なら空欄のままでも記録できます。続きを記録するときは前の記録の H に続く番号を指定します。前回の引き継ぎ先が決まっている場合は、そのスレッドから続けます。同じ記録を複数の後続から参照すると分岐を残せます。
6. 中断する場合は「自分の下書きを保存」。再開時に版を確認して「引き継ぎを記録」を選びます。下書きの共有や自動公開はありません。ほかのタブで編集された場合は最新の状態を確認してから再開します。

最終記録は追記され、タイムラインに古い順に並びます。内容を訂正するときは元の記録を参照して、訂正理由と正しい版を追記します。通常の課題コメントや審査結果は変更されません。会話全文や秘密を転載しないでください。

## API

メンバー用の通常の認証を使います。`/api/projects/{project}/issues/{issue}/handoffs` を起点に、以下の操作ができます。

| 操作 | 用途 |
| --- | --- |
| GET | 現在の課題版、末尾20件を古い順に取得。自分の下書き、紐付いた作業スレッドの ID も取得 |
| GET ?before=21 | 21より前の20件。以後は応答の next を利用 |
| GET ?number=1 | 1件の出典と現在の ADR 確認状況 |
| GET /sections?filter=保存 | 見出しの検索。続きは応答の next を after に指定 |
| PUT /draft | 自分の下書きを保存。note が null なら破棄 |
| POST | 記録を確定し自分の下書きを消去 |

保存時は最新の draft.version（初回は0）を draftVersion に指定します。操作ごとに requestId を生成し、応答が失われたときだけ同じ値と同じ内容で再送します。課題の版、下書きの版、紐付けや文書の版が変わった場合は 409 で停止します。

```json
{
  "requestId": "ead19674-cd44-4ce0-8f95-95c4300b9f47",
  "draftVersion": 0,
  "note": {
    "revision": 3,
    "achieved": "保存処理に再試行時の重複防止を追加",
    "artifact": "notes/save.cs",
    "version": "sample-7",
    "outcome": "pass",
    "test": "送信を3回繰り返し、保存結果は1件",
    "remaining": "再接続のケースが未確認",
    "next": "切断中に1件追加し再接続後の件数を確認",
    "pending": "実機を使うかどうか"
  }
}
```

outcome は pass、fail、untested のいずれかです。任意の from と to はこの課題の threads に含まれる ID、previous は同じ課題の引き継ぎ番号、decision はこの課題が起点の意思決定記録番号、section は /sections の key を使います。範囲外の ID は使えません。

## English

Open an issue and choose **Work handoffs**. Record the result, the exact artifact version, tests, open issues and next step. Keep decisions pending human action separate from the decision record number. Search approved headings to link a document section. If you have work threads, pick only those attached to the issue. Reference the preceding handoff number to continue a branch. Use **Save private draft** to pause and **Record handoff** to append a member-only entry. Neither operation reassigns work or approves the issue.

## 成果物と、その判断根拠をたどる

課題の「作業の引き継ぎ」から「成果物の関連図」を開きます。中心の選択欄から、文書の章、成果物名と版、コミット、試験を選びます。たとえば再送処理の変更を確認したい場合は、該当する版を中心にします。

- 左の「起点・根拠」を選ぶと、実装に使った章や判断、直前の引き継ぎを確認できます。訂正済みの判断から訂正先もたどれます。
- 右の「影響先」から同じ版で行った試験を確認します。別の課題で同じ成果物と版を参照していれば、その課題の引き継ぎも同じ図に現れます。同じ名称でも版が違えば別々に表示します。版にコミットを指定するときは完全なハッシュを使用してください。
- 「もう1段たどる」と「続きを表示」で周辺を開きます。関連が作られた日付と相手の種類で絞り込みます。日付は端末の現地時間で両端の日を含みます。「一覧で表示」でも同じ関係を古い順で追えます。「一つ戻る」で選択・絞り込み・表示位置を戻します。
- 課題や判断の原本は別タブに開きます。作業スレッドはリンクをコピーできます。会話本文は読みません。プロジェクト内の閲覧権限が必要です。公開ページには表示しません。

この図は記録された関係を示します。実際の依存関係がすべて自動的に検出されるわけではありません。引き継ぎで報告された試験と、独立した受入れ結果は区別してください。記録数が多いときは一部のみを表示します。目的の課題から開き直すと、その課題の引き継ぎを優先します。

### Browse the artifact map

Choose **Work handoffs → Artifact map**. Pick a version in **Focus**. Follow an incoming arrow to a decision or an outgoing arrow to a test. Use **Expand one level** to see more context. **List** shows the same directed links in chronological order. Filter by the linked item’s kind or the local date of the relationship. **Back one step** restores your selection, filters and position. Issue and decision links open a separate tab.

An artifact is shared across issues only when both its name and version match. Use full commit hashes. A reported test is not independent acceptance. The map shows recorded relationships within the current project and excludes private drafts and restricted items.