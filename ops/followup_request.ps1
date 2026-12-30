#requires -Version 7.5
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$base=Join-Path $env:LOCALAPPDATA 'Demiglace'
$project=[guid](Get-Content -LiteralPath "$PSScriptRoot/agent.json" -Raw | ConvertFrom-Json).project
if ($project -eq [guid]::Empty -or $PSScriptRoot -ne [IO.Path]::GetFullPath((Join-Path $base "followup/$project"))) {
    throw 'Unbound followup runner'
}
$thumb=(Get-Content -LiteralPath (Join-Path $base 'owner.thumbprint') -Raw).Trim()
if ($thumb -cnotmatch '^[0-9A-Fa-f]{40}$') { throw 'Invalid certificate thumbprint' }
$cert=Get-Item -LiteralPath "Cert:\CurrentUser\My\$thumb"
$token=(Get-Content -LiteralPath "$PSScriptRoot/runner.dpapi" -Raw).Trim() | ConvertTo-SecureString
$uri="https://demiglace.dhq-boiler.dev/api/projects/$project/followup-runner"
$body=[Console]::In.ReadToEnd()
$result=Invoke-RestMethod $uri -Method Post -Certificate $cert -Authentication Bearer -Token $token -MaximumRedirection 0 -TimeoutSec 18 -ContentType 'application/json; charset=utf-8' -Body $body -SkipHttpErrorCheck -StatusCodeVariable status
if ($status -in 401,403) { exit 8 }
if ($status -eq 409) { exit 9 }
if ($status -ne 200) { exit 1 }
$result | ConvertTo-Json -Depth 10 -Compress -EscapeHandling EscapeNonAscii
