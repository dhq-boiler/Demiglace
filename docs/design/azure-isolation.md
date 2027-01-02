# #52　Azure の試験専用権限と隔離を照合する

**利用段階は設計とローカル検査まで。** この手順で Azure への接続、権限付与、リソース作成、価格登録は発生しない。結果の `NO LAUNCH` は常に残る。実機の起動許可も実機試験の合格も出さない。

| 目的 | 読む箇所 |
| --- | --- |
| いま試せることを確認する | [合成データで試す](#合成データで試す) |
| 必要な担当・配置をレビューする | [配置と権限](#配置と権限) ／ [通信と録画](#通信と録画) |
| 実機に進めない理由を確認する | [実行前に解決すること](#実行前に解決すること) |
| 将来、別途承認された読み取り結果を調べる | [読み取り結果を用意する](#読み取り結果を用意する) ／ [照合と保留](#照合と保留) |
| Azure の応答で権限と通信先を突き合わせる | [Azure の応答と照合する](#azure-の応答と照合する) |
| 制御役・主監視の停止を再現する | [Windows での通し試験](azure-rehearsal.md) |
| 制御 PC の切断と旧担当の要求を検査する | [監視と回収の共有台帳](azure-ledger.md) |
| Azure 側の台帳と更新権限を照合する | [共有台帳の配置案とオフライン検査](azure-ledger-access.md) |
| 1回の対話サインインと応答消失を調べる | [通常版 Windows の準備と録画転送](azure-windows.md) |

## 合成データで試す

Python 3.11 以降の標準ライブラリだけを使う。リポジトリのルートで実行する。新しい出力先を指定し、実データと混ぜない。

```powershell
$dir = Join-Path 'artifacts' ('dg52-example-' + [guid]::NewGuid().ToString('N'))
python -B -X utf8 ops/azure_isolation_sample.py $dir
if ($LASTEXITCODE) { throw 'Sample creation failed' }
$plan = Join-Path $dir 'plan.json'
$snapshot = Join-Path $dir 'snapshot.json'
$p = (Get-FileHash -LiteralPath $plan -Algorithm SHA256).Hash.ToLowerInvariant()
$s = (Get-FileHash -LiteralPath $snapshot -Algorithm SHA256).Hash.ToLowerInvariant()
python -B -X utf8 ops/azure_isolation.py --sample $plan $p $snapshot $s
python -B -X utf8 ops/azure_isolation_test.py -v
```

期待値は `MATCH DG52 ISOLATION SYNTHETIC | 68 scoped operations | NO LAUNCH | LIVE UNVERIFIED`。68 は担当・対象範囲・管理操作かデータ操作か・操作名の組の数。実際のロール数や申請回数を意味しない。[例の作成](../../ops/azure_isolation_sample.py)と[検査](../../ops/azure_isolation.py)は別コマンド。検査は不足分を例から補完しない。

## 配置と権限

対象は専用サブスクリプション `demiglace-trial`、用途タグ `dg-purpose=dg52-synthetic-only`。東日本の [Standard_D2as_v7](https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/general-purpose/dasv7-series) と Windows Server 2025 Datacenter 通常版を想定する。AWS 先行試験は Windows Server 2022。Windows の起動、デスクトップ、録画は Azure で別途実証が必要。

次の一致を調べる時点は**一時ネットワークを準備し、VM の作成要求をまだ送っていないとき**。新設直後の空のサブスクリプションでは、未配備の項目で保留する。読み取りで報告された値だけを扱う。以下のロール案は未適用で、詳細は[操作の許可リスト](../../ops/azure_isolation_policy.py)にまとめた。

| 領域 | 許すもの | 回収時の扱い |
| --- | --- | --- |
| `dg-{試行ID}` | 照合時は空。試行中は VM、OS ディスク、NIC | 自試行の所有・作成結果を確認して個別に回収する |
| `dg-net-{試行ID}` | 専用 VNet、サブネット、NSG、サービスエンドポイントポリシー | 作業資源、依存と関連付けを照合した後に回収する |
| `control` | 事前に特定した監視・制御資源、試行専用のゲスト ID | 回収担当に削除を許可しない |
| `archive` | 許可済みストレージと試行ごとの配布用・録画用コンテナ | 回収担当に閲覧・削除を許可しない |

名前内の試行 ID はハイフンなしの小文字32桁。既存の別用途グループと名前が重なる場合は中止する。[グループの削除権限](https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/delete-resource-group)だけで内部の資源も削除できる。対象グループ、試行、所有者、資源 ID、依存、保護領域を照合し、空になってからグループを片付ける。未承認の資源や削除ロックがあれば停止する。グループの削除権限がある限り、空であることを強制する責務は回収処理側にも残る。

### VM 作成前の7つの担当を分ける

[拡張の準備担当](azure-windows.md#準備から録画までの順序)は VM 作成後だけの別担当とする。作成前の事前検査で拡張権限や追加の割り当てが見つかったら保留する。以下の68組は準備担当の一時権限を含まない。

全員のプリンシパル ID を分ける。管理者が用意する計画には、表示名と別に担当ごとのオブジェクト ID を固定する。担当間の暗黙の兼任は受け付けない。

| 計画内の担当 | この時点で許す操作 | 排除する例 |
| --- | --- | --- |
| `networkSetup` | 0。準備用の権限は解除済み | 検査後の NSG や宛先の書き換え |
| `launcher` | 11。作業用 VM・ディスク・NIC の読み書き、NIC とサブネットへの参加、指定ゲスト ID の割り当て | 別 ID の割り当て、Run Command、拡張の書き込み、ディスクの持ち出し、権限付与 |
| `primary` と `standby` | 各15。作業・基盤の一覧と個別参照、非同期操作と履歴の参照 | 削除、作成、録画の閲覧、鍵の取得 |
| `reaper` | 24。監視と同じ参照に加え、一時領域での削除のみ | 証跡用・監視用グループへの削除権、別試行の削除権 |
| `guest` | 2。配布コンテナの読取と当該試行の空の結果コンテナへの新規 Blob 作成 | 既存録画の読取・上書き・削除、別試行の配布物 |
| `collector` | 1。本人が当該結果コンテナの Blob を読む | 変更・削除、他試行の閲覧 |

コンテナは事前に基盤側で準備する。Windows の拡張準備役にコンテナの作成権限は渡さない。主・予備・回収の 3 担当が参照する [Activity Log](https://learn.microsoft.com/en-us/azure/role-based-access-control/permissions/monitor) と [Compute の非同期操作](https://learn.microsoft.com/en-us/azure/role-based-access-control/permissions/compute)、[Network の非同期操作](https://learn.microsoft.com/en-us/azure/role-based-access-control/permissions/networking) は専用サブスクリプション全体に及び得る。別用途が混在する環境を選ばない。

ロールの名前は判定材料にしない。各担当の直接割り当てを管理操作とデータ操作に分け、対象範囲ごとに過不足・重複を検査する。[NotActions は別のロールで付与した権限を拒否できない](https://learn.microsoft.com/en-us/azure/role-based-access-control/role-definitions)。ワイルドカード・差し引き指定・条件付きの割り当て・委任・グループ経由は今回の比較範囲外のため保留とする。ゲスト用の [ID の割り当て](https://learn.microsoft.com/en-us/azure/role-based-access-control/permissions/identity) はその ID 単体に絞る。

**実際の削除は1か所に集める設計案。** 主と予備はそれぞれ端末やゲストから独立して監視し、回収担当は試行・世代・現担当・操作 ID の照合に成功した依頼だけを受け付ける。移管時は旧世代からの依頼を無効化し、実行中の操作を照会してから続ける。最初の一時資源の要求前に決めた30分の期限は延ばさない。所有不明、未確定の作成・削除、資源の再出現時には空確認をやり直す。権限変更の反映待ちを排他制御に使わない。この設計の実配置や端末断への耐性は未検証。

## 通信と録画

- VM は専用プライベートサブネットに置く。公開 IP、負荷分散、ピアリング、NAT、既定の外向きアクセス、RDP の受信を許さない。カスタム NSG 規則は受信拒否、送信は東日本の Storage への TCP 443 を許可してから残りを拒否する。サービスタグだけでは同じ地域の他アカウントにも届くため、[サービスエンドポイントポリシー](https://learn.microsoft.com/en-us/azure/virtual-network/virtual-network-service-endpoint-policies-overview)でも自試行の保管先1件に絞る。
- [Storage ファイアウォール](https://learn.microsoft.com/en-us/azure/storage/common/storage-network-security)は公開エンドポイントを有効にしたうえで既定拒否とする。例外は専用サブネットと、承認済みの外部回収端末のグローバル IPv4 1個。任意のアドレスや信頼済みサービス全体を許可しない。[同一リージョンの Azure 内接続に IP 規則を使えない](https://learn.microsoft.com/en-us/azure/storage/common/storage-network-security-limitations)点に注意する。外部端末の送信元を固定できなければ保留。
- [Shared Key を無効化](https://learn.microsoft.com/en-us/azure/storage/common/shared-key-authorization-prevent)し、匿名公開とアカウント鍵の取り出しを許可しない。ユーザー委任 SAS は別経路なので、未確認の委任、既存の許可、ローカルユーザーも保留とする。マネージド ID の権限は VM 内のプロセスごとに分けられたとはみなさない。
- [Put Blob の新規作成](https://learn.microsoft.com/en-us/rest/api/storageservices/put-blob) に必要な `blobs/add/action` を試行ごとの空の結果コンテナに限定する。Block Blob に対する単発転送と `If-None-Match: *` を前提にする。既存の Append Blob は置かない。[Put Block List](https://learn.microsoft.com/en-us/rest/api/storageservices/put-block-list) に必要な `blobs/write` をゲストに付けない。単発転送の上限を超える場合は設計を見直す。転送回数やファイル名・内容はこのロールだけでは保証できない。
- 配布物・シンボル・手順を別に照合し、保存例外と合成 WPF だけを記録する。端末で受領票、ハッシュ、動画の全フレームを再確認するまで録画の検証を完了扱いにしない。手元回収後24時間、遅延時7日・30日は費用の試算条件。この検査で自動削除は行わない。

[WireServer の通信](https://learn.microsoft.com/en-us/azure/virtual-network/what-is-ip-address-168-63-129-16) には NSG の適用外になるものがある。[既定の外向きアクセスを無効にした場合](https://learn.microsoft.com/en-us/azure/virtual-network/ip-services/default-outbound-access) の Windows ライセンス認証、証明書検証、[拡張機能の配布](https://learn.microsoft.com/en-us/azure/virtual-machines/extensions/features-windows)、OS 内のファイアウォール、VM Agent、DNS と ID 取得は別途検証が必要。起動担当には拡張機能の書き込みを含めていない。初期化・一度限りの対話サインインをこの構成で実行できるかは未確認。通信や権限を自動で広げない。

## 実行前に解決すること

**起動は保留中。** 合成例の一致は、下記の依存がそろったことを示さない。確認できないものはそのまま未確認とし、運用時の許可や費用に読み替えない。

| 対象 | 現在の構成で不足する点 | 実機前の確認 |
| --- | --- | --- |
| Windows の初期化 | [Windows のカスタムデータ](https://learn.microsoft.com/en-us/azure/virtual-machines/custom-data)はファイルとして配置される。[初回ログオンのコマンド](https://learn.microsoft.com/en-us/windows-hardware/customize/desktop/unattend/microsoft-windows-shell-setup-firstlogoncommands)はサインインが前提 | [別担当の拡張処理](azure-windows.md)を想定。拡張の配布、失効確認、拡張終了後の再起動、標準ユーザーだけの初回起動と解除は実機未確認。起動担当に拡張操作を追加しない |
| Windows の通信 | [VM Agent の基盤通信](https://learn.microsoft.com/en-us/azure/virtual-machines/extensions/features-windows)と[ライセンス認証](https://learn.microsoft.com/en-us/troubleshoot/azure/virtual-machines/windows/troubleshoot-activation-problems)では宛先が異なる。現案の Storage 向け TCP 443 からは公開 Azure の KMS 向け TCP 1688 の到達性を確認できない | ライセンス認証、証明書の検証と配布経路を別々に確認する。既定のインターネット接続を復活させない |
| 3担当の稼働 | 本案では主・予備・回収に別々の Automation アカウントとシステム割り当て ID を使う。[契約ごとの地域上限](https://learn.microsoft.com/en-us/azure/automation/automation-subscription-limits-faq)が3未満ならこの配置を使えない | 東日本で使える実際の上限と稼働状態を確認する。VM 系列の割当やプランの表示名から推定しない。1人の ID に削除と監視を集約しない |
| 監視の引き継ぎ | 68操作には共有台帳の更新権限がない。[Automation のクラウドジョブ](https://learn.microsoft.com/en-us/azure/automation/how-to/private-link-security)から閉域の台帳を直接利用できる前提にはできない | [窓口だけに読取・更新を許す案](azure-ledger-access.md)は別の検査で扱う。公開可否、実際の権限・通信、[世代交代と再照会](azure-ledger.md)の実機確認は保留 |
| 費用と復旧 | 独立した削除ジョブを待機させる間も実行分数が増える。既存の2ジョブの試算には含まれていない | 3ジョブ案では1件ごとの待機時間も見込む。制御用の保存、初期化、認証用の通信、準備と撤去の実費も別に見直す。VM と一時ネットワーク回収の期限は30分のまま |

## 読み取り結果を用意する

将来、読み取りが別途認められた場合の入力仕様。**いま使うのは上の合成例だけ**。検査ツールは認証・収集を行わない。実データはアクセスを絞ったローカルの別フォルダーに置き、リポジトリ、チャット、チケットに転記しない。Bearer トークン、SAS、鍵、メール、ログ本文、映像を入力に含めない。

1. 読み取りの前に本人が対象を確認し、UTF-8 の `plan.json` を固定する。例と同じキー構成で `source=readback`。テナント、専用サブスクリプション、試行、7担当のオブジェクト ID は相互に異なる小文字の GUID を指定する。予定のストレージ名、回収元のグローバル IPv4、SKU の family 値（小文字）、照合済みの3ハッシュ、保護する制御資源の完全な ID も記録する。制御資源は専用の Automation、ユーザー割り当て ID、Storage に限定し、ゲスト ID は自動で別枠に加える。
2. 計画ファイル自体の SHA-256 を別に控える。例の合成用 ID・アドレス・アカウント名・仮のハッシュは読み取り結果の照合モードで拒否される。実際の読み取り結果から期待値を逆算しない。
3. 許可された読み取り結果を **新しい** `snapshot.json` に整理する。例の `source` を `readback` にし、`planDigest` に独立保管した計画の SHA-256 を小文字64桁で入れる。時刻は UTC 秒単位の `YYYY-MM-DDTHH:mm:ssZ`。開始・終了時刻と7区分の取得時刻を記載する。合成例の値や不足項目の推測で埋めない。
4. 各区分には同じ対象3 ID、全ページを取得できたか、取得ページ数、未処理の続き、取得エラーの有無、取得時刻、値を記録する。全件取得の確証がなければ `complete=false` にする。取得エラーは固定の分類のみ、未取得の続きは `"unread"` とする。URL やトークンは保存しない。
5. 読み取り終了時点でスナップショットの SHA-256 を別に保管する。計画とスナップショットは BOM・空白・改行を含む元のバイト列で照合する。ダイジェストは保管後の取り違え・改変の検知に使う。作成者の本人性、入力の真正性や観測の完全性は、独立に確認する必要がある。

### 取得元と入力の対応

`sections` 配下の各 `value` は以下の抜粋。ID・列挙値の表記、リストの並びは[照合モデル](../../ops/azure_isolation_policy.py)に合わせる。余分な項目を消して一致させず、不明な項目は保留する。管理操作とデータ操作は区別する。

| 区分 | 照合するもの |
| --- | --- |
| `subscription` | 専用名、用途タグ、状態、クラウド、対象地域、必要なプロバイダー5つの登録状態を列挙。登録操作は行わない |
| `compute` | SKU、系列、地域と通常枠の2上限と使用量、提供制限、x64・V2・NVMe・Trusted Launch、数値版と latest、廃止予定、必要な OS 容量。従量課金、追加ディスクなし、P10 128 GiB に収まる候補のみ |
| `inventory` | 全グループ・各一覧・個別照会、空の作業用グループ、基盤3資源、保管先と監視資源、試行の所有とゲスト ID の対応。未知の依存・他用途・想定外の資源は保留 |
| `authorization` | 下記の権限調査、全該当割り当てと対応する定義。継承元の確認やメンバー展開ができない場合も保留 |
| `network` | VNet、サブネット、NSG の関連とカスタム規則、経路、関連付け、接続先ポリシーの許可対象。受信、送信の順に優先順位の昇順で記録 |
| `storage` | アカウントのアクセス設定・ファイアウォールとコンテナ2つ。配布物を独立照合し、結果領域の既存 Blob・未コミットブロックも調べる |
| `monitors` | 監視台帳の現担当と世代、同じ試行の主・予備の生存時刻、唯一の回収担当、旧担当の排除と未処理操作。実際の台帳がなければ保留 |

### 権限の調査

[ロール割り当て](https://learn.microsoft.com/en-us/azure/role-based-access-control/role-assignments-list-rest)は `atScope()` だけでは下位の個別付与を網羅できない。親・対象・子スコープ、グループ経由、委任、昇格可能な割り当て、[Deny Assignments](https://learn.microsoft.com/en-us/azure/role-based-access-control/deny-assignments)、[継承したロック](https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/lock-resources)、ポリシー、他の書き込み主体、実効ネットワーク規則と Blob への別経路を確認する。各調査が完了した項目だけ `coverage` を真にし、矛盾や未承認の権限は `blockers` に固定分類で入れる。全て空でも、実環境での操作の成功や過去の未アクセスを証明するものではない。

権限データは合成例の `assignments` と `definitions`、または [ARM の割り当て](https://learn.microsoft.com/en-us/rest/api/authorization/role-assignments/list-for-subscription?view=rest-authorization-2022-04-01) と [ロール定義](https://learn.microsoft.com/en-us/rest/api/authorization/role-definitions/list?view=rest-authorization-2022-04-01) の一方を使う。ARM 形式では `coverage` と `blockers` を維持し、`roleAssignments` と `roleDefinitions` にそれぞれ全ページをまとめた `{"value":[…],"nextLink":null}` を置く。対象者に関係する全行を残す。

- 行の共通項目は `id`、`name`、`type`、`properties`。割り当ては `scope`、`principalId`、`principalType`、`roleDefinitionId`、条件・委任の有無を使う。
- 正規化するときは、割り当ての `name` を小文字の GUID のまま `assignmentId` に残す。[割り当て名はテナント内で一意](https://learn.microsoft.com/en-us/azure/role-based-access-control/role-assignments)。担当や対象範囲が異なっても同じ ID が複数行にあれば保留する。ID が欠けた資料には番号を振り直さず、元資料を確認する。
- 定義はカスタムロールの `type`、`assignableScopes` と `permissions` を使う。比較モデルはロールごとに1つの権限ブロックと1つの操作面を想定する。正規化版はロール定義 ID の末尾の GUID を参照に使う。データはロール名に依存しない。
- 読み取り開始から照合まで15分以内、監視の生存時刻は最終観測から60秒以内をこの設計の鮮度条件とした。どちらも境界を含む。対象・世代が途中で変わったら別々の取得結果を合成しない。

## Azure の応答と照合する

`--require-arm` を使うと、ロール割り当て・定義に加え、Azure Resource Manager（ARM）のネットワーク4件、ストレージ3件、監視・回収の3アカウントと各ジョブの取得結果を検査する。手で要約した権限やネットワーク設定だけの資料を渡すと `HOLD DG52 ISOLATION arm-incomplete` で止まる。[読み取り形式の検査](../../ops/azure_isolation_arm.py)はローカルの JSON を使う。認証や API の呼び出しは行わない。

### 合成応答で確かめる

次の例は架空の応答だけを使う。成功時は `SYNTHETIC | ARM` と `NO LAUNCH | LIVE UNVERIFIED` の両方が出る。

```powershell
$dir = Join-Path 'artifacts' ('dg52-arm-' + [guid]::NewGuid().ToString('N'))
python -B -X utf8 ops/azure_isolation_sample.py --arm $dir
if ($LASTEXITCODE) { throw 'Sample creation failed' }
$plan = Join-Path $dir 'plan.json'
$snapshot = Join-Path $dir 'snapshot.json'
$p = (Get-FileHash -LiteralPath $plan -Algorithm SHA256).Hash.ToLowerInvariant()
$s = (Get-FileHash -LiteralPath $snapshot -Algorithm SHA256).Hash.ToLowerInvariant()
python -B -X utf8 ops/azure_isolation.py --require-arm --sample $plan $p $snapshot $s
if ($LASTEXITCODE) { throw 'Sample comparison failed' }
python -B -X utf8 -m unittest discover -s ops -p 'azure_isolation*_test.py' -v
```

### 将来の読み取り資料

対象を固定した計画と読み取り資料は前節と同じ2ファイル。認証情報、クエリ文字列、署名付き URL、HTTP ヘッダー、エラー本文を含めない。取得漏れは必ず区分の `complete=false` で記録する。空の配列や例の値を足して一致させない。

| `sections` 内の項目 | 保存する取得結果と確認点 |
| --- | --- |
| `subscription.value.registered` | 基本の5件を合成例の順に列挙する。計画が Automation アカウントを使う場合は [Microsoft.Automation の登録状態](https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/resource-providers-and-types)を確認し末尾に加える |
| `authorization.value` | 「権限の調査」に示した ARM 形式の全割り当て、定義、確認範囲、保留要因 |
| `compute.value.arm.skus` と `usages` | [機種一覧](https://learn.microsoft.com/en-us/rest/api/compute/resource-skus/list?view=rest-compute-2021-07-01)と[使用状況](https://learn.microsoft.com/en-us/rest/api/compute/usage/list?view=rest-compute-2025-04-01)の対象範囲、それぞれの `subscriptionId`、`region`、全ページの対象行 `value` を記録。未取得の続きは保留。D2as_v7 の行が返す系列と地域の通常枠を使い、両方の使用量0・空き2以上を照合する。別系列やスポットの空きは算入しない。OS イメージは別に確認する |
| `network.value.arm.vnet` と `subnet` | [仮想ネットワーク](https://learn.microsoft.com/en-us/rest/api/virtualnetwork/virtual-networks/get)と[サブネット](https://learn.microsoft.com/en-us/rest/api/virtualnetwork/subnets/get)の個別取得。前者に含まれるサブネットと後者の完全な ID、`etag`、`properties` の一致が必要 |
| `network.value.arm.nsg` と `policy` | [ネットワークセキュリティグループ](https://learn.microsoft.com/en-us/rest/api/virtualnetwork/network-security-groups/get)と[サービスエンドポイントポリシーの定義](https://learn.microsoft.com/en-us/azure/templates/microsoft.network/serviceendpointpolicies/serviceendpointpolicydefinitions)を含むポリシー本体。関連するサブネットは1つ。複数アドレスやポート範囲、別の転送先が含まれる場合は保留 |
| `storage.value.arm.account` | [ストレージアカウント](https://learn.microsoft.com/en-us/rest/api/storagerp/storage-accounts/get-properties?view=rest-storagerp-2025-06-01)のプロパティ。IPv4 と IPv6 の規則を両方確認する。既定拒否、迂回許可なし、指定したサブネットと IPv4 1件のみに限定 |
| `storage.value.arm.package` と `results` | 配布と録画の [Blob コンテナ](https://learn.microsoft.com/en-us/rest/api/storagerp/blob-containers/get?view=rest-storagerp-2025-06-01)を個別に取得。親アカウントと試行 ID を含む完全な ID、匿名公開なし、削除されていないこと、リース状態を照合 |

各 `arm` 配下の入力は応答本文のオブジェクト。対象を識別する `id` と `name`、上位の `type`、`location`（地域資源のみ）、検査対象の `properties` を保持する。ネットワーク応答に埋め込まれた子資源は完全な ID から種類を確認し、`type` があればそれも照合する。応答例は Azure が返す全属性を網羅していない。取得元の API 版や環境により、判定に必要な属性が省略されていたら保留とする。

個別取得だけでは分からない内容は、同じ試行の別の照会で確かめる。

- `network.value` には `arm` と並べて `publicAddresses`、`loadBalancers` を記録する。
- `storage.value` には `arm` と並べて `localUsers`、`unreviewedAccess`、`digests`、`blobs`、`pendingBlocks` を記録する。コンテナの設定だけから空と判断しない。
- 計算機、資源台帳、監視の各区分には前節の観測値も残す。例えば `compute.value.machine` と `quota` は機種の取得結果と比較する。未確認の経路や権限は `blockers` に残す。接続の実効性、過去のアクセス、原本の真正性や監視の耐障害性はこの検査で確定しない。

### VM に割り当てる ID の照合

VM 要求前の `inventory.value.arm` に以下をそろえる。照合時点では、この ID はどの資源にも接続されていない想定。`guestClientId` を計画に追加し、権限割り当てのオブジェクト ID と区別する。追加の権限を用意する処理は含まない。

| 入力 | 比較内容 |
| --- | --- |
| `guestIdentity` | [ユーザー割り当て ID の応答](https://learn.microsoft.com/en-us/rest/api/managedidentity/user-assigned-identities/get?view=rest-managedidentity-2024-11-30)。試行に固定したリソース ID、東日本、テナント、`clientId` と `principalId` を照合する。後者は配布元と録画先の権限に使うゲスト ID と一致すること。地域の割り当て制約だけでは専有を判断しない |
| `federation` | 対象の `identityId` と[フェデレーション資格情報の一覧](https://learn.microsoft.com/en-us/rest/api/managedidentity/federated-identity-credentials/list?view=rest-managedidentity-2024-11-30)。取得完了時に `value=[]`、`nextLink=null`。外部からの利用経路があれば保留 |
| `associations` | 同じ ID を対象に、関連する全資源を上記と同じ形式で記録する。[逆引き一覧には掲載されない資源もある](https://learn.microsoft.com/en-us/entra/identity/managed-identities-azure-resources/how-to-view-associated-resources-for-an-identity)ため、資源側からも照合した場合だけ `resourceInventoryChecked=true` にする。参照範囲の不足や取得不能は保留 |

空の結果と、取得できなかった結果を混同しない。全件の確認が取れなければ `inventory.complete=false` とする。資格情報の本文、ID トークン、未読ページの URL は保存しない。

### 主監視・予備監視・回収担当の実行元を確かめる

この配置案で、3担当の稼働中に照合するための形式。合成例の `accountLimit=3` はちょうど必要数を満たす境界のテスト値。契約の実測値は未確認。別の実行基盤を選ぶ場合は、対応する検査を別途用意する。

1. `plan.automationAccounts` に `primary`、`standby`、`reaper` と対応する完全なアカウント ID を固定する。`controlResources` 内の Automation アカウントと過不足なく一致させる。並び順で担当を決めない。
2. `monitors.value.automation` に `subscriptionId`、`region`、確認した東日本の有効アカウント上限 `accountLimit`、同じ地域の有効な全アカウントの ID 一覧 `activeAccountIds` を保存する。有効数に配置済みの3件が含まれるので、必要数を再度加算しない。上限不明、一覧の取り漏れ、余分なアカウント、重複は保留。
3. `automation.arm` 以下は担当別に `account` と `activeJobs` を保存する。[アカウントの取得結果](https://learn.microsoft.com/en-us/rest/api/automation/automation-account/get?view=rest-automation-2024-10-23)は ID・名前・種類・地域のほか、状態 `Ok`、[ローカル認証の無効化](https://learn.microsoft.com/en-us/azure/automation/disable-local-authentication)、非 ARM エンドポイントへの公開経路なしを確認する。各 `identity` には同一テナントの担当専用 `SystemAssigned` だけを認める。別途付与されたユーザー割り当て ID は不可。
4. `activeJobs` は全ページから終了が確定していないジョブを集めた配列。待ち・中断・不明も残す。各担当の[ジョブの取得結果](https://learn.microsoft.com/en-us/rest/api/automation/job/get?view=rest-automation-2024-10-23)は親 ID・名前・種類を照合する。`properties` には `jobId`、`runbook.name`（`dg52-` に担当名を連結）、`parameters`（`attempt` だけ）、`provisioningState`、`status`、`startTime`、`endTime`、`runOn` を使う。開始時刻は UTC 秒に揃える。各担当1件だけが `Running`、配置は `Processing` または `Succeeded`、終了は未記録、ハイブリッド実行先なしを条件とする。
5. 台帳の3つの受領記録とジョブ ID を照合する。別の試行、同名の再起動、ジョブの兼用、受領後に開始されたジョブは保留する。上記の照合に不要なメール、開始者、エラー本文、出力、認証用 URL は取得資料に含めない。判別できないジョブや追加パラメーターがあれば成功例に合わせて削らず、その区分を未確認にする。

この確認で分かるのは取得時点で申告された構成と担当の一致まで。同時に取得できなかった区分、監視コードの版、実際に使ったトークン、権限の反映時刻、将来の障害時に引き継げるかは別途確認する。

### 一時資源を作る前の期限と照合する

この形式では、準備に使った時間も回収までの30分に含める。時刻は UTC 秒単位で記録する。

1. 最初の一時資源を要求する前に、計画の `window.start` と、その30分後の `window.deadline` を固定する。計画ファイルの SHA-256 はこの時点で別に保持する。
2. 監視台帳から `monitors.value.window.acknowledgements` に主監視・予備監視・回収担当の受領記録を入れる。各担当の `principalId`、`jobId`、試行 `attempt`、世代 `epoch`、開始 `start`、期限 `deadline`、受領時刻 `acceptedAt` を照合する。各ジョブの開始は試行開始以降、受領時刻以前とする。
3. 最初の一時資源の要求時刻を `monitors.value.window.firstTemporaryRequestAt` に入れる。3担当が受領済みで、その後に要求し、準備が整ってから読み取りを開始したことを確かめる。VM 要求時や担当交代時に期限を数え直さない。
4. 期限内に残存ゼロを30秒以上離して2回観測するため、残り30秒以下なら `HOLD ... window-no-room` にする。30秒を超えていても、初期化・録画・回収に十分な余裕があるかは別途確認する。保留した場合も一時資源の回収と費用追跡を続ける。

独立して保管した照合値を使って将来の入力を確認する場合は、下の「照合と保留」のコマンドで `--readback` の前に `--require-arm` を付ける。従来の要約形式は同オプションなしで照合できる。監視元の情報がない旧 ARM 例は保留になる。旧資料に架空の値を補わない。どちらも Azure 実機の受入判定とは区別する。

## 照合と保留

下記の `$plan` と `$snapshot` は実際に受け取ったファイルのローカルパスを使う。別に保持した照合値を使用し、この場で与えられたファイルから計算し直さない。パスは Windows の固定ドライブ上の通常ファイルを指定する。リンク、重複 JSON キー、上限超過（計画32 KiB、記録1 MiB）を拒否する。

```powershell
$plan = Read-Host '独立に固定した計画ファイルのパス'
$snapshot = Read-Host '読み取り結果のパス'
$p = Read-Host '計画確定時の SHA-256（小文字）'
$s = Read-Host '取得時の SHA-256（小文字）'
python -B -X utf8 ops/azure_isolation.py --readback $plan $p $snapshot $s
```

| 結果 | 解釈 |
| --- | --- |
| 終了コード 0、`MATCH ... SYNTHETIC` | 合成例と設計が一致 |
| 終了コード 0、`MATCH ... READBACK` | 入力資料内で必要な条件が一致。申請・配備・起動の判断は別途必要 |
| 終了コード 2、`HOLD` | 指摘された区分で停止。ファイル、取得時刻と対象、全件取得の有無を元資料に戻って確認 |
| その他の停止 | 判定不能。合格として扱わない |

実クラウドの試験では別途、権限と隔離の実効性、起動の単発性、OS の初期化、監視の交代、録画の保全、削除後の完全な空確認2回、実費の確認が必要。試験費と人の承認はこの照合の外で管理する。
