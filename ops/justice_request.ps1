param([switch]$Dedicated)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$folder=Join-Path $env:LOCALAPPDATA 'Demiglace'
if ($Dedicated) {
    & (Join-Path $folder 'justice/justice_identity.ps1')
    $thumb=(Get-Content -LiteralPath (Join-Path $folder 'justice/worker.thumbprint') -Raw).Trim()
    if ($thumb -cnotmatch '^[0-9A-Fa-f]{40}$') { throw 'Invalid certificate thumbprint' }
} else {
    $thumb=(Get-Content (Join-Path $folder 'owner.thumbprint') -Raw).Trim()
}
$cert=Get-Item "Cert:\CurrentUser\My\$thumb"
$token=(Get-Content (Join-Path $folder 'justice\runner.dpapi') -Raw).Trim() | ConvertTo-SecureString
$uri='https://demiglace.dhq-boiler.dev/api/projects/54b779ea-27e8-411b-bd8a-d13e743e1b62/review-runner'
$body=[Console]::In.ReadToEnd()
$result=Invoke-RestMethod $uri -Method Post -Certificate $cert -Authentication Bearer -Token $token -MaximumRedirection 0 -TimeoutSec 18 -ContentType 'application/json' -Body $body -SkipHttpErrorCheck -StatusCodeVariable status
if ($status -eq 409) { exit 9 }
if ($status -ne 200) { exit 1 }
$result | ConvertTo-Json -Depth 16 -Compress -EscapeHandling EscapeNonAscii

