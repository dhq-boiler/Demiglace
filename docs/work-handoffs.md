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
