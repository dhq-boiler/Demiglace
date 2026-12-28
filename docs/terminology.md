# デミグラスの専門用語

画面、通知、帳票、監査イベントの表示名、新規の要件適合チェック報告では、[IPAの試験要綱・シラバス](https://www.ipa.go.jp/shiken/syllabus/gaiyou.html) に掲載された基本情報技術者試験シラバス Ver.1.9.2 を基準にする。併記された同義語は先頭の語を優先する。試験区分によって表記が違う場合や、デミグラス独自の機能には下表の採用語を使う。過去の記録を検索するときは別表記も参照する。

## 開発とテスト

| 採用語 | 使う場面・旧表記 |
| --- | --- |
| 回帰テスト | 変更が既存機能に影響していないか確かめる。リグレッションテスト、回帰試験、回帰検証、退行テストも同じ意味で使われる。 |
| テストケース | 入力、実行条件、期待結果などの組。承認した再現手順を保存する操作は「回帰テスト用に固定」。 |
| ユニットテスト | 個々のプログラム単位を確認する。旧表示は「単体」。 |
| 統合テスト | 複数の構成要素を組み合わせて確認する。旧表示は「結合」。 |
| システム検証テスト | システム全体が要求を満たすか確認する。旧表示は「システム」。 |
| 受入れ基準 | 要件の審議で合否の条件を定める。これに基づくテストは「受入れテスト」。 |
| テスト計画 | 対象、手順、判定方法などを定める。「試行」は一回ごとの実行を数えるときに使う。 |

出典は[ユニットと統合](https://www.ipa.go.jp/shiken/syllabus/dbu78f0000005ve1-att/syllabus_fe_ver1_9_2.pdf#page=59)、[システム検証と回帰テスト](https://www.ipa.go.jp/shiken/syllabus/dbu78f0000005ve1-att/syllabus_fe_ver1_9_2.pdf#page=60)、[受入れ](https://www.ipa.go.jp/shiken/syllabus/dbu78f0000005ve1-att/syllabus_fe_ver1_9_2.pdf#page=61)。

憲法の残りの区分は「ユーザビリティテスト」「アクセシビリティテスト」「性能テスト」「セキュリティテスト」「実機テスト」。この9区分はデミグラスの分類。実機は対象端末を使うという製品固有の条件を表す。

## 操作と環境

| 採用語 | 表記の基準 |
| --- | --- |
| サーバ、ブラウザ | [Webの構成](https://www.ipa.go.jp/shiken/syllabus/dbu78f0000005ve1-att/syllabus_fe_ver1_9_2.pdf#page=22) |
| フォルダ | [ファイル管理](https://www.ipa.go.jp/shiken/syllabus/dbu78f0000005ve1-att/syllabus_fe_ver1_9_2.pdf#page=26) |
| インタフェース、ユーザビリティ、アクセシビリティ | [ユーザーインタフェース](https://www.ipa.go.jp/shiken/syllabus/dbu78f0000005ve1-att/syllabus_fe_ver1_9_2.pdf#page=30) |
| 利用者、ログイン | [利用者認証](https://www.ipa.go.jp/shiken/syllabus/dbu78f0000005ve1-att/syllabus_fe_ver1_9_2.pdf#page=46)。製品では識別に使う「ログイン名」とプロジェクト内の「表示名」を区別する。Windowsの操作には「ログオン」を使う。 |

## 適用範囲

- 課題、憲法、コメントの原文、過去の報告、証拠、外部由来のログは書き換えない。旧報告を読み取るための文字列とAPIの識別子も維持する。
- クラウド実証の費用枠「試験予算」と、統計の「回帰」は意味が異なるため維持する。一般の文章や借用語から一律に長音符を削らない。
- 定型文の変更時は `python -X utf8 ops/terminology_test.py` を実行する。隔離したDockerとChromeでの確認には `python -X utf8 ops/issue_agents_test.py --charter --terms` を使う。
