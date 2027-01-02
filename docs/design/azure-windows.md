# #52　通常版 Windows の準備と録画転送

**対象はローカルの合成試験。** 端末上のユーザー、ログオン、タスク、レジストリは変更しない。Azure への要求も実行しない。下の表でマシンの観測と模擬入力を区別する。

| 工程 | 実際に動かすもの | 合成データで表現するもの |
| --- | --- | --- |
| 起動前 | 版とシンボルの照合、専用プロセス間の通知、一度だけ作れる記録 | 東日本 `Standard_D2as_v7`、Windows Server 2025 Datacenter 通常版、VM Agent、拡張の配備、実効権限 |
| サインイン | 順序、回数、セッションの照合、同時要求の排他 | 使い捨て標準ユーザー、再起動、対話セッションへのサインインと解除 |
| アプリ | 手元の同梱版 WPF で保存例外を1回発生させ、合成ウィンドウだけを録画 | Azure での実行環境。先行した AWS 実機の OS は Windows Server 2022 |
| 転送と保全 | ローカルパイプで MP4 と受領票を送り、別プロセスで新規保存。作業領域の撤去後に全8フレームを再生 | Blob サービスと実際のアクセス制御、サービスの時刻 |
| 回収 | 制御用子プロセスを停止。交代時には主監視も停止し、予備監視が残りの確認を継続 | Azure 資源の一覧・削除・操作履歴、見積と請求 |

