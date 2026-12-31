# Demiglace ローカル評価版

**単一PCでの評価用。一般公開の判定は保留中。** 人手による調査時間の30%短縮は未計測。クラウド実行、任意のアプリの自動操作、本番運用は対象外。既存環境への上書きやインターネット公開を避け、合成データで試す。

## 1　新規導入

Windows x64、PowerShell と Docker Desktop のローカル Linux コンテナを使用する。信頼する作成者から別途得た SHA-256 と `Get-FileHash -LiteralPath .\配布ファイル名.zip` を照合し、一致した場合だけ空のフォルダーに展開する。ZIP は未署名。同梱のハッシュだけでは発行者を確認できない。以下は展開直後のフォルダーで実行する。

```powershell
docker context show
docker compose ls -a
docker volume ls --filter name=demiglace-eval_
```

Docker が別の端末を指している場合、または既に `demiglace-eval` のコンテナやボリュームがある場合は新規導入を中止する。他の Compose 設定や環境ファイルを混ぜない。次のコマンドで展開内容を検査してから4個のイメージを読み込む。`-LoadImages` を省略するとファイル検査だけを行う。

```powershell
.\ops\verify-local-release.ps1 -LoadImages
```

`PASS files` と `PASS images` に同じ版が表示されたら次に進む。検査は初回専用で、起動後に保存した証明書も追加ファイルとして検出する。

| 検査で停止した箇所 | 次に確認すること |
|---|---|
| ファイルの不足・不一致・余分なファイル | ZIP のハッシュを再確認し、新しい空のフォルダーに展開する。 |
| Docker の接続先・Compose の上書き | ローカルの Docker Desktop を選び、別案件の `COMPOSE_FILE` や `COMPOSE_ENV_FILES` を使っていないシェルでやり直す。 |
| 同名タグのイメージが異なる | 既存のイメージを残したまま停止する。元の評価版と混在していないか確認する。 |

各コマンドが失敗したらその時点で停止する。以下では既定の5188番と分けて5198番を使用する。新しいシェルでも環境変数を再設定する。

```powershell
$env:DEMIGLACE_PORT='5198'
docker compose -p demiglace-eval up -d --no-build --pull never --wait
docker compose -p demiglace-eval ps
docker compose -p demiglace-eval exec -T web cat /vault/server.pem | Set-Content -Encoding ascii demiglace-local.pem
curl.exe --cacert demiglace-local.pem https://127.0.0.1:5198/api/status
docker compose -p demiglace-eval exec web dotnet Demiglace.dll user create-admin alice
```

この版では初回のシステム管理者を `user create-admin alice` で作る。一般利用者には `user create bob` を使う。既存の利用者をシステム管理者に指定する場合だけ `user promote alice` を使い、解除には `user demote alice` を使う。昇降格では個人キーを再発行しない。プロジェクトの参加権限は別に管理する。

Web、Worker、SilverHamu が healthy、init の終了コード0が正常。自己署名証明書は取り出した公開証明書と照合する。個人キーは秘密として管理し、[プロジェクト画面](https://127.0.0.1:5198/members.html)でログインする。プロジェクトを作成し、課題を登録する。監査人を招待するときは兼任させない。監査記録は必要に応じて環境外へ保全する。利用条件は同梱の `LICENSE`（Demiglace、MIT）と `vendor/SilverHamu.LICENSE` を参照する。

## 2　Windows 端末の登録（任意）

Python 3.11 と依存パッケージが必要。pip の取得先は別途用意する。環境管理者が「Windows 端末の登録・事前検査」で登録コードを発行し、次の pair の入力欄に貼る。コードは5分間・1回限り。端末IDを控え、利用終了時は画面で失効する。

```powershell
python -m pip install -r runner/requirements.txt
python runner/device.py pair --server https://127.0.0.1:5198 --cert demiglace-local.pem --name 開発機
```

課題管理には登録不要。自動再生は同梱の保存例外サンプルのみ。専用デスクトップ、日本語UI、96 DPI、.NET 10、VS 2026 Community の Exp、vs-mcp、展開先と同じ親にある Unofficial-VS-MCP/scripts が必要。録画は libx264 対応の ffmpeg と ffprobe、AI調査は別途ローカルモデルと許可設定が必要。これらは同梱しない。Kata Pro、実音声・GPU、スクリーンリーダーの音声は未検証。Kudaki のフォーカス試験で単発失敗の記録あり。

## 3　停止・バックアップ・復旧

通常停止は `docker compose -p demiglace-eval stop`、再開は `docker compose -p demiglace-eval start --wait`。ボリュームを削除しない。退避には Python 3.11、cryptography、同梱の補助イメージが必要。全プロジェクトを一時停止するので他の操作を終えてから実行する。鍵は初回のみ作成し、バックアップと分離保管する。ファイル名は採取ごとに変える。

```powershell
python -m pip install cryptography==46.0.3
$key = Join-Path $HOME 'demiglace-eval.bkey'
$archive = Join-Path $HOME 'demiglace-001.dgb'
python ops/backup.py keygen --key $key
python ops/backup.py create --project demiglace-eval --archive $archive --key $key
python ops/backup.py verify --archive $archive --key $key
```

同じPCでの復旧確認には、導入済みのフォルダーとイメージをそのまま使う。別のPCでは同じ版を空のフォルダーに展開し、第1節の検査とイメージの読み込みまで行う。新しいシェルでは `$key` と `$archive` に保管済みの鍵とバックアップのパスを指定する。鍵は再作成しない。

復元先の `dg-eval-restored` が未使用であることを確認する。元の環境を残し、課題・添付・権限の照合が済むまで復元先で端末を動かさない。各コマンドが失敗したらそこで停止し、失敗した復元先を再利用しない。

```powershell
python ops/backup.py restore --project dg-eval-restored --archive $archive --key $key
$env:DEMIGLACE_PORT='5199'
docker compose -p dg-eval-restored up -d --no-build --pull never --wait
docker compose -p dg-eval-restored ps
docker compose -p dg-eval-restored logs web | Select-String 'Verified'
```

復元先では証明書が新規発行される。`docker compose -p dg-eval-restored exec -T web cat /vault/server.pem | Set-Content -Encoding ascii restored.pem` で新しい証明書を取り出し、照合する。端末、登録コード、連携キーは失効するので再登録する。復元時点の個人キーと所属が戻るため、その後の退任・失効を再確認し、必要なキーを無効化する。待機中の予約は停止する。復元時点の個人キーで https://127.0.0.1:5199/members.html に接続する。verify はアーカイブ認証のみ。起動に失敗したらポート競合、Docker の空き容量、`docker compose -p dg-eval-restored logs` を確認する。ログや鍵を公開しない。
