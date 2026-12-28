#requires -Version 7.5
param(
    [Parameter(Mandatory)][uri]$Server,
    [Parameter(Mandatory)][string]$CertificateThumbprint,
    [Parameter(Mandatory)][securestring]$Token,
    [Parameter(Mandatory)][guid]$RequestId,
    [Parameter(Mandatory)][switch]$AllowModel
)
$ErrorActionPreference='Stop'
if (!$AllowModel -or $Server.Scheme -ne 'https' -or $Server.UserInfo -or $Server.PathAndQuery -ne '/' -or $Server.Fragment) {
    throw 'HTTPS の接続先と説明用モデルへの送信許可が必要です。'
}
$settings=@{Uri=[uri]::new($Server,'/api/integration/explanation');CertificateThumbprint=$CertificateThumbprint;Authentication='Bearer';Token=$Token;MaximumRedirection=0;ConnectionTimeoutSeconds=15}
$job=Invoke-RestMethod @settings
if (!$job.pending -or $job.requestId -ne $RequestId.ToString()) { throw '確認した説明依頼が見つかりません。送信を中止しました。' }
$OutputEncoding=[Text.UTF8Encoding]::new($false)
$reply=$job | ConvertTo-Json -Depth 10 -Compress | python -B -X utf8 "$PSScriptRoot/code_explanation.py"
if ($LASTEXITCODE -ne 0 -or !$reply -or ($reply | ConvertFrom-Json).requestId -ne $job.requestId) {throw '説明未完了'}
$result=Invoke-RestMethod @settings -Method Post -ContentType 'application/json' -Body $reply
if (!$result.received -or $result.requestId -ne $job.requestId) {throw '提出結果を確認できません'}
'説明を提出しました。'