[試験の実行条件](azure-rehearsal.md#実行する) ／ [試行前の隔離と7担当](azure-isolation.md#配置と権限) ／ [起動の判定](../../ops/azure_windows.py) ／ [転送の判定](../../ops/azure_blob_fixture.py)

## 準備から録画までの順序

1. **試行を固定する。** 監視の引き継ぎが同一試行であることを照合してから、準備用プロセスに開始を通知する。対象は案件・実行・試行・当初と更新後の見積、および実行物・シンボル・手順の照合値で結ぶ。機種と通常版イメージの版は[計画の定数](../../ops/azure_isolation_policy.py)を使う。台帳の地域・料金は通し試験用の値。実機の SKU の料金表は更新しない。
2. **準備を1回に限定する。** 実機案では VM の存在と所有確認後、通常の7担当とは別の `preparer` に、その VM に限った `Microsoft.Compute/virtualMachines/extensions/read` と `.../extensions/write` を一時的に認める。事前検査の68組の操作に恒久追加しない。起動担当やゲストにこの権限を渡さない。準備役は試行の `extension.once` を排他的に記録する。既存、途中失敗、結果不明なら再適用しない。
3. **初期化の終了を確認する。** 許すのは固定した配布物を使う Microsoft.Compute の Custom Script Extension 1回だけ。使い捨ての標準ユーザーと、対象ユーザーのログオン時にだけ反応する処理を準備する想定。拡張内の再起動、自動更新、汎用コマンド、資格情報の出力を認めない。合成試験では成功と起動準備の両方を照合する。
4. **実効権限の消失を確認する。** 権限を取り消した後、対象と操作の再確認が済むまで進めない。準備役の出力と受け渡した4段階の観測が一致して初めて次に進む。準備役に監視・削除・録画保管先の資格情報を渡さない。
5. **拡張の外で1回だけ再起動する。** 実機では、事前に審査したゲスト内の制御処理と実効権限の確認を結ぶ方法が別途必要。ここは模擬入力で検査する。準備の完了とデスクトップの準備完了は別の記録にする。
6. **1回の対話サインインを観測する。** 同一の使い捨てユーザー、標準権限、正の対話セッション番号を要求する。0回・複数回、Session 0、未確定、管理者、再ログオン設定や認証情報の残留、ロック、プロファイル・シェルの準備不足で中止する。ユーザー名や認証情報の実値は使わない。
7. **記録を開始する。** `boot.once` の取得は1回だけ。準備の記録を照合し、[同梱ゲスト](../../ops/azure_wpf.py)の版を実行直前にも再確認する。操作の開始から保存例外までの順序、遮蔽画像の混入、MP4 の再生時間と操作時刻を検査する。ゲストの再処理は行わない。
8. **保存結果を照合し、回収する。** 録画の有無にかかわらず、元の回収期限を維持する。主監視が受け取るのは試行と照合値に限る。保管先のファイルをゲストに読み返させない。別プロセスでの役割分離は OS の権限分離を証明しない。

## 実機で成立を確認する項目

- [Custom Script Extension](https://learn.microsoft.com/en-us/azure/virtual-machines/extensions/custom-script-windows) は LocalSystem で動作し、スクリプト内の再起動には対応しない。拡張の制限時間は90分。試行全体の30分制限を守るため、待機中でも独立した回収を優先する。
- [拡張の書き込み権限](https://learn.microsoft.com/en-us/azure/role-based-access-control/permissions/compute)だけでは実行内容・回数を限定できない。準備処理の供給元、版、発行者、設定、再適用の禁止、権限付与と撤回の担当を独立して確認する。[RBAC の反映遅延](https://learn.microsoft.com/en-us/azure/role-based-access-control/troubleshooting)があるため削除の正常応答だけで実効権限の失効を判断しない。
- [対応版の VM Agent](https://learn.microsoft.com/en-us/azure/virtual-machines/extensions/features-windows) は HostGAPlugin を通じて基盤と通信できる。拡張本体の取得と状態報告、試行専用の配布先からの取得は個別に検査する。専用 Storage の通信、ID 取得、証明書検証と [Windows ライセンス認証](https://learn.microsoft.com/en-us/troubleshoot/azure/virtual-machines/windows/troubleshoot-activation-problems)が成立するかは未確認。失敗時に宛先やインターネット接続を広げない。
- [HKLM の RunOnce](https://learn.microsoft.com/en-us/windows/win32/setupapi/run-and-runonce-registry-keys) は管理者に限られる。[LogonCount](https://learn.microsoft.com/en-us/windows-hardware/customize/desktop/unattend/microsoft-windows-shell-setup-autologon-logoncount) には正の指定回数に1が加わる既知の挙動がある。[ログオントリガー](https://learn.microsoft.com/en-us/windows/win32/taskschd/logontrigger)もサービス開始時に再度発火し得る。実機では初回プロファイル、資格情報の消去、再起動後も残る試行別の実行記録と、撤去までのログオン総数の確認が必要。

## 転送判定

実機案は専用コンテナに対する [Put Blob の新規作成](https://learn.microsoft.com/en-us/rest/api/storageservices/put-blob)と[存在時に失敗する条件](https://learn.microsoft.com/en-us/rest/api/storageservices/specifying-conditional-headers-for-blob-service-operations)を使う。Block Blob の `If-None-Match: *` と `blobs/add/action` を想定する。分割、追記、上書き、自動再送は行わない。受信側で許す名前は `capture.mp4` と `evidence.json` のみ。実際の Azure で同じ制限を強制できるかは別途確認する。

| 条件 | 転送側の記録 | 回収担当の判定 |
| --- | --- | --- |
| 2点の成功応答 | `created,created` | 保存した2点の試行・版・ハッシュ・動画の整合性を検査 |
| MP4 の応答が消失 | `unknown,created` | 1件目は再送せず2件目を1回送る。保存済みの2点を検査 |
| 受領票の応答が消失 | `created,unknown` | 再送せず2点を検査 |
| 意図的に未送信 | 空の配列 | `missing`。回収を続け、録画の再生・再見積を行わない |
| 部分着、誤った応答、改変、異なる試行、重複、想定外の無応答 | 異常 | 実行を失敗扱いにし、回収を優先。成功を示す集計を作らない |

ローカルの転送は同じパイプを使う。応答消失時は対象の返答を実際に省略する。MP4 と受領票の応答を区別し、別の操作の遅延応答で成功にしない。送信側が見た結果と、受信側で省略した応答の対応も確認する。照合用の時間はこの合成試験だけの値である。

ローカルの転送では送信側と受信側が各自の開始から10秒を計り、2点で同じ期限を使う。1点の応答待ちは最大1.5秒。応答が未確認でも、残り時間があれば次のファイルを1回だけ送れる。期限に達したら次の送信を止める。読み出しが始まっていても、受信・保存・照合・応答で期限に達した転送は成功にしない。完了していない転送では今回書いた未検証分だけを片付け、照合済みの2点は保全する。各処理の前後で時間を判定するため、進行中の入出力を10秒ちょうどに打ち切る保証はない。回収の30分期限は変わらない。

## 再現と再確認

制御役の切断後の担当交代は[共有台帳と WPF の結合試験](azure-ledger.md#同じ試行で-wpf-の録画を回収する)で確認できる。主監視が生きたまま更新を止める場合に加え、[MP4 と受領票の転送の間に主監視が終了する場合](azure-ledger.md#転送の途中で主監視が終了する場合)も試す。

転送前に主監視が終了する条件は[録画転送前の交代](azure-rehearsal.md#録画転送前の交代)で指定する。この場合だけ `windows.json` の `capture.transferAt` に予備監視が引き継いだ後の転送許可時刻が入る。意図的な未送信の場合にも許可時刻は残るため、転送の成功は受領票と動画から判定する。

Windows の対話セッションと Docker Desktop で[前提条件](azure-rehearsal.md#実行する)を満たし、リポジトリ直下で実行する。以下の処理は専用の一時環境を試行ごとに作る。PC のログオンやタスクスケジューラの設定は触らない。保存と検証には固定ドライブ上の通常フォルダーを使う。共有パス、リンクやジャンクションを通る経路、新規試行の保存先の再利用は拒否する。

```powershell
dotnet build experiments/cloud-contract -c Release --no-restore
if ($LASTEXITCODE) { throw 'Build failed' }
python -B -X utf8 ops/azure_windows_test.py
if ($LASTEXITCODE) { throw 'Startup checks failed' }
python -B -X utf8 ops/azure_blob_fixture_test.py
if ($LASTEXITCODE) { throw 'Transfer checks failed' }
$base = Join-Path 'artifacts' ('dg52-windows-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $base
foreach ($case in 'normal', 'movie', 'receipt', 'missing') {
    $options = @('--windows', '--failover')
    if ($case -eq 'missing') { $options += '--withhold' }
    if ($case -in 'movie', 'receipt') { $options += @('--lose-ack', $case) }
    python -B -u -X utf8 ops/azure_rehearsal.py --output "$base/$case" @options
    if ($LASTEXITCODE) { throw "Trial failed $case" }
}
```

各試行の `Report SHA256` を別に控える。再確認の例は MP4 応答消失の試行。対象試行の出力先と照合値を指定する。

```powershell
$pin = Read-Host 'Report SHA256'
python -B -X utf8 ops/azure_rehearsal.py --output "$base/movie" --verify $pin --require-windows --require-direct
```

`rehearsal.json` から `windows.json` の照合値、初期化・転送の時刻、同じ試行・配布物と受領票への対応をたどる。MP4 の長さがデスクトップ準備から録画完了までの区間を超えた場合も保留になる。初期化の情報を持たない従来の結果は、従来の検査で再確認できる。`--require-windows` には使えない。照合値の一致だけで Azure 側での実行や観測元の真正性を保証しない。

検証時の `HOLD DG52 REHEARSAL` は終了コード2。既存の記録を保ったまま出力先と試行ごとの照合値を確認する。別の試行からファイルを補ったり、元の照合値を作り直したりしない。録画が欠けた状態での回収成功に、録画取得や再生の成功を含めない。
