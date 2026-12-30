#requires -Version 7.5
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$base=Join-Path $env:LOCALAPPDATA 'Demiglace'
$settings=Get-Content -LiteralPath "$PSScriptRoot/agent.json" -Raw | ConvertFrom-Json
$project=[guid]$settings.project
if ($project -eq [guid]::Empty -or $settings.language -cne 'en' -or
    $PSScriptRoot -ne [IO.Path]::GetFullPath((Join-Path $base "translation/$project"))) {
    throw 'Unbound translation runner'
}
$thumb=(Get-Content -LiteralPath (Join-Path $base 'owner.thumbprint') -Raw).Trim()
if ($thumb -cnotmatch '^[0-9A-Fa-f]{40}$') { throw 'Invalid certificate thumbprint' }
$cert=Get-Item -LiteralPath "Cert:\CurrentUser\My\$thumb"
$token=(Get-Content -LiteralPath "$PSScriptRoot/runner.dpapi" -Raw).Trim() | ConvertTo-SecureString
$uri="https://demiglace.dhq-boiler.dev/api/projects/$project/translation-runner"
$body=[Console]::In.ReadToEnd()
$response=Invoke-WebRequest $uri -Method Post -Certificate $cert -Authentication Bearer -Token $token -MaximumRedirection 0 -TimeoutSec 18 -ContentType 'application/json; charset=utf-8' -Body $body -SkipHttpErrorCheck
if ($response.StatusCode -in 401,403) { exit 8 }
if ($response.StatusCode -eq 409) { exit 9 }
if ($response.StatusCode -ne 200) { exit 1 }
# Date-like issue titles must reach the translator verbatim.
[Console]::Write($response.Content)
