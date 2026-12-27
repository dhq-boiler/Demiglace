# 既存AWSアカウントで専用ロールを使う

[実証の準備](../aws-poc.md) ｜ [費用・送信条件](../cloud-trial.md)

**[専用ユーザーと照会ロールでの接続確認済み](../aws-poc.md)。** 設定済みの場合は作成手順を繰り返さない。 このフォルダーには認証情報も実アカウントIDも含めない。AWS Organizations や IAM Identity Center を有効化する必要はない。既存のIAMユーザー・ロール・CLIプロファイルを変更しない。

## 接続経路

|対象|用途|
|---|---|
|IAMユーザー `demiglace-login`|専用のコンソールログイン。MFAを登録する。長期アクセスキーは作らない。|
|CLIプロファイル `demiglace-login`|同じPCのブラウザーで [aws login](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html) を実行し、一時認証情報を取得する。|
|IAMロール `DemiglaceTrialPreflight`|専用ユーザーだけを信頼する。東京のEC2インスタンスタイプと提供状況のみを照会する。|
|CLIプロファイル `demiglace-trial`|[source_profile と role_arn](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-role.html) で上記ロールを引き受ける。セッション名は demiglace-trial-check。|

この構成では既存のEC2、ディスク、S3、請求情報の一覧取得、VMの作成・削除、IAM変更等を付与しない。提供状況はその時点の空き容量を保証しない。東京は接続確認用に限定した初期値。海外候補を含む費用比較や実機試験の承認とは別に扱う。

## 1　適用用コピーを作る

以降は将来適用する際の手順。Windows の AWS CLI v2.32.0 以上を使う。新しい PowerShell でリポジトリ直下から開始する。入力は対象の12桁のアカウントIDだけ。実値はリポジトリに書き戻さない。

```powershell
$ErrorActionPreference = 'Stop'
$id = Read-Host '試験先のAWSアカウントID（12桁）'
if ($id -cnotmatch '^[0-9]{12}$') { throw 'アカウントIDを確認' }
$base = Join-Path $HOME '.demiglace-aws'
if (Test-Path -LiteralPath $base) { throw '作成済みの設定を確認。上書き禁止' }
New-Item -ItemType Directory -Path $base | Out-Null
foreach ($name in 'login-policy.json','trust.json','preflight-policy.json','config.example') {
    $template = Get-Content -LiteralPath "docs/design/aws-iam/$name" -Raw -Encoding utf8
    $template.Replace('ACCOUNT_ID', $id) | Set-Content -LiteralPath (Join-Path $base $name) -Encoding ascii
}
```

## 2　IAM管理者が設定する

既存の管理者が試験先アカウントを確認する。名前が既に使われていたら上書きしない。以下のJSONは手順1のコピーを使う。ユーザーとロールのパスはどちらも `/` とする。

1. IAM → ユーザー → ユーザーの作成。専用ユーザー `demiglace-login` にコンソールアクセスを設定する。グループや既存の管理ポリシーを追加しない。管理者が初期パスワードとMFAの登録を安全に完了させてから利用する。パスワード変更を強制する場合は初回変更用の権限を別途確認する。アクセスキーは発行しない。
2. IAM → ロール → ロールを作成 → カスタム信頼ポリシー。 [trust.json](trust.json) のコピーを貼り付け、ロール名を `DemiglaceTrialPreflight` にする。信頼先は手順1のユーザーARNだけ。ユーザーを削除して再作成した場合は信頼関係を再確認する。
3. 作成したロールの「許可」→「許可を追加」→「インラインポリシーを作成」→ JSON で [preflight-policy.json](preflight-policy.json) を登録する。名前は `DemiglaceCatalogOnly`。この2つの[EC2照会](https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazonec2.html)に限って Resource を * とし、リージョンを制限する。
4. 専用ユーザーの「許可」に同じ方法で [login-policy.json](login-policy.json) を登録する。名前は `DemiglaceLoginOnly`。[AWSのブラウザー認証](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html) の同一PC用クライアントと専用ロールへの切替に限定している。CLIのリモートログインは対象外。追加ポリシーがないことを確認する。

## 3　専用設定でログインする

設定ごとに新しい PowerShell を使う。再開時は以下のブロックから実行する。環境変数はこのプロセス内だけに設定する。専用の空の認証ファイルを指定し、既存の共有認証ファイルを参照しない。ログインは専用ユーザーで行い、ブラウザーに残っているルートや他の利用者のセッションを選ばない。

