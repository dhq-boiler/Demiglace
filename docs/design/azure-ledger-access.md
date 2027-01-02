# #52　制御端末が切れても残る台帳の配置案

**設計とオフライン検査まで。実配備・窓口の公開・権限付与・起動は保留。** 既存の東日本の試験環境、主監視・予備監視・回収の3つの Automation ジョブを使う案。実際の外部公開には別途判断が必要になる。

## どこに何を置くか

| 経路 | 入口で確かめること | 失敗した場合 |
| --- | --- | --- |
| 起動担当 → 窓口 | 専用のアプリ権限で当該試行の受付だけ。制御端末の切断後に再発行しない | 受付の記録を確認できなければ開始しない |
| 3ジョブ → 窓口 | HTTPS 443。専用の Microsoft Entra ID によるアプリ認証と、試行・担当・ジョブの一致 | 別担当への代行や共有鍵への切り替えを認めない |
| 窓口 → 台帳 | App Service の VNet 統合から Table 専用の Private Endpoint へ。窓口のシステム割り当て ID だけがアクセス | 名前解決・認証・世代の照合に失敗したら更新を止める |
| ゲスト → 録画保管 | 既存の配布物・録画用アカウントに限定。台帳への経路もアプリ権限も与えない | 録画を未確認のまま回収を優先する |

