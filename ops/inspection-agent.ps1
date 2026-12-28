#requires -Version 7.5
param([Parameter(Mandatory)][uri]$Server,[Parameter(Mandatory)][string]$CertificateThumbprint,
      [Parameter(Mandatory)][securestring]$Token,[Parameter(Mandatory)][guid]$Issue,
      [Parameter(Mandatory)][guid]$RequestId,[Parameter(Mandatory)][switch]$AllowModel)
$ErrorActionPreference='Stop'
if (!$AllowModel -or $Server.Scheme -ne 'https' -or $Server.UserInfo -or $Server.PathAndQuery -ne '/' -or $Server.Fragment) {
    throw 'HTTPS の接続先と選択した原文の送信許可が必要です。'
}
$settings=@{CertificateThumbprint=$CertificateThumbprint;Authentication='Bearer';Token=$Token;MaximumRedirection=0
    ConnectionTimeoutSeconds=15;Method='Post';ContentType='application/json; charset=utf-8'}
$OutputEncoding=[Text.UTF8Encoding]::new($false)
$target=@{issue=$Issue;requestId=$RequestId}
$job=Invoke-RestMethod @settings -Uri ([uri]::new($Server,'/api/integration/inspection/get')) -Body ($target|ConvertTo-Json)
if ($job.issue -ne $Issue -or $job.requestId -ne $RequestId) { throw '対象が一致しません。' }
$reply=$job|ConvertTo-Json -Depth 6 -Compress|python -B -X utf8 "$PSScriptRoot/inspection_agent.py"
if ($LASTEXITCODE -ne 0 -or !$reply) {
    $reply=($target+@{failed=$true;findings=@()})|ConvertTo-Json -Compress
}
Invoke-RestMethod @settings -Uri ([uri]::new($Server,'/api/integration/inspection/answer')) -Body $reply
