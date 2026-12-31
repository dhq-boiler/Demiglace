param([switch]$Dedicated,[guid]$Project='54b779ea-27e8-411b-bd8a-d13e743e1b62')
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$folder=Join-Path $env:LOCALAPPDATA 'Demiglace'
if ($Dedicated -or (Test-Path -LiteralPath (Join-Path $folder 'justice/worker.sid')) -or
    (Test-Path -LiteralPath (Join-Path $folder 'justice/worker.thumbprint'))) {
    $cert=& (Join-Path $folder 'justice/justice_identity.ps1') -PassThru
} else {
    $thumb=(Get-Content (Join-Path $folder 'owner.thumbprint') -Raw).Trim()
    if ($thumb -cnotmatch '^[0-9A-Fa-f]{40}$') { throw 'Invalid certificate thumbprint' }
    $cert=Get-Item -LiteralPath "Cert:\CurrentUser\My\$thumb"
}
$keyFolder=Join-Path $folder 'justice'
if ($PSBoundParameters.ContainsKey('Project')) {
    if ($Project -eq [guid]::Empty -or $Project -eq '54b779ea-27e8-411b-bd8a-d13e743e1b62') { throw 'Invalid product project' }
    $keyFolder=Join-Path $keyFolder "projects/$Project"
}
$token=(Get-Content -LiteralPath (Join-Path $keyFolder 'runner.dpapi') -Raw).Trim() | ConvertTo-SecureString
$uri="https://demiglace.dhq-boiler.dev/api/projects/$Project/review-runner"
$body=[Console]::In.ReadToEnd()
$result=Invoke-RestMethod $uri -Method Post -Certificate $cert -Authentication Bearer -Token $token -MaximumRedirection 0 -TimeoutSec 18 -ContentType 'application/json' -Body $body -SkipHttpErrorCheck -StatusCodeVariable status
if ($status -in 400,413,422) { exit 8 }
if ($status -eq 409) { exit 9 }
if ($status -ne 200) { exit 1 }
$result | ConvertTo-Json -Depth 16 -Compress -EscapeHandling EscapeNonAscii

