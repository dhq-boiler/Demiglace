#requires -Version 7.5
param([Parameter(Mandatory)][uri]$Server,[Parameter(Mandatory)][string]$CertificateThumbprint,
      [Parameter(Mandatory)][securestring]$Token,[Parameter(Mandatory)][switch]$AllowModel,
      [ValidatePattern('^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$')][string]$Language='en',
      [ValidateRange(1,500)][int]$MaxItems=1)
$ErrorActionPreference='Stop'
if (!$AllowModel -or $Server.Scheme -ne 'https' -or $Server.UserInfo -or $Server.PathAndQuery -ne '/' -or $Server.Fragment) {
    throw 'HTTPS の接続先と公開翻訳に対する送信許可が必要です。'
}
$settings=@{CertificateThumbprint=$CertificateThumbprint;Authentication='Bearer';Token=$Token;MaximumRedirection=0
    ConnectionTimeoutSeconds=15;Method='Post';ContentType='application/json; charset=utf-8'}
$OutputEncoding=[Text.UTF8Encoding]::new($false)
$endpoint=[uri]::new($Server,'/api/integration/translation/public/')
for($n=0; $n -lt $MaxItems; $n++){
    $job=Invoke-RestMethod @settings -Uri ([uri]::new($endpoint,'claim')) -Body (@{language=$Language}|ConvertTo-Json)
    if(!$job.available){break}
    if($job.language -cne $Language -or !$job.originals.Count -or !([guid]$job.requestId)) {throw '翻訳対象を確認できません。'}
    $reply=$job|ConvertTo-Json -Depth 6 -Compress|python -B -X utf8 "$PSScriptRoot/translation_agent.py"
    $failed=$LASTEXITCODE -ne 0 -or !$reply
    if(!$failed){
        # The Python pipe uses ASCII escapes for Windows consoles. Send compact UTF-8 over HTTPS.
        $json=ConvertFrom-Json -InputObject $reply -AsHashtable -DateKind String | ConvertTo-Json -Depth 6 -Compress
        $reply=[Text.Encoding]::UTF8.GetBytes($json)
        $failed=$reply.Length -gt 2MB
    }
    if($failed){
        $reply=@{language=$Language;requestId=$job.requestId;failed=$true}|ConvertTo-Json -Compress
    }
    $result=Invoke-RestMethod @settings -Uri ([uri]::new($endpoint,'answer')) -Body $reply
    if (!$result.accepted -or $failed) {throw '翻訳を停止しました。管理画面で結果を確認してください。'}
    Write-Output "管理者の確認待ち $($n+1)"
}