```powershell
$ErrorActionPreference = 'Stop'
$base = Join-Path $HOME '.demiglace-aws'
if (Get-ChildItem Env: | Where-Object { $_.Name -match '^AWS_(?!_)' }) {
    throw 'AWS CLI用の環境変数を継承していない専用のシェルで実行'
}
$env:AWS_CONFIG_FILE = Join-Path $base 'config.example'
$env:AWS_SHARED_CREDENTIALS_FILE = Join-Path $base 'empty-credentials'
$env:AWS_LOGIN_CACHE_DIRECTORY = Join-Path $base 'login-cache'
$env:AWS_EC2_METADATA_DISABLED = 'true'
if (!(Test-Path -LiteralPath $env:AWS_CONFIG_FILE)) { throw '設定コピーがない' }
if (!(Test-Path -LiteralPath $env:AWS_SHARED_CREDENTIALS_FILE)) {
    New-Item -ItemType File -Path $env:AWS_SHARED_CREDENTIALS_FILE | Out-Null
}
if ((Get-Item -LiteralPath $env:AWS_SHARED_CREDENTIALS_FILE).Length -ne 0) { throw '空の認証ファイルが必要' }
```

[CLIのログイン設定](https://docs.aws.amazon.com/sdkref/latest/guide/feature-login-credentials.html) はコピーに login_session を追加する。ブラウザー認証キャッシュやCLIのロールキャッシュには一時認証情報が含まれる。自分だけがアクセスできるPCとフォルダーを使い、同期・配布・添付しない。

## 4　ログインして接続先を照合する

**以前の結果が `:root` または別のユーザーだった場合** は、手順3と同じ環境変数が設定されたシェルで `aws logout --profile demiglace-login` を実行する。失敗したら停止する。既定ブラウザーでも該当するAWSコンソールからサインアウトする。CLIのログアウトだけではブラウザーの選択は変わらない。古い認証URLは使い回さない。

同じPCの既定ブラウザーで [IAMユーザーのサインイン](https://signin.aws.amazon.com/console) を選び、対象アカウントID・IAMユーザー名 `demiglace-login` とMFAでログインする。対象ユーザーがなければ手順2を先に完了する。CLIのプロファイル名はブラウザーのユーザーを指定しない。認証時にも必ず専用ユーザーを選択する。

下のコードを **& { から最後の } まで一括で** 実行する。本人確認の失敗時はそのブロックを終了する。失敗した行より後だけを再実行しない。[GetCallerIdentity](https://docs.aws.amazon.com/STS/latest/APIReference/API_GetCallerIdentity.html) で本人とロールの両方を確認できた場合だけEC2を照会する。

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $folder = Join-Path $HOME '.demiglace-aws'
    if ($env:AWS_CONFIG_FILE -ne (Join-Path $folder 'config.example') -or
        $env:AWS_SHARED_CREDENTIALS_FILE -ne (Join-Path $folder 'empty-credentials') -or
        $env:AWS_LOGIN_CACHE_DIRECTORY -ne (Join-Path $folder 'login-cache') -or
        $env:AWS_EC2_METADATA_DISABLED -ne 'true') { throw '手順3の専用環境を確認' }
    $id = Read-Host '試験先のAWSアカウントID（12桁）'
    if ($id -cnotmatch '^[0-9]{12}$') { throw 'アカウントIDを確認' }
    function Test-DemiglaceIdentity([string] $Name, [string] $ExpectedArn) {
        $result = aws sts get-caller-identity --profile $Name --output json --no-cli-pager
        if ($LASTEXITCODE -ne 0) { throw "本人確認失敗 $Name" }
        $identity = $result | ConvertFrom-Json
        if ($identity.Account -cne $id -or $identity.Arn -cne $ExpectedArn) {
            throw "接続先不一致 $Name。処理を中止。手順4の冒頭を確認"
        }
    }
    aws login --profile demiglace-login
    if ($LASTEXITCODE -ne 0) { throw 'ログイン失敗' }
    Test-DemiglaceIdentity 'demiglace-login' "arn:aws:iam::${id}:user/demiglace-login"
    Test-DemiglaceIdentity 'demiglace-trial' "arn:aws:sts::${id}:assumed-role/DemiglaceTrialPreflight/demiglace-trial-check"
    aws ec2 describe-instance-type-offerings --profile demiglace-trial --region ap-northeast-1 --location-type region --filters Name=instance-type,Values=t3.medium --no-cli-pager
    if ($LASTEXITCODE -ne 0) { throw '提供状況照会失敗' }
}
```

専用ユーザーの確認が通った後にロール切替だけが失敗する場合は、手順2で作ったユーザーのARN・信頼ポリシー・許可ポリシー・セッション名を再確認する。ルートユーザーを信頼先に追加しない。

## 5　終了と失効

同じシェルで `aws logout --profile demiglace-login` を実行し、ブラウザーの専用ユーザーもサインアウトしてシェルを閉じる。ロールの一時認証情報は別にキャッシュされ得る。CLIの [duration_seconds](https://docs.aws.amazon.com/sdkref/latest/guide/feature-assume-role-credentials.html) は1回1800秒の要求値。ログアウトによる発行済みセッションの即時失効や、VMの自動削除は保証しない。緊急時は管理者が専用ロールのセッションを取り消し、専用ユーザーのアクセスを停止する。既存の他用途のキャッシュを一括削除しない。

実VMの試験には、起動・監視・回収用の別権限設計と[実証条件](../cloud-trial.md)の確認が必要。この照会ロールはそのまま維持する。
