# AWS 試験環境の自動作成と撤去（#50・#54）

**合成 WPF の保存操作、応答消失・中断後の回収、VM 終了前の録画保全と撤去後の再生を実機で確認した。実請求は確認待ち。** [東京での検証結果](../../docs/design/aws-poc.md#aws-recovery-results)では、保存時の例外を観測した試行と、回収のため途中で止めた試行を分けている。既存の記録を確認する場合は[オフライン照合](RECONCILIATION.md)に進む。試験環境の作成や再起動は不要。

通常の試行では、管理者が先に期間・試行回数・予算と実行モードを指定する。以降は試験を依頼した時点で空き枠を判定し、東京の一時環境を作成して、検査・証跡保全・撤去・課題への記録まで進める。毎回の管理者ログインや CloudShell 操作は不要。依頼がなければ試行を開始せず、余った枠は消化しない。

| 操作する人・機械 | 操作 | 実行できないこと |
| --- | --- | --- |
| 管理者 | [初回設定](#install)、[許可枠の発行・失効](#grant)、障害の判断 | 設定を作るだけでの自動課金試験 |
| 試験を依頼する端末 | [試行、照会、停止、再接続](#run) | 許可枠の発行、モード変更、任意のコードや起動条件の指定 |
| AWS の監視処理 | 実行前検査、起動担当への依頼、残存確認、証跡保全、削除履歴の確認 | 監視処理からの VM 再起動・新規起動、別用途の資源の代替削除 |

試験対象は固定した合成 WPF だけ。Web 本番、常駐 AI、実データ、実際の利用者の画面は対象外。[従来の単発試験](README.md)の許可、認証、試行 ID は引き継がない。機械認証の登録と**課金を許可する枠**を別に管理する。

<a id="install"></a>

## 初回だけ管理者と試験端末で準備する

### 1. 認証と配布物を決める

- 同じ AWS アカウントの東京で、この試験専用の IAM Roles Anywhere トラストアンカーを準備する。専用の発行元で `CN=demiglace-aws-trial` の端末証明書だけを発行できるよう管理し、失効・更新の手順も用意する。秘密鍵は試験端末に置く。CA の秘密鍵、管理者認証情報、長期 AWS アクセスキーを試験端末に置かない。[AWS の信頼モデル](https://docs.aws.amazon.com/rolesanywhere/latest/userguide/trust-model.html)
- 管理者は対象アカウント、東京の AZ、Amazon 発行の Windows Server 2022 Japanese Full Base の AMI ID、合成キットを確認する。対象は `t3.medium` の従量課金 1 台、暗号化 gp3 50 GiB。実機モードではこの VM だけに初期化処理と使い捨て標準ユーザーによる 1 回のサインインを許す。
- 保護された空の作業場所を使う。設定、配布物、証明書、台帳、画像を Git に登録しない。`fixture.zip` は [package_guest.py](package_guest.py) が固定した入力から生成し、二重ビルドの照合、内容、バイト数、SHA-256 を確認したものを使う。

`spec.json` の書式例。値は書き換えが必要で、このままでは検査を通らない。

```json
{
  "account": "<対象アカウントの12桁>",
  "anchor": "arn:aws:rolesanywhere:ap-northeast-1:<同じアカウント>:trust-anchor/<専用UUID>",
  "zone": "ap-northeast-1a",
  "ami": "<確認したami-から始まるID>",
  "kit": "<fixture.zipのSHA-256、小文字64桁>",
  "size": 0
}
```

### 2. ローカルで配布物を生成する

Python 3.11 以降と boto3、requests、Pillow を使用する。リポジトリ直下で PowerShell から以下を実行する。`$work` は本人だけが書き込める作業場所に設定しておく。依存パッケージの取得先は PyPI。ダウンロード済みなら生成はオフラインで行える。

```powershell
python -I -m pip --isolated download --index-url https://pypi.org/simple --disable-pip-version-check `
  --only-binary=:all: --platform manylinux_2_28_x86_64 --platform manylinux2014_x86_64 `
  --python-version 3.13 --implementation cp --abi cp313 --require-hashes `
  -r ops/aws_trial/control-requirements.txt --dest "$work/wheels"
if ($LASTEXITCODE) { throw '依存ファイルの照合に失敗' }
python -B ops/aws_trial/package_control.py "$work/spec.json" "$work/fixture.zip" "$work/wheels" "$work/release"
if ($LASTEXITCODE) { throw '配布物の生成に失敗' }
```

出力ディレクトリは毎回新しくする。`control.zip` に入るのは処理本体と固定した Linux 用依存パッケージ。`seed.json` は配布用バケット、`control.json` は制御用の構成。管理者は両テンプレート、キット、コード、`owner.py` と `spec.json` を確認し、**生成時に表示された checksums.json の SHA-256** を配布物とは別に信頼できる経路で控える。この値は許可枠に使う `Release` とは異なる。

### 3. 管理者が一度だけ制御環境を作る

ここから先の AWS 操作は別途導入を決めた後に行う。管理者は MFA で同じアカウントの `OwnerAdministrator` に切り替え、東京の管理用端末で依存ライブラリを導入済みの Python を使う。信頼済みの空ディレクトリに `release` の 7 ファイルだけを置く。実行前に次の検査を行う。管理ロールの情報を試験端末・対話・リポジトリに渡さない。

```bash
set -eu
PIN='<別に控えたchecksums.jsonのSHA-256>'
python3 -I - "$PIN" <<'PY'
from hashlib import sha256
from pathlib import Path
import json, sys
raw = Path("checksums.json").read_bytes()
if sha256(raw).hexdigest() != sys.argv[1]:
    raise SystemExit("HOLD manifest")
entries = json.loads(raw)
if set(entries) != {"owner.py", "control.json", "seed.json", "spec.json", "control.zip", "fixture.zip"}:
    raise SystemExit("HOLD files")
for name, checksum in entries.items():
    file = Path(name)
    if file.is_symlink() or sha256(file.read_bytes()).hexdigest() != checksum:
        raise SystemExit("HOLD checksum")
print("Verified owner bundle")
PY
python3 -I owner.py --sha256 "$PIN" install
```

`install` は対象とロールを照合し、`DG50-Control-Files` と `DG50-Control` を作る。配布ファイルはバージョンを固定する。中断したら、同じ配布物を確認して同じ手順で再開できる。既存の異なるテンプレートやバージョン、機械設定は上書きしない。更新と廃止は管理者が別途判断する。

- 残すものは配布物と証跡の非公開バケット、DynamoDB 台帳、専用ロール、Roles Anywhere プロファイル、Lambda、Step Functions。保存などの費用は試行がなくても発生し得る。台帳とバケットには保持設定があり、制御環境の削除だけで消えない。
- 試行ごとに作成・撤去するものは専用 VPC、サブネット、経路、セキュリティグループ、S3 ゲートウェイ、受け渡しバケットとそのポリシー、実機モードの VM・ディスク・通信インターフェース。試行用テンプレートには IAM、任意の実行コード、VM の定義を含めない。削除時に照合する識別用タグは対象に直接設定する。[CloudFormation のタグ伝播](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-properties-resource-tags.html)

### 4. 端末に専用の認証を配置する

試験端末の `~/.demiglace-aws-auto/` に、管理者が生成した `machine.json` と次の形式の `identity.json` を置く。`owner.py` や管理者用の認証は不要。実行用ユーザーだけが読み書きできるよう Windows の ACL を制限する。Linux では秘密鍵を本人所有・権限 `0600` とする。ヘルパーは配布元とハッシュを確認した [AWS の署名ヘルパー](https://docs.aws.amazon.com/rolesanywhere/latest/userguide/credential-helper.html) を使う。

```json
{
  "helper": "C:/<専用フォルダー>/aws_signing_helper.exe",
  "sha256": "<署名ヘルパーの確認済みSHA-256>",
  "certificate": "C:/<専用フォルダー>/client.pem",
  "privateKey": "C:/<専用フォルダー>/client.key"
}
```

端末は 15 分の一時認証を取得し、アカウントと機械ロールを照合する。許可された呼び出し先は `DG50-Control-Request` だけ。既存の照会用ユーザーや別用途の AWS 認証への切り替えは行わない。鍵が失われたら許可枠を失効させ、機械の認証を停止し、回収を確認してから再発行する。


<a id="grant"></a>

## 人が期間・回数・予算を決める

管理者は上と同じ検証済みディレクトリで `python3 -I owner.py --sha256 "$PIN" ledger` を実行し、`busy`、`committed`、`other` と現在の許可枠を確認する。初回の台帳には版番号だけがある。ほかのドッグフーディング試験との排他と、許可期間中の費用の見通しが立たなければ発行しない。

`window.json` の記入例。日付・ID・金額は例であり、実行許可ではない。`reservedExclusively` は事実を確認した人だけが `true` に変更する。

```json
{
  "id": "<新しい小文字16進数32桁>",
  "release": "<machine.jsonのRelease>",
  "mode": "rehearsal",
  "asOf": "YYYY-MM-DDT09:00:00+09:00",
  "start": "YYYY-MM-DDT09:05:00+09:00",
  "end": "YYYY-MM-DDT11:05:00+09:00",
  "through": "YYYY-MM-DDT11:05:00+09:00",
  "count": 3,
  "perAttempt": 150,
  "budget": 400,
  "otherYen": 200,
  "reservedExclusively": false
}
```

| 項目 | 判定 |
| --- | --- |
| `id` と `release` | 新しい許可 ID と審査済みの版。端末から書き換え不可。同じ ID は再発行できない。 |
| `mode` | `rehearsal` は実際に隔離環境を作り、VM 起動の権限検査と撤去まで行う。**AWS 費用が発生し得る**。`wpf` だけ VM の起動も許す。 |
| `recoveryDrill` | 通常は項目を省く。[応答消失と中断後の回収試験](#recovery-drill)でだけ、管理者が予行の受領記録と次の試行 ID を指定する。 |
| `asOf` と `through` | 3 社の試験費を確認した日時は登録時点から 15 分未満。見通しは `end` までを含む。 |
| `start` と `end` | 秒単位、タイムゾーン必須。登録と同じ日本時間の月内。開始を含み終了を含まない。開始が登録時点より 15 分以上前の枠は不可。受付には回収込みで 30 分以上の残りが必要。 |
| `count` | 1〜3,000 回。1 回ずつ直列に処理し、保留の試行があれば次を止める。 |
| `perAttempt` と `budget` | 円単位の正整数。1 回 500 円以下、許可総額 3,000 円以下。受付ごとに `perAttempt` 全額と 1 回を消費する。見積超過・中止・予行・応答不明でも自動返却しない。 |
| `otherYen` | 当月の AWS・Azure・Google Cloud のドッグフーディング試験費で、当台帳の `committed` に含めていない分の上限。従来の試験、未確定・予約分、制御環境や証跡保管の費用も加味する。別用途の Lightsail や S3 は含めない。 |
| `reservedExclusively` | 他の試行が稼働中・未回収でなく、期間中も別経路で並行起動しないことを人が確認した印。他社の請求・稼働 API には接続しない。 |

例では 150 円ずつ 2 回で 300 円を確保する。3 回目は総額 400 円に収まらないため、回数の残りが 1 回でも受け付けない。同月の別枠に替えても `committed` と `otherYen` の月内最大値を維持し、新しい許可総額との合計が 3,000 円を超えたら拒否する。**台帳は見積もりと予約額による受付制限**。実際の請求額を保証できない。為替の変動、障害で残った資源や制御環境の継続費は別に照合し、余裕がなくなったら直ちに失効させる。

```bash
python3 -I owner.py --sha256 "$PIN" grant window.json
python3 -I owner.py --sha256 "$PIN" ledger
```

- 登録だけでは試行を開始しない。登録応答を受け取れなければ `ledger` で ID・条件・残額を照合する。
- 期間の途中で止めるには `python3 -I owner.py --sha256 "$PIN" revoke <許可ID>`。新規受付とこれからの起動を止め、進行中の回収は続ける。送信済みの処理があるときは台帳で撤去まで確認する。
- 内容を変更するときは旧枠を失効させるか期限切れを待ち、`busy` が空になってから新しい ID で発行する。古い試行を新しい枠へ移さない。翌月の自動継続はない。

<a id="run"></a>

## 依頼から課題記録まで

通常の予行と WPF 操作には次の `run` を使う。回収試験の専用枠では [`recovery_drill.py` の手順](#recovery-drill)に進む。

試験端末で Python 3.11 以降、boto3、requests、Pillow、PowerShell 7.5 以降と、本人専用の[自己開発用接続](../../docs/self-development.md)を用意する。録画版では FFmpeg と ffprobe も実行できることを事前に確認する。依頼元は**新しい試験を依頼するときだけ**試行 ID を発行し、依頼と一緒に保管する。再接続時は同じ ID を使う。許可 ID と試行 ID は別の値。

```powershell
# 初回の試験依頼だけで実行する。既存の試行には同じ ID を指定する。
$job = [guid]::NewGuid().ToString('N')
python -B ops/aws_trial/machine.py run $job
```

`run` は有効な許可枠を取得し、試行 ID・許可 ID・版を `jobs/<試行ID>.json` に記録してから送信する。許可を特定したいときは `--grant <許可ID>` を追加する。端末の設定場所を変えるときは全操作に同じ `--folder <専用ディレクトリ>` を指定する。

| 必要な操作 | コマンド（`$job` は保管した試行 ID） |
| --- | --- |
| 現状だけを照会 | `python -B ops/aws_trial/machine.py status $job` |
| 切断後の再接続、画像・録画・課題記録の再取得 | `python -B ops/aws_trial/machine.py sync $job` |
| その試行の停止と回収 | `python -B ops/aws_trial/machine.py stop $job` |

1. 許可原本・失効記録を確認し、回数・費用・専有枠と試行記録を同じ [DynamoDB トランザクション](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis-iam.html) で確保する。競合時は片方だけ受け付ける。
2. AWS の [Step Functions](https://docs.aws.amazon.com/step-functions/latest/dg/connect-stepfunctions.html) で監視を先に起動する。監視が進行中の試行だけ別の処理に準備と起動を依頼する。手元の PC は監視と回収に不要。
3. AWS 公開単価、東京の S3 範囲、ECB 為替から再試算する。条件不足や試算超過なら環境を作らない。許可の有効性、版、起動先、回収権限、分離、機種の許可・不許可、合成キットを再確認する。
4. 受付から 4 分以内に一時環境の作成を要求する。起動は受付から 10 分未満、監視が確認した条件が 90 秒未満の間だけ。作成・起動・終了・孤立ディスク削除・スタック削除は意図を先に台帳に保存する。応答がなくても同じ操作を再送しない。ポーリングと再照合で判定する。
5. 通常終了時は VM・試行・検体に対応した結果を確認し、専用保管先に退避する。読み戻した内容の SHA-256 を終了要求と一緒に記録する。停止、権限失効、安全検査の失敗、受付後 24 分 30 秒のいずれかでは退避を待たず回収に移る。対象を識別した場合だけ VM の終了、必要時は孤立した元のディスクの削除を要求する。後で結果を発見しても、終了前の退避を確認できなければ試行の判定は未確認とする。
6. 残存ゼロを 30 秒以上離して 2 回確認する。終了前に退避した結果があればハッシュを照合する。検査済みの各一時オブジェクトの削除直前と残存ゼロの確認後に、専用保管先の受領記録と退避した結果を再照合する。スタック ID、作成時の内容、[削除履歴](https://docs.aws.amazon.com/AWSCloudFormation/latest/APIReference/API_DescribeStacks.html)、[操作トークン](https://docs.aws.amazon.com/AWSCloudFormation/latest/APIReference/API_StackEvent.html)を照合する。名前の消失だけでは完了にしない。
7. 端末は試行の結果、確保額、残存確認、削除履歴を内部コメントにまとめる。録画版の予行と実機は #54、旧版の試行は #50 に記録する。画像・動画・認証情報は投稿しない。PC 停止後は同じ試行 ID で `sync` する。課題の完了、PMO 判定、一般公開は行わない。

### 合成 WPF の録画を確認する（#54）

[東京での実機検証](../../docs/design/aws-poc.md#aws-movie-results)では、保管した MP4 を撤去後に読み戻し、保存操作と例外検出の位置を照合した。再生だけを確認する場合は[保存済みの資料](RECONCILIATION.md)を使う。

**対象は合成アプリの保存ボタンと試験用の表示だけ。** [録画用キット](../../experiments/aws-guest/Guest.cs)は対象のプロセス、ウィンドウ、コントロールを照合し、WPF の描画データを直接記録する。デスクトップ、他のウィンドウ、音声は収録しない。別ウィンドウを重ねても対象が変わらないことを検査する。試験では保存操作で想定した例外を検出することが成功条件の一つ。

| 段階 | 確認する内容 |
| --- | --- |
| 作成 | 起動、重ね合わせ、保存直前、例外検出の各場面を2回ずつ描画する。360 × 216、無音の H.264 MP4 に8フレームを収め、実測した表示間隔を使う。 |
| 退避 | 監視役は試行とキットを照合し、[録画の検査](wpf_movie.py)で全8フレームと操作時刻を確認する。専用保管先から読み戻した結果のハッシュを、VM の終了要求前に記録する。`protectedAt` はこの記録の時刻で、録画時刻ではない。 |
| 撤去 | 30秒以上離して残存ゼロを2回確認し、一時環境を削除する。期限回収では録画の到着を待たない。終了前の退避を確認できない試行は録画成功に数えない。 |
| 再生 | 端末が保管先から読み戻したデータを再検査し、ffprobe と FFmpeg で末尾まで復号する。操作時刻、再生時間、フレーム数、MP4 と画像の SHA-256 を照合する。 |

確認後の `jobs/<試行ID>/` には `capture.mp4`、`1.png` ～ `4.png`、`proof.json` が残る。試行 ID・許可 ID・版は隣の `<試行ID>.json` で照合する。取得中断や復号エラーの場合は保存済みの証跡を残し、原因を解消して同じ ID で `sync` する。古い計画の PNG 4枚だけの結果は、その版の条件で検査する。単発実証の旧手順は録画を送信しない。

回収済みで最終判定が `unconfirmed` の場合、端末は画像や動画を取得せず、未確認の結果を課題に記録する。録画が届いていても終了要求前の退避を確認できなければ同じ扱いになる。[月次照合](RECONCILIATION.md)では `billing.pendingMovies` で未着と事前保全未確認を区別できる。引当を残し、録画の合否と精算は保留する。

<a id="recovery-drill"></a>

### 起動の成功応答を失った後に同じ試行へ復帰し、中断して回収する

この試験では東京で **Windows 1 台を 1 回起動する**。EC2 が成功を返したときだけ、起動担当の SDK 内でその応答を破棄する。通信回線と AWS 側の監視を維持し、端末では制御用の Python プロセスだけを再起動する。

1. 管理者は同じ配布版の直前の予行が `closed` / `dry-run` で、起動・中断・保留がなく、残存ゼロを 30 秒以上離して 2 回確認し、期限内に削除できたことを照合する。`machine.py status` の予行結果から `job` と `receipt` を控える。
2. 予行枠を終了し、[許可枠の手順](#grant)で実機用の新しい ID と予算を決める。`mode` は `wpf`、`count` は 1、`budget` は `perAttempt` と同額にする。`window.json` に次の項目を加えて登録する。試行 ID と許可 ID は別々に発行する。

```json
{
  "recoveryDrill": {
    "job": "<今回の試行ID、小文字16進数32桁>",
    "rehearsal": "<直前の予行の試行ID>",
    "receipt": "<予行の受領記録のSHA-256、小文字16進数64桁>"
  }
}
```

試験端末で `$job` に今回の試行 ID、`$grant` に実機用の許可 ID を設定する。設定場所を変更した場合は毎回同じ `--folder` を指定する。

| 順番 | 操作と判定 |
| --- | --- |
| 1. 枠を照合 | `python -B ops/aws_trial/recovery_drill.py check $job --grant $grant` は枠だけを読み取る。残額・期限は受付時にも検査する。 |
| 2. 1 回だけ開始 | `python -B ops/aws_trial/recovery_drill.py begin $job --grant $grant` だけが新しい試行を依頼する。送信前に記録を保存し、応答破棄、監視側による VM・ディスク・通信インターフェースの特定、回収権限の確認が揃うと端末に復帰用の記録を同期して終了コード `71` で終了する。 |
| 3. 直ちに復帰 | `71` の場合だけ別プロセスで `python -B ops/aws_trial/recovery_drill.py resume $job --grant $grant` を実行する。再起動前後の試行・枠・資源の照合値が一致したら中断を 1 回要求し、回収を見届ける。 |
| 4. 通信断後の照合 | `python -B ops/aws_trial/recovery_drill.py observe $job --grant $grant` で同じ試行を追跡する。起動や中断を再送しない。回収と課題記録の状況も確認する。 |
| 5. 保存した記録を再検査 | `python -B ops/aws_trial/recovery_drill.py verify $job --grant $grant` は `jobs/` に保存した同じ試行の記録を照合する。現在の端末証明書や AWS 接続は不要。 |

応答が不明なときは `begin` を再実行せず、記録を残して `observe` で照合する。起動要求から 120 秒経っても必要な記録が揃わず端末が監視中なら、安全のため中断を要求する。端末が戻らなくても AWS の独立監視は回収を続ける。

回収試験は `PASS recovery drill` で合格。中断を理由に回収を開始し、残存ゼロ 2 回、受領記録、一時環境の削除を受付から 30 分以内に確認する。意図的に中断した WPF 操作の結果は `unconfirmed` のまま扱う。復帰記録がない場合や期限で自動回収された場合は、撤去できても回収試験の合格には含めない。

### 起動前に止まったときの見方

一時環境の作成が完了したら、監視役が次の順に検査する。予行でも同じ検査を通す。権限拒否や対象の不一致があれば、起動担当への依頼を止めて回収に移る。対象の識別や残存確認ができない間は削除せず、試行枠も解放しない。

| 検査 | 合格条件 | 拒否時の記録例 |
| --- | --- | --- |
| 残存資源 | 試行に属する VM やディスクがなく、専用 VPC に既存の接続がない | `inventory-denied`、`foreign-interface` |
| 回収権限 | VM 終了とディスク削除の各操作で、自分の試行だけ許可、別の試行は拒否。操作・対象・判定が一致し、不足や未取得の結果がない | `recovery-simulation-denied`、`recovery-policy` |
| 回収役への切り替え | 監視役が試行タグを付け、合成 ID に対象を限定したセッションを実際に取得できる。ここで終了・削除は要求しない | `recovery-assume-denied` |
| 起動役への切り替え | 監視の許可後、起動担当が同じ試行のタグとネットワーク条件で起動役のセッションを取得できる | `launch-assume-denied` |

監視役が通信の一時障害や呼び出し制限を検出すると、`lastCheck` に検査ごとの `-unavailable` を残し、受付から 10 分未満の間だけ再確認する。検査中に 10 分に達しても起動を許可しない。`fault` は停止理由、`lastCheck` は直近の一時障害であり、復旧後も履歴に残る。端末の `status` と保全した受領記録で照合できる。SDK の例外本文は記録しない。起動担当への依頼は再送しない。

[IAM の判定結果](https://docs.aws.amazon.com/IAM/latest/APIReference/API_EvaluationResult.html)では資源別の判定がある場合にその ARN も照合する。権限シミュレーションだけでは、実際に回収役へ切り替えられることまでは確認できない。[セッションタグ](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_session-tags.html)を渡すため、回収役と起動役の信頼ポリシーは `sts:AssumeRole` と `sts:TagSession` の両方で呼び出し元とタグを制限する。[STS の対応する条件キー](https://docs.aws.amazon.com/service-authorization/latest/reference/list_sts.html)に従い、セッション名と試行タグの一致は `sts:AssumeRole` だけで検査する。

初回版の `closed` / `not-started` には停止した検査名が残らない。予行の成功には数えない。修正版の適用には制御環境と端末の版の更新が必要で、初回設定の再実行や使用済みの許可枠の再利用はしない。

<a id="guest-diagnostics"></a>

### Windows のどこで停止したかを確認する

`guest-failed` のときは課題の `stage`、タスクの結果、`Guest.exe` の終了値、アプリの到達点を順に読む。VM の回収結果は別に確認する。

たとえば `task-exit` でタスクが `0x00041306`、到達点が `unknown` なら、タスクの強制終了を示す値が残り、アプリの入口は未確認。プロセスが `seen` なら少なくとも実行ファイルの起動は観測できている。`unseen` の場合、短時間で終了した可能性も残る。プロセス欄がない旧記録からは、起動の有無を判断できない。

停止原因は `observation.reason` から調べる。`limit` は時間超過、`request` は停止要求、`terminated` は理由不明の強制終了。たとえば `durationMs` が61,017、`firstReadyMs` が68,000なら、プロセスの実行時間は約61秒、終了候補を観測したのは開始要求の68秒後。時刻の差には起動と照会の遅れが含まれる。終了値や経過時間だけでは停止原因は決まらない。

| 診断欄 | 読み方 |
| --- | --- |
| `taskObserved` | 従来との互換用。`observation.running` と `observation.recent` のどちらかが真なら真。 |
| `observation.running` / `recent` | それぞれスケジューラで `Running` を観測したか、最終実行時刻が開始要求の2秒前から照会時点までに入ったか。 |
| `observation.firstReady` | 開始要求から、今回の実行を確認して初めて終了候補の `Ready` を観測するまで。`early` は5秒以内、`middle` は5秒超55秒未満、`near` は55秒以上66秒未満、`late` は66秒以上、`none` は未観測。実行中・未実行を示す結果は除く。 |
| `observation.process` | 試行専用パス、対話セッション、開始時刻が合う `Guest.exe` を照合。`seen` は観測済み、`unseen` は未観測、`unavailable` は照合不能、`ambiguous` は複数一致。 |
| `observation.processExit` | 同じプロセスのハンドルを保持し、終了を確認できた場合だけ16進数8桁で記録。未取得時は省略。 |
| `observation.session` | 観測終了時の試験ユーザーのシェルを起動前と照合。`same` は同一セッション、`different` は別セッション、`absent` は未検出、`unknown` は不明。途中の切断や再接続の有無は判断できない。 |
| `observation.reason` | Windows のタスク履歴から確認できた停止・失敗理由。照会時に履歴が無効なら `disabled`、取得不能なら `unavailable`、該当なしは `none`、今回の実行と照合できなければ `unmatched`。旧版は履歴無効も `unavailable`。 |
| `runtime.history` | `kept` は開始前から有効で変更なし、`restored` は一時的に有効化して復元を確認、`failed` は復元未確認。 |
| `runtime.limitSeconds` / `cleanupStop` | 登録後に読み戻した制限は120秒。観測終了後、撤去のために停止要求を出した場合だけ `cleanupStop` が真。 |
| `runtime.firstReadyMs` / `maxPollGapMs` | 開始要求から初回の終了候補までと、タスク照会の最大間隔（最初の照会までを含む）。単位はミリ秒。 |
| `runtime.lastAliveMs` / `exitSeenMs` / `durationMs` | 開始要求から最後に生存を観測するまで、最初に終了を観測するまで、OS が記録したプロセスの開始から終了まで。いずれもミリ秒。取得できたものだけ記録。 |
| `runtime.moduleRead` / `modules` | DLL の照会状態は `none`（未観測）、`ok`（照会済み）、`partial`（一部照会不能）、`unavailable`（照会不能）。`modules` は開始要求から各 DLL を初めて確認するまでのミリ秒。 |
| `checkpoint` | `entry`（アプリ入口）→ `rendered`（初回描画）→ `save-requested`（保存ボタンの呼び出し）→ `exception`（想定した例外を1回検出）→ `receipt`（結果票完成）のうち、順番に確認できた最後の地点。`unknown` は記録なし、`invalid` は検証不能。 |
| `exitCode` | 最終観測が `Ready` のときの [LastTaskResult](https://learn.microsoft.com/en-us/windows/win32/taskschd/registeredtask-lasttaskresult)。上位ビットや先頭のゼロを保って16進数8桁で保存し、課題では `0x` を付ける。取得できなければ省略し「未取得」と表示する。 |

[合成アプリ](../../experiments/aws-guest/Guest.cs)は試行 ID と到達順を示す最大37バイトのファイルを新規作成し、各地点でディスクに書き出す。[初期化処理](guest.ps1)は今回の ID と順番が一致する場合だけ最後の地点を返す。失敗時は試行・VM・キットの照合情報、失敗判定、工程名に、タスク開始要求が通った場合だけ `diagnostic` を添える。生の記録ファイル、利用者名、パス、例外本文、途中の画像は送らない。

#### 起動から結果票までの時間

タスクの実行制限を120秒に設定する。Microsoft の[実行時間制限の仕様](https://learn.microsoft.com/en-us/windows/win32/api/taskschd/nf-taskschd-itasksettings-get_executiontimelimit)では、要求に応じて開始したタスクは制限の適用外。そこで開始要求から130秒以内に終了と結果票を確認する。アプリ内の合成操作は従来どおり60秒以内。期限までに監視130秒、後片付けと返送60秒、独立回収330秒を確保できるよう、残り520秒以下なら開始しない。

開始直後の2秒間は最短50ミリ秒間隔でプロセスを探し、その後も未検出なら約2秒ごとに照合する。対象のハンドルを取得後、タスクの照会間にも約500ミリ秒間隔で読み込みを調べる。試行専用のアプリ配置先にある `hostfxr.dll`（`fxr`）、`hostpolicy.dll`（`policy`）、`coreclr.dll`（`clr`）、`clrjit.dll`（`jit`）、`Guest.dll`（`guest`）、`PresentationFramework.dll`（`wpf`）、`wpfgfx_cor3.dll`（`graphics`）だけを照合する。短時間の読み込みを見逃すことがある。`guest` まで確認できても `Main` への到達は `checkpoint` で判断する。

#### 試験専用 VM のタスク履歴

今回の試行と VM、使い捨て利用者、タスクの実行者と操作を照合後、`Microsoft-Windows-TaskScheduler/Operational` が無効のときだけ一時的に有効にして再照会する。開始失敗や例外を含め、変更を試みた場合は終了処理で無効に戻して再照会する。既存のイベントは消去しない。もともと有効な場合は設定を書き換えない。手元の端末では模擬試験だけを使う。

開始要求以降の試行専用タスクを最大32件まで照合する。開始記録（100 または 110）と同じ実行 ID について、103 はタスク開始失敗、203 は対象アクションの開始失敗、327 はバッテリー移行、328 はアイドル終了、329 は時間超過、330 は停止要求。111 だけで分かるのは強制終了まで。記録が多すぎる場合や実行 ID・理由の混在は `unmatched` とする。イベント本文、プロセス ID、コマンドライン、DLL 一覧は送らない。撤去で停止が必要なら、観測結果を確定してから実行者と操作を再照合し、該当するタスクだけを停止・削除して消失を確認する。

新しい試行計画は `progressRequired`、`observationRequired`、`runtimeRequired`、`movieRequired` を有効にする。成功にはタスク結果ゼロ、観測した対象プロセスの終了、`receipt` への到達、従来の結果票・時刻・画像4枚の検査、取得できた観測内容との整合、変更した履歴設定の復元と後片付けの確認が必要。旧計画の診断欄がない証跡も照合できる。未取得の値を推測で補ったり、既に登録した課題記録を再投稿したりしない。

| 工程 | 読み方 |
| --- | --- |
| `task-window` / `task-history` | 時間不足またはタスク履歴の有効化が確認できず、起動を見送り。 |
| `task-history-rollback` / `task-history-restore` | 開始要求の成立が未確認の段階、または成立後に履歴設定の復元を確認できなかった。成功画像は送らない。 |
| `task-start` / `task-not-run` / `task-timeout` | 開始要求の失敗、待機期限で未実行、期限内に終了や結果票を確認できない状態。開始直後の未実行は確定扱いにしない。 |
| `cleanup` | 専用タスクの削除や使い捨て利用者の無効化などを確認できなかった。履歴の復元結果も確認する。 |
| `task-path` / `task-access` | Windows がファイル・パスの不在またはアクセス拒否を報告。アプリ内のどの操作かは断定できない。 |
| `task-exit` | 個別の工程に対応しない非ゼロの結果。新しい試行では終了値と到達点を併せて読む。 |
| `task-conflict` | タスク結果がゼロで結果票があっても、複数のプロセスが一致、実プロセスが非ゼロで終了、または同じ実行の停止・失敗記録あり。成功画像は送らない。 |
| `app-progress-write` / `task-progress` | 到達点の書き込みに失敗したか、正常終了の値を得ても結果票完成までの記録を検証できなかった。 |
| `app-start` / `app-target` / `app-render` | 合成アプリに到達。WPF 初期化、対象の特定、描画・PNG 変換のいずれかで停止。 |
| `app-overlay` / `app-isolation` / `app-guard` | 同名ウィンドウの重なり、重ねる前後の描画一致、対象変更時の収録停止を検査。 |
| `app-save` / `app-exception` | 保存操作の呼び出し、または想定どおりの例外が 1 回だけ発生したかの検査で停止。 |
| `app-output-exists` / `app-output-denied` | 出力先の衝突またはファイル作成の拒否。既存の画像・結果票は上書きしない。 |
| `app-frame-write` / `app-receipt-write` / `app-shutdown` | 画像の書き込み、結果票の書き込み、アプリ終了のいずれかで停止。 |
| `task-receipt` / `result-steps` / `result-frames` | 正常終了後に結果票がない、時刻などの内容が不正、画像の読み取りや形式の検査に失敗。 |

出力先に書けない場合も工程を識別できるよう、合成アプリは工程別の終了値を返す。[既知の値の説明](guest_stages.py)は調査の手がかりとして表示する。同じ数値をプロセスが独自に返せるため、原因の断定には使わない。[タスクの状態値](https://learn.microsoft.com/en-us/windows/win32/taskschd/task-scheduler-error-and-success-constants)、[Win32 エラー](https://learn.microsoft.com/en-us/windows/win32/debug/system-error-codes--0-499-)から変換した [HRESULT](https://learn.microsoft.com/en-us/windows/win32/api/winerror/nf-winerror-hresult_from_win32)、[NTSTATUS](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-erref/596a1078-e883-4972-9bbc-49e60bebca55)、[CLR の例外](https://learn.microsoft.com/en-us/shows/inside/e0434352)を参照する。

次に適用するときは合成キット、制御環境、端末の読み取り処理を同じ版にそろえる。旧版の結果はそのまま照合できる。更新や再試行には別途許可が必要。

### 停止、保留、障害からの復帰

| 表示・症状 | 対処 |
| --- | --- |
| `closed` / `observed` | 合成画面の操作と回収を確認。請求は別に照合する。 |
| `closed` / `dry-run` | 予行と撤去を確認。実機結果は未判定。 |
| `guest-failed`、`unconfirmed`、`late` | 失敗段階、証跡の不足、30 分超過を分けて扱う。実証成功に含めない。 |
| `hold`、`check-status`、通信断 | 同じ ID で `status` と `sync`。新規 ID でやり直さない。受付済みで監視開始の応答だけが失われた場合は同じ実行名で照合する。 |
| `report-pending`、`local-conflict` | 端末側の接続・保存済み画像を確認して `sync`。既存の異なる画像は上書きしない。 |
| 試行 ID の記録を失った | 管理者が `ledger` の `busy` と試行記録を照合する。AWS の監視は PC 上のファイルに依存しない。 |

`machine.py` の終了コードは確認済みの `observed` または `dry-run` の終了時だけ 0。`status` で進行中の場合も 2 になるため、表示された `phase` を確認する。AWS の監視は回収確認のため最長 40 分動く。30 分以降は新たな有料試行の時間に充てない。

未解決のまま監視が終了したら、管理者が台帳、スタック ID、イベント、タグ、対象 ID と残存状態を照合する。原因を解消して `python3 -I owner.py --sha256 "$PIN" recover <試行ID>` を実行する。まず停止を記録し、回収と確認だけを再開する。結果不明の起動や削除を繰り返さない。別の資源を検出したとき、不正な証跡や未確認の削除履歴が残るときは自動解除しない。台帳の手動消去や一括削除で進めない。

<a id="offline"></a>

## 合成試験

AWS 認証も管理ロールも不要。Python のテスト環境に boto3、requests、Pillow、PyYAML を用意し、リポジトリ直下で実行する。SDK 呼び出しと課題書き込みは模擬し、実機の認証、IAM の実効判定、Windows 起動、実課金は扱わない。

```powershell
python -B -X utf8 -m unittest discover -s ops/aws_trial -p "automation*_test.py" -v
python -B -X utf8 ops/aws_trial/wpf_movie_test.py -v
python -B -X utf8 ops/aws_trial/stack_test.py -v
python -B -X utf8 ops/aws_trial/operator_test.py -v
powershell.exe -NoProfile -NonInteractive -File ops/aws_trial/guest_stage_test.ps1
```

Windows の対話セッションでは `python -B -X utf8 ops/aws_trial/operator_test.py --build-fixture` で現在の合成アプリを検査できる。.NET 10 用の Windows デスクトップ開発環境、ローカルの NuGet パッケージ、PowerShell 7.5 以降を使う。別々の一時フォルダーで 2 回ビルドし、配布物の一致、4 枚の画像と8フレームの録画、操作時刻、出力先の衝突・拒否を確認する。次に[試験専用の画面](guest_faults.ps1)で対象の取り違え、描画の不一致、例外の種類や発生元の相違、保存要求直後の異常終了で最後の到達点が残ることを検証する。タスク登録、再起動、AWS への接続は行わない。

| 観点 | 試験内容 |
| --- | --- |
| G1 初回設定と分離 | 配布物・認証元・対象照合、設定中断、他用途の保護、回収権限とセッションタグ |
| G2 許可枠と検査失敗 | 月境界、期間端、残額、失効、上限、競合、再使用拒否、一時障害からの復旧と拒否時の停止 |
| G3 作成と起動 | 監視の先行、正負の権限検査、599 秒と 600 秒の境界、1 台、成功応答だけの破棄、ロールバック |
| G4 回収 | PC 切断、中断要求の応答消失と再送防止、期限、証跡の読み戻し、孤立ディスク、未知の資源の保全 |
| G5 再接続 | 別プロセスでの復帰、対象の取り違え、削除履歴、保留の再発、機密を含まない課題記録、画像の照合 |
