# AWS Windows 実証の準備

## 期間・回数・予算内での自動試験（#50・#54）

[初回設定、許可枠、試行と回収の手順](../../ops/aws_trial/AUTOMATION.md)に、東京の合成 WPF 試験を対象とした実装と合成試験をまとめた。許可枠は管理者が登録する。機械用の認証では試行環境の種類や課金条件を変更できない。試行ごとに環境を分離し、PC 切断後も AWS 側が回収を担当する。別用途の資源や権限は移行しない。

初回の自動予行では一時環境を作成できたが、監視役から回収役への切り替えが拒否された。VM の起動要求はなく、残存ゼロを 2 回確認して一時環境を撤去した。その後、[起動前検査と停止理由の記録](../../ops/aws_trial/AUTOMATION.md#起動前に止まったときの見方)を修正し、予行を経て実機で検証した。

<a id="aws-recovery-results"></a>

### 2027-01-02 東京での実機検証

- **通常の保存操作（第 6 版）**　隔離した Windows 上で合成 WPF の保存操作を行い、想定した `InvalidOperationException` を 1 回検出した。タスクとプロセスの終了値はともに 0。タスク履歴の設定を復元し、画面 4 枚と結果票を保全した。受付から一時環境の削除まで 8 分 28 秒。
- **VM なし予行（第 7 版）**　起動要求は 0 件。残存ゼロを 38 秒間隔で 2 回確認し、受付から 2 分 11 秒で一時環境を削除した。
- **応答消失と中断（第 7 版）**　Windows 1 台の起動成功応答を起動担当の SDK 内で破棄した。AWS 側の監視を継続し、端末の制御プロセスを再起動した。再起動前後の記録は 2 秒差で、同じ試行・許可枠・VM・ディスク・通信インターフェースを確認した。起動を再送せず、中断を 1 回要求した。残存ゼロを 39 秒間隔で 2 回確認し、証跡を保存して受付から 3 分 42 秒で一時環境の削除を確認した。回収試験は合格。中断した WPF 操作は `unconfirmed`。
- **VM 終了前の録画保全と撤去後の再生（#54）**　VM なし予行で撤去を確認後、隔離した Windows 1 台で合成 WPF の保存処理を検証した。終了要求前に MP4 を保全し、38 秒間隔で残存ゼロを 2 回確認した。試行受付から一時環境の削除まで 11 分 05 秒。撤去後に[録画と操作の照合](#aws-movie-results)に合格した。

第 7 版の実機では試行 ID を事前に固定した専用版を使用した。対象を管理者の許可枠で指定できるようにした[回収試験の手順](../../ops/aws_trial/AUTOMATION.md#recovery-drill)は Windows と Linux の合成環境で検証した。実請求の照合は残っている。[端末での照合手順](../../ops/aws_trial/RECONCILIATION.md)で、引当と試算、帰属を確認できた請求額を分けて扱う。

## 2026-12-29 起動応答の消失と回収台帳の復元（#58 / C05・C06・F10）

対象は専用の合成試行1件。[独立監視への接続と未確定時の通知](aws-recovery.md) は別プロセスで検査した。実際の送信先、常駐環境への配備、実資格と課金の許可は含めていない。

1. [LaunchSubmission.OnceAsync](../../experiments/aws-poc/LaunchSubmission.cs) は事前照会を通した後、試行IDをキーに起動条件を排他的に作成する。監視側も同じ試行IDを一度だけ受け付け、保存した内容の SHA-256 を返す。受領確認後に元の条件、期限、残り時間、取消と記録を再検査し、送信関数を最大1回呼ぶ。送信後は応答の有無にかかわらず照会に移る。再起動時は手元の記録、手元の記録を失った場合は監視側の予約で再送を抑止する。監視側には重複した予約に受領確認を返さない契約が必要。
2. [RunInstances の冪等性](https://docs.aws.amazon.com/ec2/latest/devguide/ec2-api-idempotency.html)にはゾーン単位の適用範囲がある。別ゾーンへの再送は行わない。[DescribeInstances](https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DescribeInstances.html) には反映の遅れがあるため、空の応答で予算や実行枠を解放しない。
3. [bind_launch](../../ops/aws_launch_recovery.py) は独立に保管された試行IDとダイジェストで受領記録を照合する。回収用ロールで同じリージョンの client-token 検索を全ページ読み、該当する Windows VM が1台のときだけ検査を進める。VM とルートディスク、主ネットワークインタフェースについて各3経路の検索結果、4種の識別タグ、接続関係と起動条件を照合する。余分な資源、欠測、複数候補、公開アドレス、権限や記録の不一致があれば回収台帳を発行しない。未解決の記録はローカルに残す。独立監視から呼び出す場合は管理者と Webhook への通知を試み、失敗した宛先の記録を引き継ぐ。
4. 監視側の確定記録と回収側の `lease.json` はそれぞれ同じディレクトリ内の一時ファイルを同期してからハードリンクで公開する。既存の記録を上書きしない。回収側の書込みに失敗した場合は監視側の確定記録を使い、別の資源を再選択しない。両保存先は専用かつ書込み主体が管理され、ハードリンクを扱えることが前提。両方の記録の喪失や同時改変、停電時のディレクトリの永続性は未検証。

[送信試験](../../experiments/aws-poc/LaunchSubmissionChecks.cs)では SDK の HTTP 送信を模擬し、7条件で初回・再起動・起動側の記録喪失を検査した。[引継ぎ試験](../../ops/aws_launch_recovery_test.py)では送信プロセスの終了後に手元の起動記録を削除し、模擬応答で台帳を復元した。取消後の対象照合、模擬の終了要求1回、30秒以上離した2回の残存確認までを含む。実際の別ホストへの配備や IAM の動作はこの試験では判定しない。

AWS SDK の準備とビルドは次節の手順を使う。Python 側は boto3 と botocore を導入した試験環境で、リポジトリのルートから実行する。

```powershell
python -B -X utf8 ops/aws_launch_recovery_test.py -v
```

## 2026-12-29 起動前の AWS SDK 照会（#58 / C03・C05・F10）

[LaunchCatalog.DraftAsync](../../experiments/aws-poc/LaunchCatalog.cs) は試行条件、最新の条件を返す関数、一時資格を取得する関数、取消信号を受け取る。検査を通った場合だけ1台分の起動要求案を返す。VM を作成する処理や自動的に候補を変更する処理はない。前節の送信試験と[照会の合成試験](../../experiments/aws-poc/LaunchCatalogChecks.cs)では、SDK の HTTP 送信先を試験内で置き換えている。

1. 資格取得前に、承認、予算、未回収資源、試行、見積、Windows 区分、購入方式、ルートディスク容量を確認する。取得元から渡された一時資格3点を同じ照会の間だけ使う。既定プロファイルや既存の AWS 設定から資格を補わない。
2. [GetCallerIdentity](https://docs.aws.amazon.com/STS/latest/APIReference/API_GetCallerIdentity.html) のアカウント番号と ARN が試験先の `DemiglaceTrialPreflight/demiglace-trial-check` に一致するときだけ EC2 の照会を開始する。リージョンは東京、大阪、米国東部（バージニア北部）、米国西部（オレゴン）のいずれか1つに固定する。
3. [AMI](https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DescribeImages.html)、[機種](https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DescribeInstanceTypes.html)、[ゾーンの提供状況](https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DescribeInstanceTypeOfferings.html)、[サブネット](https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DescribeSubnets.html)、[セキュリティグループ](https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DescribeSecurityGroups.html)の順に、それぞれ指定した対象だけを照会する。1件に限定したため続きのページがある応答も不一致として扱う。途中で条件に合わなくなれば後続を照会しない。
4. 各照会前と起動案の作成直前に最新の試行条件を取り直す。権限・予算・対象の変更、欠測、取消、見積切れ、時刻の逆行、照会開始から30秒以上の経過で停止する。時刻を戻しても経過時間の上限は延長されない。[SDK の再試行](https://docs.aws.amazon.com/sdk-for-net/v3/developer-guide/retries-timeouts.html)は0回、HTTP の制限は各5秒。台帳と資格の取得元も取消信号を受け付け、同期処理で待機し続けないようにする。

HTTP 送信を模擬した試験は、SDK が作った宛先、署名の対象地域・サービス、一時トークン、要求パラメータと順序を照合し、SDK が XML を解析した結果を同じ判定処理へ渡す。4地域の成功、別アカウント・別ロール、別試行条件、Spot 専用、ページ残り、予算の競合、取消、期限、取得元の失敗、通信異常を含む。資格取得元の例外本文がそのまま伝わる事例を架空のデータで再現し、固定の失敗理由に変更した。追加55項目と従来の144項目が成功。

```powershell
dotnet restore experiments/aws-poc/AwsPoc.csproj
dotnet build experiments/aws-poc/AwsPoc.csproj -c Release --no-restore
dotnet experiments/aws-poc/bin/Release/net10.0/AwsPoc.dll
```

**実証の境界**　[照会用の権限設定](aws-iam/preflight-policy.json)は東京の機種と提供状況だけを許可する。ここでは変更していない。実行時の資格発行、実際の台帳・料金の出典との接続、空き容量の確保、実 AMI との照合、作成・回収の実証は残る。照会結果だけでは課金を伴う起動を許可しない。起動を実装する際は改めて最新の条件を確認し、同一試行に対する起動枠を排他的に確保する。

## 2026-12-28 Windows の Spot 履歴を通常料金から分離（#58 / C03）

[履歴の収集と集計](../../ops/aws_spot.py) は1地域・1ゾーン・1機種・1製品区分の参考資料を返す。実証で許可する購入方式は引き続き通常従量のみ。履歴に見積有効期限を付けず、`historicalOnly=true`、`eligibleForLaunch=false`、`quoteExpires=null` を記録する。起動、予約、再試行の処理は持たない。

- `Window(region, zone, sku, product, start, end)` の日時はタイムゾーン必須。対象は通常料金で調査した4地域・6機種。[AWS の製品区分](https://docs.aws.amazon.com/cli/latest/reference/ec2/describe-spot-price-history.html) の `Windows` と `Windows (Amazon VPC)` は別々に照会する。別機種や別ゾーンの行、ゾーン ID の矛盾も拒否する。
- `collect(window, account, credentials)` は呼出元が明示的に渡す一時認証情報3点と試験アカウントを使う。STS で専用照会ロールとセッション名が一致した場合だけ EC2 を照会する。実行時の認証情報取得、操作許可、実アカウントとの接続は未実証。[既存の照会ポリシー](aws-iam/preflight-policy.json) に `ec2:DescribeSpotPriceHistory` はなく、今回は変更していない。
- [DescribeSpotPriceHistory の仕様](https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DescribeSpotPriceHistory.html) に沿って過去90日以内を照会し、開始時刻の変更を優先する。該当行がなければ開始直前の変更を使う。開始時単価が不明、同時刻に別の単価が存在、ページ欠落・循環、100ページ超、取得に30秒以上を要した場合は集計を返さない。
- 区間は開始を含み終了を除く。価格が適用された区間の長さで時間単価を加重平均する。例として最初の45分が毎時0.12 USD、残り15分が毎時0.24 USDなら、平均は毎時0.15 USD。単価は過去の参考値で、Windows VM の総費用・中断率・将来の価格は示さない。

[通常料金の収集と再計算](../../ops/aws_rates.py) と [Web の読込](../../src/PublicRates.cs) は新しい料金表の `purchase` に `OnDemand` を使用する。指定のない旧形式にも対応する。料金表・地域・機種・ディスクの各階層で、異なる購入方式や未知のフィールド、識別子が重複する JSON は受け付けない。更新時に項目を増やす場合は両方の読込仕様を更新する。手動指定した AWS の料金表が無効でも他社へ自動で切り替えない。

検証には [SDK 模擬応答](../../ops/aws_spot_test.py)、[通常料金の回帰試験](../../ops/aws_rates_test.py)、[隔離 Web の試験](../../ops/public_rates_test.py) を使う。SDK 試験は boto3・botocore 1.45.8 の Stubber で STS と EC2 を置換する。実際の問い合わせは行わない。

## 2026-12-28 起動要求を作る前の照合（#58）

[事前照合](../../experiments/aws-poc/LaunchCheck.cs) と [起動要求案](../../experiments/aws-poc/Ec2Probe.cs) は SDK の型を使う。照会処理を追加する前の[合成試験](../../experiments/aws-poc/LaunchChecks.cs) と既存の回収試験を合わせて144項目通過。この段階では AWS クライアントは生成せず、照会も起動も送信しなかった。

1. 照会要求案の作成時と起動要求案の作成時に [試験条件](../../experiments/cloud-contract/TrialPolicy.cs) を適用する。承認対象、作成試行、通常従量の見積、予算、未回収資源を確認する。ゲストが停止しても回収期限まで計算資源を使うと仮定し、残り秒数を切り上げて VM 費用を再計算する。入力されたディスク・通信などの見積額と合わせて予約額を超えたら保留する。実際の請求上限は保証しない。
2. AMI、機種、[提供ゾーン](https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DescribeInstanceTypeOfferings.html)、サブネット、セキュリティグループの照会要求を個別の ID・機種・場所に限定する。応答は同じアカウント・試行・接続先に属し、各照会が成功し、続きがなく各1件の場合に限る。今回は承認・見積取得以降に開始し、開始から30秒以内の照会に限定した。
3. [AMI の属性](https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_Image.html) は Amazon 公開の Windows Server 2022 English Full Base、x86_64、HVM、ENA、[Windows の課金区分](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/billing-info-fields.html) `RunInstances:0002` に限定した。ルート EBS 1枚、スナップショットあり、容量1～50 GiB、追加マッピングなしの場合に、見積と同じ50 GiBの暗号化 gp3 を指定する。期限までに非推奨となる AMI も除外する。
4. 料金調査対象の4地域・6機種について、[機種の仕様](https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_InstanceTypeInfo.html) と [ブートモード](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ami-boot.html)、通常従量の利用可否を確認する。サブネットは対象ゾーンで利用可能な IPv4 があり、IPv6 の自動付与なし、グループは同じ所有者・VPC に限る。起動要求案にゾーンと既定のテナンシーを明記する。

実接続時には信頼できる収集側でアカウント・リージョン・照会時刻と応答を結び付け、最新の承認・台帳と単価の出典を照合する必要がある。[現在の照会権限案](aws-iam/preflight-policy.json) は東京の機種・提供場所のみ。AMI、サブネット、グループの照会権限は追加していない。実際の AMI との適合、容量の確保、通信経路・送信先の制約、実機回収は未確認。#56 の回収条件を含め実証の判断は保留。

### 2026-12-28 合成セッションZIPの回収（#50）

模擬S3を使う環境で `python -B -X utf8 ops/aws_transfer_test.py --session-s3-fixture` を実行。ビルド済みのFixtureとFFmpegのテストパターンを使用し、実画面の録画やAWSへの接続は行わない。試行ID・ハッシュ・DPI違いを拒否し、同じZIPの二重送信後、録画登録と条件付き削除の各応答直前に制御プロセスを強制終了。再開後に録画イベント1件、模擬バケット内0件、Web再作成後の再生・Range・権限拒否を確認した。実機でのS4U登録と実クラウドの回収は未判定。

<a id="debugger-evidence"></a>

### 対話デバッガの必要性を判断する材料（#55）

空のタイトルを保存する合成事例では、[例外の観測](../../experiments/replay-guest/SaveObservation.cs) と [検体の照合](../../ops/guest_fixture_test.py) で、対話デバッガを接続せずに不具合版と修正版を区別できた。例外の記録は `Original.Draft.Save` の4行目を示す。[該当する式](../../experiments/replay-poc/Original/Draft.cs) は4行目から始まり、例外を投げる部分が5行目に続く。

**2027 年 1 月 2 日の判断として、対話デバッガの導入は見送る。** 東京の[第 6 版の合成 WPF](#aws-recovery-results)では、[保存ボタンを操作する検査](../../experiments/aws-guest/Guest.cs)で、空のタイトルを保存した際に想定した例外が一度だけ発生し、発生箇所が `SaveDraft` であることを確認した。保存前後の画像 4 枚と 5 つの時刻も照合できた。[録画版の試行](#aws-movie-results)でも同じ事象を観測した。いずれも空のタイトルで保存する操作で、診断の集計では 1 事例として扱う。

ローカルの修正版は対照として扱う。初期の単発試行 2 件と自動試験の起動・実行失敗 4 件では、保存した際の障害原因を比較できない。第 7 版は回収のために意図的に中断した。いずれも対話操作が必要だった件数には加えない。実製品の障害に対する必要率は未判定。

[原因別の集計](../../ops/aws_trial/RECONCILIATION.md)では同じ原因の再試行をまとめ、次の 3 区分で記録する。

| 観測結果 | 次の対応 |
|---|---|
| 試行と版が一致し、既存の観測で判断できた | 判断根拠を残す |
| 記録が欠落した、または試行・実行ファイル・シンボルが一致しない | 収集を修復し、必要性の判定を保留する |
| 正しい記録が揃っても変数の値や処理順を判断できない | 必要な追加観測と対象範囲を特定し、対話操作の必要性を評価する |

値や順序が不足する別の再現事例が得られたら、まず必要箇所に絞った追加記録で判断できるかを調べる。それでも判断できない場合に限り、対象プロセス、参照する情報、停止できる時間、操作権限と記録方法を決める。別途許可を得た隔離環境で、その同じ事例について対話操作の有無を比較する。

<a id="aws-movie-results"></a>

### 2027-01-02 合成 WPF の録画と再生（#54）

東京の隔離環境で、保存ボタンと試験表示だけを収めた無音の MP4 を回収した。デスクトップ全体や別のウィンドウは収録しない。試行と版を照合した監視役が、保管先から読み戻した証跡のハッシュを VM の終了要求前に記録した。一時環境の削除後、端末で同じ試行の動画を照合し、4 場面、計 8 フレームを最後まで復号した。

| 動画先頭からの時間 | 確認できた内容 |
| --- | --- |
| 0.000 秒 | 合成アプリの保存ボタンを表示 |
| 1.510 秒 | 別ウィンドウを重ねても対象のボタンだけを収録 |
| 2.952 秒 | 保存直前の状態を記録 |
| 3.758 秒 | 空のタイトルで保存を実行 |
| 5.352 秒 | 想定した例外を検出 |
| 6.310 秒 | 録画終了。操作記録と各場面の表示時刻の整合を確認 |

タスクとプロセスの終了値はいずれも 0 で、タスク履歴は試験前の設定に戻った。プロセスは 111.455 秒間動作した。タスクの実行制限は 120 秒のため、起動時間のばらつきに対する余裕は今後の確認点。この結果の範囲は AWS での合成 WPF 1 回に限る。ほかのクラウドや任意のアプリでの録画、実請求の確認は残る。

### 破棄前の保全と破棄後の再生を分けて確かめる（#54・#56・#62）

[AWS の録画版](../../ops/aws_trial/AUTOMATION.md#合成-wpf-の録画を確認する54)では、隔離 Windows の合成 WPF 描画だけを8フレームの無音 MP4 に記録する。保管先から読み戻した結果と、VM 終了要求前に記録したハッシュを照合する。実機の受入れには、一時環境の撤去後に同じ試行の動画を端末で最後まで再生できることが必要。既存の Windows 合成 WPF 録画は元の試行 ID のまま使う。#50 の PNG 4 枚とオフラインの合成試験は、#54 の実機録画の受入れには算入しない。

| 時点 | 合格条件 | 確認に失敗したとき |
| --- | --- | --- |
| G1 転送前 | 試行 ID、検体の版、記録対象、操作時刻を照合。音声のない H.264 単一映像の MP4 を最後まで復号し、長さと記録済みのフレーム数を照合する。セッション ZIP は元の試行と DPI も照合する。 | 転送元を残し、回収済みと報告しない。 |
| G2 通常終了の直前 | [監視役](../../ops/aws_trial/automation.py)は退避先から確認した内容の SHA-256 を終了要求と同じ更新で記録する。[合成セッション](../../ops/session_s3.py)は保管庫の MP4 を読み戻して復号する。 | 未完の転送を終了成功の根拠に使わない。 |
| G3 通信復帰時 | 元の試行と版に限り再開する。受領済みの録画や終了要求を重複させない。 | 別試行、競合、差し替えを検出した場合は元の証跡を保護する。 |
| G4 回収期限 | 停止・失効・安全上の停止、または受付後 24 分 30 秒で、証跡を待たず識別済みの VM を回収する。 | 退避待ちの ZIP は残す。後から再生に成功しても、破棄前の保全は未確認のままにする。 |
| G5 破棄後 | 30 秒以上離して残存ゼロを 2 回確認。ゲスト側のコピーがない状態で保管庫から再生し、同じ試行、版、操作位置、ハッシュを再照合する。 | 保管庫の欠落・不一致で削除や解放を進めない。 |

Windows の Python 3.11、FFmpeg と ffprobe、pywin32、Pillow、boto3、moto の S3 対応、ビルド済みの合成 Fixture を使用する。リポジトリ直下から以下のいずれかを実行する。ネットワーク接続、端末の録画、タスク登録は不要。疑似 VM の作業用コピーだけを破棄する。

```powershell
python -B -X utf8 ops/replay_recovery_test.py
python -B -X utf8 ops/replay_recovery_test.py --archive $sessionZip --sha256 $recordedSha256
```

引数なしではテストパターンを生成する。既存の合成 WPF 録画を使う場合は、登録者と実行者を分けた試験の原本 ZIP と、試験時に別途記録した ZIP の SHA-256 を指定する。原本と同じフォルダーに完了票（拡張子 `.ready`）、`scope.json`、`controller.json`、`cleanup.json`、`postflight.json` が必要。試行 ID を新しいものに置換しない。

### 録画の削除を再開する前の確認（#62）

[模擬 S3 での転送](../../ops/aws_s3.py) では、保管庫の読み戻しと S3 の削除の間に録画が失われることがある。Windows の制御端末に復旧用の MP4 を一時保管し、最後の削除応答を受け取れなかった場合にも同じ動画を取り出せるようにする。対象は合成録画のみ。単独の MP4 とセッション ZIP の両方に適用する。

1. 保管庫の試行 ID、長さ、操作位置、中断理由を検査し、読み戻した MP4（最大 1 MiB）の SHA-256 を転送記録と照合する。`verify` は確認した動画のバイト列を返す。
2. 制御端末の同じ Windows ユーザーの DPAPI で動画を保護し、確定記録に紐付けて `<試行ID>.json.recovery` に保存する。復号して一致を確認し、同時操作を防ぐため削除作業中は排他的に開く。既存の退避分は上書きしない。
3. 残る対象の ETag をすべて確認し、各削除の直前に保管庫を再照合する。元の ETag を条件に削除し、試行の保存先が空であることと保管庫の動画を最後に再確認する。両方が揃った場合だけ退避分を削除し、呼び出し元へ解放用のイベント番号を返す。

**中断したとき** は、同じ制御端末に転送記録一式（`.json.pending`、`.json`、作成済みの `.dpapi` と `.json.recovery`）を保つ。破損や照合失敗があれば、残った証跡を削除せず原因を調べる。

- 保管庫が読めない場合、同じ Windows ユーザーで `Evidence(None, bucket, attempt).recover_local(journal)` を呼ぶと、確認済みの MP4 をメモリに読み出せる。セッション ZIP の場合は `SessionArchive` を使う。`attempt` は元の UUID、`journal` は確定記録の Path を指定する。読み出しは通信、再登録、解放、退避分の削除を行わない。
- 元の保管庫と試行を復旧してから[制御プロセスを再開](../../ops/aws_s3_restart.py)する。実行環境、検体、試行、録画と回収・失敗のイベントを照合し、削除済みの対象は飛ばす。解放済み、後処理失敗などでイベントが先に進んだ試行は自動再開しない。
- 旧形式の未確定記録は、元の証跡一式で再照合できる。録画の識別情報がない確定記録は自動削除を保留する。記録の手入力や別試行への差し替えは行わない。

保全の対象は削除作業から最後の保管庫照合まで。制御端末の喪失、照合完了後の保管庫の削除や期限切れ、実 AWS の動作は今回の試験範囲に含めない。

`--session-s3-fixture` でセッション ZIP、`--guest-s3-fixture <検体フォルダー>` で [準備済みの合成検体](aws-desktop.md) の動画・記録を検査する。検体フォルダーには指定版の `Fixture.zip` と `Fixture.pdb` だけを置く。どちらも `ops/aws_transfer_test.py` のオプションで、ローカルの模擬 S3 と合成録画を使う。

2026-12-27 ｜ [試験条件](cloud-trial.md) ｜ WBS aws-poc ｜ **実機未判定**

## 既存アカウントでの一時認証

[専用IAMユーザー・ロールの設定例と接続確認](aws-iam/README.md) を参照。AWS Organizations と IAM Identity Center の新設は見送り、専用のブラウザー認証から `demiglace-trial` で照会ロールを引き受ける。既存のプロファイルは使用しない。照会用テンプレートに起動・削除権限は含めていない。

2026-12-27 利用者提供のPowerShell実行結果で、専用IAMユーザー `demiglace-login` とロール `DemiglaceTrialPreflight` のアカウント・ARN照合、`demiglace-trial` からの DescribeInstanceTypeOfferings 成功を確認。東京（ap-northeast-1）で t3.medium の提供が確認できた。空き容量、請求額、実際の起動・削除権限は未確認。アカウントIDと認証URLは記録しない。

## AWS公開料金での一次比較

2026-12-27 05:35 JST、認証不要の[AWS EC2地域別料金表](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/region_index.json) から同一版 20261224172308 を取得。[保存した単価と各CSVの出典](aws-rates.json) は過去の比較用。AWSアカウントとの接続、VMの作成、課金承認は行っていない。

対象は2 vCPU、4 GiBの t3.medium・t3a.medium と8 GiBの t3.large・t3a.large・m6i.large・m7i.large。Windows、共有、通常従量、追加ソフトなし、RunInstances:0002 のみ。予約、BYOL、ライセンスを除いた価格、ローカルゾーンを除外。4地域24通り中、大阪のt3a 2種は該当行なし。提供不可とは断定せず欠測とする。

### 30分間の比較用小計（USD）

|地域|t3.medium|t3a.medium|t3.large|t3a.large|m6i.large|m7i.large|
|---|---:|---:|---:|---:|---:|---:|
|東京|0.039733|0.037033|0.071533|0.066083|0.111333|0.114433|
|大阪|0.039733|欠測|0.071533|欠測|0.111333|0.114433|
|バージニア北部|0.032778|0.030778|0.058178|0.054178|0.096778|0.099178|
|オレゴン|0.032778|0.030778|0.058178|0.054178|0.096778|0.099178|

[Windowsの時間単価](https://aws.amazon.com/ec2/pricing/on-demand/) × 0.5 時間 ＋ [gp3の月単価](https://aws.amazon.com/ebs/pricing/) × 50 GiB × 1800 ÷ (30 × 86400)。OS料金は加算しない。双方とも最低60秒。ディスク容量は仮定で、必要なルートディスク容量と追加IOPS等はAMI決定後に照合する。T3/T3aはCPUクレジットの追加課金を避けるため[起動要求案](../../experiments/aws-poc/Ec2Probe.cs)を standard とした。高負荷時の速度と30分以内の完了は未実証。

**起動先は未決定。** 米国2地域のt3a.mediumと提供確認済みの東京t3.mediumの差は1回約0.009 USD。専用の通信経路、転送、証跡保管、付帯費用、税、為替を含めると順序が変わり得る。実行予算には流用しない。特に公開IPを持たない構成でのゲスト疎通、対象AMI、容量、性能、期限内の回収を確認する。料金表の掲載はアカウントでの利用可能性を保証しない。

### 再計算

Python 3.11 以降と requests を使用。[料金取得処理](../../ops/aws_rates.py) の既定動作は保存済み単価のオフライン再計算。`--download` のみ公開CSVを取得する。4地域のCSVは大きいため、必要なときだけ新しいファイルに保存する。

```powershell
python ops/aws_rates.py
python ops/aws_rates_test.py
python ops/aws_rates.py --download artifacts/aws-rates-new.json
python ops/aws_rates.py --snapshot artifacts/aws-rates-new.json --seconds 900 --gib 50
```

[料金回帰試験](../../ops/aws_rates_test.py) 4件で予約・BYOL等の混入、重複価格、最低課金、欠測、保存値での順位を検査。取得失敗や異なる版の混在時は比較を中断する。

## 転送を含む試算

2026-12-27 05:55 JST。4地域の [S3 と AWSDataTransfer の単価・版固定URL](aws-network.json) を取得し、8つのCSVを再取得して保存値と照合した。[試算処理](../../ops/aws_total.py) は上記のEC2小計に次の費用を加算する。22候補を計算し、大阪の欠測2候補は除外した。試行承認や予算予約には使えない。

- 公開IPを付けず、同一リージョンの [S3ゲートウェイエンドポイント](https://docs.aws.amazon.com/vpc/latest/privatelink/vpc-endpoints-s3.html) を通じて受け渡す案。ゲートウェイ自体の追加料金と[同一地域内のS3・EC2間の転送](https://aws.amazon.com/s3/pricing/)は0で計算。NAT、PrivateLinkのインターフェイス型、リージョン間転送、加速機能は使わない仮定。対話操作経路は別途必要。
- 送付1 GBと回収量をS3 Standardに丸1日保存する想定で月単価を28日で割る。PUT等100回とGET等1,000回、インターネットへの回収量に最初の有料帯の単価を適用。無料枠は見込まない。回収対象は許可済み合成証跡のみ。数量は試算値であり送信許可ではない。
- 税抜USDに仮の160円/USD、為替余裕10%、税相当10%を掛け、最後に円単位で切り上げる。実勢為替や請求税率を示すものではない。追加費用は `--extra` で試行あたりの税抜USDを加算する。初期値0は未計上を意味する。

|試算対象|回収1 GBの税抜USD|1 GBの概算円|25 GBの概算円|
|---|---:|---:|---:|
|バージニア北部・オレゴン t3a.medium|0.123321|24|446|
|東京 t3.medium|0.156359|31|565|

東京の例では回収量だけで500円枠の判定が変わる。実行先は未決定。専用AMIの準備・保管、監視基盤、操作通信、ログ、暗号鍵、回収遅延等の配賦、実際の転送上限、為替・税、月次残枠の確定が必要。試行時は[共通の条件](cloud-trial.md)に従って最新の見積もりを作り直す。試算に合わせてバケットや経路を新設していない。

```powershell
python -X utf8 ops/aws_total.py
python -X utf8 ops/aws_total.py --outbound 25 --fx 160 --margin 0.1 --tax 0.1 --extra 0
python -X utf8 ops/aws_total_test.py
```

既定は保存値を使う。`--download <新規ファイル>` はS3と転送の公開料金のみ更新する。EC2の版は別管理。

## 操作経路と追加費用

2026-12-27 [非公開Windows試験機の操作経路](aws-desktop.md) に同一AZの接続、ゲスト内の固定操作、証跡分離、管理通信の試算を記録。模擬11件通過。続いてローカル相互TLS中継と合成WPFの保存操作、例外検出、同名窓の映り込み防止を検証した。[別プロセス連続録画](aws-desktop.md#別プロセスからのウィンドウ連続録画)でも無変更の再現試験用アプリで保存失敗・正常・異常終了を確認。[既存クラスと録画の結合](aws-desktop.md#windesktopapponcloud-の既存クラスと録画の結合)はローカルで3条件を確認。[名前付きパイプと録画転送](aws-desktop.md#名前付きパイプと録画転送)で同一対話セッションの別プロセス通信と、試験用ゲスト領域撤去・Web再作成後の3本の再生を確認。EC2実機とSession 0の常駐構成は未確認。

## 起動と回収

[試行ごとの権限と30分回収の設計](aws-recovery.md) を参照。起動と独立監視を分離し、既存の照会権限を維持する。設計時点では AWS への適用や実際の削除は行っていない。その後の結果は[東京での実機検証](#aws-recovery-results)を参照。

## 当初のオフライン試験（起動前照合の追加前）

[EC2用の要求と照会変換](../../experiments/aws-poc/Ec2Probe.cs) は AWSSDK.EC2 3.7.556.5 の型だけを利用し、AWSクライアントを生成しない。起動要求の下書きは試行IDをClientTokenに指定し、台数1、パブリックIP自動付与なし、IMDSv2必須。VM・EBS・NICに案件・実行・作成試行・期限のタグを設定する。実行可能なネットワーク構成や許可検査は未実装。

[模擬応答の試験](../../experiments/aws-poc/Program.cs) 58件通過（今回の追加はルートディスク設定1件と回収判定31件）。作成応答の消失、送信記録の保存・再読込、一覧の続きあり、停止要求、証跡転送失敗、時間超過、削除後のEBS・NIC・IP・スナップショット残存、所有タグの欠落と重複を検査。入力は対象試行の照会結果に限定する前提。実APIの絞り込み、全ページ取得、再起動後の常駐監視、容量不足と中断の実証、回収・通知は残る。

[WPF送付候補の検査](../../ops/aws_fixture.py) は固定したソースとプロジェクトだけを一時展開。DesktopHelperの起動条件に合わせ、Windows x64 の Fixture.exe、DLL、Portable PDB、runtimeconfig.json、deps.jsonの5点に限定し、既知のローカルパス、PDBの文書名3件、埋め込みソースとSource Linkの有無、DLLとの対応を検査。異なる一時ディレクトリで2回のSHA-256が一致した。EXEは `70d1c0728cb4940613cddfaed335235f7e0b6aed10e9a5424c03a8330f470cac`。DLLは `E5F0B78B255270ED18B331B4768F258F31E5DC767B6484685A7FC9D9B8457321`。出力は撤去済み。ゲスト側に.NET 10 Desktop Runtimeが必要。

```powershell
dotnet restore experiments/aws-poc
dotnet run --project experiments/aws-poc -c Release --no-restore
python -X utf8 ops/aws_fixture.py
```

このオフライン試験の時点では A07・A09・A13 の実 VM 検証は未実施。認証・費用・削除条件の確認後も、明示的な試行承認までは起動しない。

2026-12-27 [独立監視と通知の結合試験](aws-recovery.md#独立監視と通知)で管理プロセスの応答断、再起動、片方の通知経路の障害、回収完了を模擬検証。実宛先への送信とAWS資源の変更は行っていない。
