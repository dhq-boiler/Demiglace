#requires -Version 7.5
param(
    [Parameter(Mandatory)][uri]$Server,
    [Parameter(Mandatory)][string]$CertificateThumbprint,
    [Parameter(Mandatory)][securestring]$Token,
    [Parameter(Mandatory)][switch]$AllowModel
)
$ErrorActionPreference='Stop'
if (!$AllowModel -or $Server.Scheme -ne 'https' -or $Server.UserInfo -or $Server.PathAndQuery -ne '/' -or $Server.Fragment) {
    throw 'HTTPS の接続先と、分析用モデルへの送信許可が必要です。'
}
$endpoint=[uri]::new($Server,'/api/integration/document-impact')
$settings=@{Uri=$endpoint;CertificateThumbprint=$CertificateThumbprint;Authentication='Bearer';Token=$Token;MaximumRedirection=0;ConnectionTimeoutSeconds=15}
$request=Invoke-RestMethod @settings
if (!$request.pending) { '依頼なし'; return }
$OutputEncoding=[Text.UTF8Encoding]::new($false)
$reply=$request | ConvertTo-Json -Depth 10 -Compress | python -B -X utf8 "$PSScriptRoot/document_impact.py"
if ($LASTEXITCODE -ne 0 -or !$reply -or ($reply | ConvertFrom-Json).requestId -cne $request.requestId) {throw '分析未完了'}
$result=Invoke-RestMethod @settings -Method Post -ContentType 'application/json' -Body $reply
if (!$result.received -or $result.requestId -cne $request.requestId) {throw '提出結果を確認できません'}
'影響分析を提出しました。'
