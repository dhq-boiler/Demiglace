# バックアップと復元

## 課題を共有する場合

「プロジェクト・課題・メンバー」で課題を開き、詳細の下にある「課題と手順（JSON）」または「報告書（Markdown）」を選ぶ。編集中の内容は保存してから出力する。ダウンロード時に所属・閲覧権・機密区分を再確認する。古い版を指定すると 409 になるので、詳細を更新してから出力し直す。

JSON の形式は demiglace.issue.v1。保存済みの課題、自由記述の手順、確定した手順の全版（publishedRecipes）、環境、期待値と実測、関連 ID、コメント、閲覧可能な添付情報を含む。共有の手順案と手動の試行履歴は暗号化バックアップの対象で、課題 JSON には含めない。Markdown は報告用。どちらも添付本体を含まず、復元には使えない。**出力は平文**なので、外部共有前に本文や手順中の秘密値を確認する。

## 試験予算に送信履歴の不一致が表示された場合

全案件の新規模擬予約と手動変更を停止している。試験予算から試行 ID、見積、状態、期限と予約額を記録し、DB、vault、dispatch_log の3ボリュームを保全する。照合ファイルを削除したり、古い DB に合わせて再生成したりしない。送信側の操作記録、独立監視側の記録、バックアップの取得時刻を突き合わせ、一致する保存一式を隔離環境に復元する。送信の有無が確定できない場合は再送しない。[検出範囲と検査方法](design/cloud.md#模擬送信後の巻き戻し検出)も参照。

暗号化アーカイブに収録されるのは `dispatch_log` の履歴全体のハッシュであり、履歴ファイルは含まない。調査が必要な場合は元のボリュームを別途保全する。履歴の不一致が残るアーカイブでも課題は復元できるが、模擬送信の操作は停止したままになる。履歴自体を消して停止を解除しない。今回の版へ更新する場合は Web と初期化用コンテナで同じ `dispatch_log` を使用する。

[Docker 外の照合](design/cloud.md#docker-外の模擬送信履歴との照合)を有効にした場合は、照合サービス側の `history.db` も別に保全する。通常のアーカイブには含まれない。接続先、証明書の期限と相互の登録内容、サービスの稼働を確認する。停止中は同じ DB で再起動する。照合側だけが先に進んでいる場合は応答喪失も考えられる。初期化や設定解除で回避せず、一致する保存一式が見つかるまで送信を停止する。

## Windows Kit の配布を再開する場合

正式なバックアップから復元した後の初回起動時、Web は復元ごとの確認 ID を SilverHamu に記録する。以前に照合済みだったバックアップでも改めて確認が必要。確認中は Windows Kit の取得ボタンを新規発行時に隠し、起動用 ZIP と本体の配布を停止する。通常の端末登録と課題閲覧は継続できる。

1. システム管理者が別保管の失効記録を [署名鍵の照会 API](design/aws-desktop.md#配布用署名鍵の失効交代) と照合する。バックアップ取得後に失効した指紋は再登録する。復元環境での再登録の時刻・操作者は元と異なるため、元の記録も残す。
2. 承認済みの配布物、公開鍵、署名台帳をマウントし、`GET /api/projects/kit-signers` で `recovery.id` と `current` を読む。`current` が独立して確認した現行の指紋と一致し、失効済み一覧にないことを確認する。
3. `POST /api/projects/kit-signers/confirm-recovery` に下記の項目を JSON で送る。システム管理者のみ実行できる。

| 項目 | 入力 |
| --- | --- |
| id | 今回の recovery.id |
| signer | 承認済みの公開鍵の SHA-256 指紋 |
| revoked | 別保管の全失効指紋の配列。0件を確認した場合だけ空配列 |
| checkedExternalRecords | 別保管記録との照合が完了した場合だけ true |

4. 成功時の確認者、時刻、指紋、失効一覧のハッシュを保管する。ハッシュの入力は各指紋を大文字化し、昇順に連結した ASCII バイト列。失効一覧は順不同で照合する。重複・欠落・余分な指紋、旧確認 ID、失効中の署名鍵、確認の再送は 409。応答を失った場合は照会 API で同じ確認 ID の記録を確認する。

**別保管の記録自体が最新かどうかは管理者が確認する。** 復元した DB の照会結果だけを転記すると、バックアップ取得後の失効を見落とす。別保管記録がない場合は配布を停止したままにする。ボリュームの直接差し戻しや、旧版が既に復元処理を完了した環境には自動停止が適用されない。

## ホストごと移行する場合

ホスト管理者がリポジトリ直下で実行する。全プロジェクトの機密情報を含む。復元先に同じ版のソース、Docker Compose、Linux コンテナ、Python 3.11 以降と cryptography を用意する。試験時は Windows の Python 3.11、cryptography 46.0.3 を使用した。コンテナ内でアーカイブを扱うため python:3.12-slim-bookworm も必要。Docker の標準のプロジェクト別ボリューム構成を使用する。

```powershell
python -m pip install cryptography
docker pull python:3.12-slim-bookworm
```

### 1. 初回だけ鍵を作る

保存先の例はホストのユーザーフォルダーと専用のバックアップドライブ。実環境のアクセス制限されたパスに合わせて変更する。鍵とアーカイブは別々に保管する。鍵を紛失すると復号できない。Windows では保存先フォルダーのアクセス権を事前に確認する。

```powershell
$key = Join-Path $HOME 'demiglace.bkey'
python ops/backup.py keygen --key $key
```

### 2. 復元点を採取する

**実行中はサービスが一時停止する。** 利用者に停止時間を知らせ、他の管理コマンドや並行バックアップを止めておく。元環境の Web・Worker・SilverHamu が起動中であることを確認する。プロジェクト名は docker compose ls で確認する。

```powershell
$archive = Join-Path 'D:\Backups' ("demiglace-" + (Get-Date -Format yyyyMMdd-HHmmss) + ".dgb")
python ops/backup.py create --project demiglace --archive $archive --key $key
python ops/backup.py verify --archive $archive --key $key
docker compose ps
```

Web と Worker を止め、所属・鍵の指紋・検査用ファイル・有効な添付の復号結果と SHA-256 を照合する。次に DB を停止し、SilverHamu の DB ファイル、証跡検査ファイル、添付、添付用 data.key、存在する場合は模擬送信の照合ファイル rehearsal.head とファイルごとの SHA-256 一覧をまとめる。ホストには AES-256-GCM で暗号化したストリームを書き出す。完了後にサービスを再起動し、認証に成功した場合だけ最終ファイル名を付ける。上限は約60 GiB。出力先にはハードリンク対応のファイルシステムを使う。

停止中の異常終了時は docker compose ps で状態を確認し、必要なら docker compose start --wait で再開する。残った .partial は成功した復元点として使わない。verify は暗号化アーカイブの認証のみを行う。実際に復元して初めて DB と添付の対応を確認できる。

### 3. 別環境の新しいプロジェクトに復元する

同じ版のソースとアーカイブを用意し、復元鍵を別経路で準備する。下記の変数は復元先で設定する。**既存環境への上書きは禁止**。復元成功後も元環境は削除しない。

```powershell
$key = Join-Path $HOME 'demiglace.bkey'
$archive = 'D:\Backups\移行対象のファイル.dgb'
$env:DEMIGLACE_PORT = '5189'
python ops/backup.py restore --project dg-restored --archive $archive --key $key
if ($LASTEXITCODE -ne 0) { throw '復元失敗。起動しないでください。' }
docker compose -p dg-restored up --build --wait
docker compose -p dg-restored logs web | Select-String 'Verified'
docker compose -p dg-restored ps
```

復元は認証後に新しいボリュームを作り、各ファイルを再読込して SHA-256 を照合する。途中で失敗した場合はそのプロジェクトを起動せず、新しい名前で再試行する。初回 Web 起動時にも DB と添付を再検査する。DB 接続トークンと HTTPS 証明書は新規生成する。[接続確認手順](operations.md#local-https) の compose にも -p dg-restored を付ける。

復元時点の個人キーのダイジェストと所属が復活する。復元点より後に退任した人や失効したキーがある場合、公開前に失効・再発行する。保存期限は元の絶対時刻を維持する。期限の過ぎた添付は配信せず、削除処理を再開する。初回起動時に、登録端末・ペアリングコード・連携キーを失効させる。端末と連携先は再登録する。待機中の予約は復元停止（`restored`）、実行途中の試行群は解放確認待ち（`blocked`）となり、自動で再送しない。旧端末の実行と後処理を確認するまで再実行しない。

### 4. 復元を試験する

```powershell
python -X utf8 ops/recovery_test.py
```

使い捨ての Compose プロジェクトを2つ使用する。誤った鍵、改変、上書きの拒否、復元点より後の入力の除外、権限、監査履歴、添付、JSON と Markdown の出し分けを検査する。

2026-12-26 に Docker Desktop から同一 PC の WSL Ubuntu 上の独立した rootless Podman にも復元した。復元先の別ストレージで4ファイルを照合し、Web・Worker・DB の起動、手順、コメント、権限、監査、添付内容と権限外の拒否を確認した。Podman 向けは restore --engine podman でボリュームを作成できる。試験では個別にコンテナを起動した。2026-12-27 に別の物理マシン上の Docker Engine でも初回復元と再起動後の照合に合格した。

### 5. A01 の復元元と照合先を分ける

合成データ専用。元の PC のリポジトリ直下で実行する。保存先にはアクセス制限した未作成のディレクトリを指定する。試験用の Compose 環境を作成し、データ投入後にコンテナを再作成して内容を照合する。暗号化バックアップの検査後に元の試験環境を撤去する。

```powershell
$case = Join-Path $HOME ('a01-' + [guid]::NewGuid().ToString('N'))
python -X utf8 ops/a01.py prepare $case
```

- 復元先で同じ版のアプリと依存イメージを用意し、手順3に従い試験専用の新規プロジェクトへ復元する。アーカイブは `snapshot.dgb`、復元鍵は `recovery.key`。鍵は別経路で渡す。`expected.json` には試験用の個人キーが含まれるため元の PC に保管する。試験フォルダー全体の転送やバージョン管理への追加は避ける。
- 復元先から公開証明書 `/vault/server.pem` のみを信頼できる管理経路で取得し、元の PC の試験フォルダーに `target.pem` として保存する。SSH ポート転送などで元の PC のループバックから復元先の HTTPS ポートへ接続する。下記ではローカル側を 5238 とする。

```powershell
python -X utf8 ops/a01.py probe $case --port 5238 --pem (Join-Path $case 'target.pem')
```

元の証明書との相違、Worker、課題・コメント・確定版・下書き・試行履歴・権限の一致、機密添付の内容、直接 URL とエクスポートの制限、旧連携キーと端末の失効、復元停止した予約を確認する。成功後にコンテナを再作成し、同じ証明書を使って再照合できる。試験用の転送を終了し、試験専用プロジェクトと試験用の鍵・照合ファイルを撤去する。判定記録にはキーや接続情報を含めない。

[2026-12-27 の検証記録](acceptance-a01.md)
