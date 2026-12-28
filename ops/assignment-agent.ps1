#requires -Version 7.5
param(
    [Parameter(Mandatory)][uri]$Server,
    [Parameter(Mandatory)][string]$CertificateThumbprint,
    [Parameter(Mandatory)][securestring]$Token,
    [Parameter(Mandatory)][ValidateRange(1,100)][int]$MaxJobs,
    [Parameter(Mandatory)][ValidateRange(1,1440)][int]$Minutes,
    [Parameter(Mandatory)][switch]$AllowModel
)
$ErrorActionPreference='Stop'
if (!$AllowModel -or $Server.Scheme -ne 'https' -or $Server.UserInfo -or $Server.PathAndQuery -ne '/' -or $Server.Fragment) {
    throw 'HTTPS の接続先と担当課題の送信許可が必要です。'
}
$settings=@{CertificateThumbprint=$CertificateThumbprint;Authentication='Bearer';Token=$Token;MaximumRedirection=0
    ConnectionTimeoutSeconds=15;Method='Post';ContentType='application/json; charset=utf-8'}
$OutputEncoding=[Text.UTF8Encoding]::new($false)
$end=[datetime]::UtcNow.AddMinutes($Minutes)
$claimed=0
while ($claimed -lt $MaxJobs -and [datetime]::UtcNow -lt $end) {
    $job=Invoke-RestMethod @settings -Uri ([uri]::new($Server,'/api/integration/assignment/claim')) -Body '{}'
    if (!$job.available) { Start-Sleep -Seconds 15; continue }
    $claimed++
    $reply=$job | ConvertTo-Json -Depth 5 -Compress | python -B -X utf8 "$PSScriptRoot/assignment_agent.py"
    if ($LASTEXITCODE -ne 0 -or !$reply) {
        $reply=@{issue=$job.issue;requestId=$job.requestId;report='着手分析を作成できませんでした。実行環境と利用枠を確認してください。自動再試行は保留中です。'} | ConvertTo-Json -Compress
    }
    $data=$reply | ConvertFrom-Json
    if ($data.issue -ne $job.issue -or $data.requestId -ne $job.requestId) { throw '対象が一致しません。' }
    $null=Invoke-RestMethod @settings -Uri ([uri]::new($Server,'/api/integration/assignment/report')) -Body $reply
    "Reported #$($job.number) v$($job.revision)"
}