[Automation のクラウドジョブには Private Endpoint への接続制約がある](https://learn.microsoft.com/en-us/azure/automation/how-to/private-link-security)。このため、認証を必須とした App Service の API だけを公開候補にする。Automation アカウントの公開設定は変えず、Private Link を使うジョブや公開 Webhook を前提にしない。**窓口も閉域にする場合**は、独立したネットワーク内の [Hybrid Runbook Worker](https://learn.microsoft.com/en-us/azure/automation/automation-hrw-run-runbooks) などへ実行場所を移し、監視自身の障害・管理・固定費を再評価する。今回の案を流用して自動的に切り替えない。

台帳・窓口・プラン・専用 VNet・接続先 NIC・プライベート DNS は保護対象の `control` に置く。試行用の `dg-…` と `dg-net-…` を消してもこれらは残る。30分の回収に含める一時資源と、別途撤去・精算する制御資源を区別する。ゲスト側のネットワークには接続しない。窓口の [送信用サブネット](https://learn.microsoft.com/en-us/azure/app-service/overview-vnet-integration)と接続先用サブネットを分離する。通常の `<account>.table.core.windows.net` を引き、[Table 用の DNS ゾーン](https://learn.microsoft.com/en-us/azure/storage/common/storage-private-endpoints)と接続先の NIC が同じ非公開 IPv4 を指すことを照合する。Storage の公開通信・共有キー・匿名アクセスを無効にする。窓口の [SCM サイト](https://learn.microsoft.com/en-us/azure/app-service/overview-access-restrictions)も既定拒否。代替ホスト・除外パス・基本認証・クライアント秘密の利用を認めない。

## 最小権限の境界

[従来の68操作](azure-isolation.md#配置と権限)を維持する。別途、基盤の準備時に試行専用テーブルに初期行を1つだけ作り、準備権限を外す。窓口のカスタムロールを [そのテーブルだけに割り当てる](https://learn.microsoft.com/en-us/azure/storage/tables/assign-azure-role-data-access)。実行時の追加権限は [エンティティの読取と更新](https://learn.microsoft.com/en-us/rest/api/storageservices/authorize-with-azure-active-directory)の2操作だけ。作成、追加、包括的な書込、削除、鍵取得、権限変更を与えない。テーブルの RBAC は行の中身や条件付き更新を強制しない。以下の判断は窓口の責務になる。

| 担当 | 許可する操作 | 条件 | 拒否する例 |
| --- | --- | --- | --- |
| 起動担当 | 受付 | 未受付・第1世代・期限内 | 二重受付、交代、削除 |
| 主監視 | 状態照会、更新、受領記録、回収依頼 | 第1世代の有効期間内。受付前は固定の確認項目の照会だけ | 期限ちょうど以降の更新、送信 |
| 予備監視 | 状態照会、交代。交代後は監視操作 | 第1世代失効後に1回だけ第2世代へ | 早い交代、2回目の交代、主監視の依頼の流用 |
| 回収担当 | 状態照会、送信予約、送信結果照合、残存照会 | 現在の回収担当が当該操作だけを扱う | 依頼の自作、再送、任意の資源指定 |
| その他 | なし | ゲスト、録画収集、ネットワーク準備、拡張準備にも付与しない | 全操作 |

窓口で [発行元・宛先・許可するアプリと主体](https://learn.microsoft.com/en-us/azure/app-service/configure-authentication-provider-aad) を固定し、署名、有効期間、テナント、アプリ専用トークン、クライアント ID、主体 ID と [割り当てたアプリロール](https://learn.microsoft.com/en-us/entra/identity/managed-identities-azure-resources/assign-app-role-managed-identity-azure-cli) の組を照合する。ユーザー委任・グループ経由・未割当・別アプリの組み合わせを拒否する。マネージド ID のトークンはキャッシュされ得る。権限取消の即時反映に依存せず、窓口の試行許可と世代を毎回検査する。ジョブ ID はトークン自体から証明できない。同じ ID で別のジョブを起動できないよう、稼働数、起動権、Runbook の変更権と承認済みの版を別に確認する。

### 手元から台帳を直接読まずに確認する

窓口は自分の ID で専用テーブルを全件確認する。受付前に主監視が `state` を呼ぶと、窓口はこの試行の事前検査に必要な固定項目だけを返す。任意の表名、行、検索式、転送先を要求に含めることはできない。主監視はこの資料を管理者限定のジョブ出力として扱う。汎用のログや課題に掲載しない。資料の `table.summary` に記録された読取主体、受け手、ジョブ ID と検査用の項目区分を、独立した計画とジョブの記録から照合する。照会で試行は始まらず、有効期間も延長しない。資料の受け渡し自体は未実装で、許可された経路で取得できない場合は保留する。

## 競合と応答消失

1. 試行・版・期限・3つのジョブを固定し、監視の世代、回収担当の識別子、登録連番、受領、送信予定と9対象の結果、2回の空確認を1エンティティで扱う。録画・証明書・生ログを入れない。[1つのバイナリ値の上限](https://learn.microsoft.com/en-us/rest/api/storageservices/understanding-the-table-service-data-model)内に収め、最大状態が収まらなければ試行を始めない。
2. 窓口が時刻を判定し、読んだときの [ETag を If-Match に指定](https://learn.microsoft.com/en-us/rest/api/storageservices/update-entity2)して更新する。`*`、無条件更新、Upsert は禁止。競合・応答消失時は再読込し、同じ試行の現状態から判断し直す。古い要求に新しい ETag だけを付けて再実行しない。
3. 未送信の依頼は交代時に取り消す。削除の送信権を条件付き更新で1件だけ確定した時点からは送信の可能性ありとして扱い、交代後も再発行しない。応答を受け取れず送信に至らなかった場合も自動再送しない。確定は履歴と対象の個体・所有者・残存一覧の一致が条件。期限は延長しない。30分以降も回収を継続し遅延を記録する。
4. **Azure の削除と Table の更新は一体にできない。** [ローカルの排他試験](azure-ledger.md#送信後に要求が遅れた場合)だけでは実機の二重操作防止を証明できない。回収担当には既存の ARM 削除権があるため、窓口を通らない直接の操作も RBAC だけでは防げない。試行専用の名前を再利用しないこと、排他的な送信経路、実際の結果照会と未送信のまま残った予約の扱いを実機前の確認事項に残す。

## 検査観点

| ID | 一致に必要な条件 | 保留する例 |
| --- | --- | --- |
| G1 | 元の隔離資料、同一の試行・版・東日本・保護領域・初期行 | 別試行、録画先との混同、空や複数行、準備権限の残存 |
| G2 | 既存68操作と窓口の2操作、4担当のアプリ権限 | 欠落、継承、兼任、余分な割当、全表・全アカウントへの拡大 |
| G3 | 認証必須の窓口、閉域の Table、接続と名前解決の一致 | 未認証経路、Blob 用の接続、公開経路、別 VNet・別 IP |
| G4 | 担当・世代・有効期限・版の一致、送信予定の引き継ぎ | 境界前後の取り違え、競合、古い担当からの遅延送信、再送 |
| G5 | 取得範囲・時刻・ファイルの一致、識別子を表示しない | ページ不足、異なる版、旧資料だけでの判定、破損・情報混入 |


## 手元で試す

Python 3.11 以降。リポジトリ直下の PowerShell で、[架空の入力例](../../ops/dg52_ledger_access_sample.py)を新しいフォルダーに作り、[照合コマンド](../../ops/dg52_ledger_access.py)で読む。標準ライブラリのみを使う。実行用のテンプレートや認証情報は生成しない。

```powershell
$dir = Join-Path 'artifacts' ('dg52-access-' + [guid]::NewGuid().ToString('N'))
python -B -X utf8 ops/dg52_ledger_access_sample.py $dir
if ($LASTEXITCODE) { throw 'Sample creation stopped' }
$p = Join-Path $dir 'plan.json'
$s = Join-Path $dir 'snapshot.json'
python -B -X utf8 ops/dg52_ledger_access.py --sample $p (Get-FileHash $p).Hash.ToLowerInvariant() $s (Get-FileHash $s).Hash.ToLowerInvariant()
if ($LASTEXITCODE) { throw 'Check stopped' }
python -B -X utf8 ops/dg52_ledger_access_test.py -v
```

合成例の期待値は `MATCH DG52 LEDGER SYNTHETIC | 68 base + 2 table operations | NO LAUNCH | LIVE UNVERIFIED`。68 と 2 は権限の組の数で、アプリロールの数や API の実行回数は含めない。[担当別の判定モデル](../../ops/dg52_ledger_policy.py)を[合成試験](../../ops/dg52_ledger_access_test.py)で既存の SQLite 台帳に照らす。トークンの署名検証・ネットワーク疎通・実際の Table の条件付き書き込みを実行するものではない。

## 将来の読取資料で照合する

この段階では接続しない。読み取りが別途許可された場合に、機密を取り除いた資料を以下の形に整える。取得に追加の権限が必要なら、付与せず保留する。入力には本人情報、鍵、接続文字列、トークン、Cookie、ダウンロード URL、録画、ログ本文を入れない。内部の識別子を含むため、入力とハッシュは公開・コミットしない。

| ファイルと区分 | 何を用意するか |
| --- | --- |
| 計画 `dg52-access-plan-v1` の `isolation` | [ARM 照合付きの計画](azure-isolation.md#azure-の応答と照合する)。`source=readback`。ここで列挙する制御資源は3つの Automation アカウントだけ。追加する制御資源は次の区分から導出する |
| 計画の `ledger` | 録画と異なる専用 Storage 名、専用サイト名と承認した標準ホスト名、サイトのシステム割り当て ID のオブジェクト ID、窓口アプリのクライアント ID とサービスプリンシパル ID、4担当のクライアント ID とアプリロール ID、レビュー済みアプリ配布物の SHA-256 を独立に固定。合成用の値を流用しない |
| 読取資料 `dg52-access-snapshot-v1` の `isolation` | 同じ取得期間での ARM 付き実測。保護一覧に追加7資源、登録プロバイダーに Microsoft.Web、ロール資料に窓口の割り当てと定義を**含めて**渡す。窓口の `assignableScopes` は control、割り当ての `scope` はテーブル。窓口の `condition` は元資料を確認したうえで無条件のときだけ明示的な null とする。未取得なら埋めない |
| 読取資料の `ledger.directory` | テナント・アプリ・サービスプリンシパル、割り当て必須設定、アプリロール定義、当該アプリへの全割り当て、4担当の有効状態とオブジェクト ID・クライアント ID の対応を残す。3つの一覧を全ページ取得して `value` と終端の `nextLink: null` に整理する |
| `gateway` と `jobs` | サイト、認証設定、SCM 制限、配備版、アプリが実際に使用する許可表、稼働中の各ジョブの接続先と認証方式。主・予備・回収にはそれぞれ Automation のシステム割り当て ID、起動担当には専用のアプリ主体を想定。許可リストの順序は問わず、主体とクライアントとロールとジョブの対応を確認する |
| `storage` と `network` | Storage の設定と接続承認、専用 VNet、サブネット、接続先、NIC、DNS のレコードとリンク、窓口からの名前解決と TLS の観測値。設計値は専用 VNet が 10.52.0.0/24、窓口が 10.52.0.0/26、接続先が 10.52.0.64/27、Table の IP が 10.52.0.68。現地で重複・不一致があれば設計に戻る |
| `table` | テーブル名は `dg52` と当該試行のハイフンなし GUID。全行を確認した結果と継続キー2つ、当該試行の PartitionKey、RowKey が `state` の1行、ETag、取得時刻、正規化した受付前の状態。版は既存の `kit` の正規化 JSON の SHA-256。試行、起点、期限、3ジョブの受領、監視の生存時刻を別資料と突き合わせる |
| `coverage` と `blockers` | 項目ごとに対象範囲の調査完了を記録する。調査済みの意味は「問題がない」とは異なる。継承、委任、別の書込者、残った準備権限、未照合の経路などがあれば `blockers` に固定の分類名を入れる。未確認を true で補わない |

入力例は正規化後のキー構成を確認するためだけに使う。実データの不足箇所を合成例や設計値で補うと照合にならない。取得資料の `isolation` と `ledger` の両方に `source=readback` と計画**ファイル全体**の SHA-256 を `planDigest` として記録する。従来の検査に渡す前に、追加権限と保護対象の差分だけをメモリ上で照合・分離する。元ファイルは変更しない。

読み取り開始から検査まで15分以内、主・予備の最終生存時刻から検査まで各60秒**未満**。旧形式と同じ時刻の資料でも、交代可能になる60秒ちょうどから台帳の開始前確認を保留する。時刻は UTC の秒単位。全資料が同じ試行と取得期間に属し、期限まで残り30秒を超えることが必要。手で整理して期限が過ぎた場合も時計や `source` を書き換えない。

```powershell
$p = Read-Host '承認した計画ファイルのローカルパス'
$s = Read-Host '取得資料のローカルパス'
$ph = Read-Host '事前に固定した計画の SHA-256（小文字）'
$sh = Read-Host '取得時に控えた資料の SHA-256（小文字）'
python -B -X utf8 ops/dg52_ledger_access.py --readback $p $ph $s $sh
```

- `MATCH … READBACK`（終了コード0）は資料の一致。ハッシュだけでは作成者、取得漏れ、実際の実行権限や将来の動作を証明できない。
- `HOLD`（終了コード2）は資料の不一致・不足。権限なら `table-scope`・`table-permissions`・`condition-unchecked`、通信なら `gateway`・`network`・`storage`、時刻なら `lease`・`capture-time` の元資料を確認する。その他の異常終了を含めて起動しない。

## 実機の前に残る判断

- 窓口の公開可否、認証失効、認証前の大量アクセスや利用料、App Service と専用接続の固定費を見直す。過去の VM 試算はこの構成の承認に使えない。
- 監視用の3アカウント枠、Runbook の版と起動元、起動担当の認証、窓口と台帳の実装、時刻同期、通信と権限の実効性、回収経路の排他を検証する。
- 今回の検査時点では一時ネットワークを作成済みで、VM の受付はまだ。受付前の切断で準備済みのネットワークが残らないよう、準備段階からの独立回収を別途確認する。ジョブ・台帳・窓口を同時に失う場合や、監視停止中の通知・復旧も未実証。
