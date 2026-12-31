#requires -Version 5.1
param([switch]$LoadImages)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$root = Split-Path -Parent $PSScriptRoot
$manifest = Join-Path $root 'SHA256SUMS'
if (!(Test-Path -LiteralPath $manifest -PathType Leaf)) { throw 'Run this from an extracted evaluation ZIP.' }
$files = @{}
foreach ($entry in Get-ChildItem -LiteralPath $root -Force -Recurse) {
    if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected link in release.' }
    if ($entry.PSIsContainer) { continue }
    $name = $entry.FullName.Substring($root.Length + 1).Replace('\','/')
    if ($name -cne 'SHA256SUMS') { $files.Add($name, $entry.FullName) }
}
foreach ($name in 'LICENSE','README.md','compose.yaml','images.tar','images.json','ops/backup.py','ops/volume_archive.py') {
    if (!$files.ContainsKey($name)) { throw "Missing $name" }
}
foreach ($line in Get-Content -LiteralPath $manifest -Encoding Ascii) {
    if ($line -cnotmatch '^([a-f0-9]{64})  (.+)$' -or !$files.ContainsKey($Matches[2])) {
        throw 'Missing, duplicate or malformed checksum entry.'
    }
    $name = $Matches[2]
    if ((Get-FileHash -LiteralPath $files[$name] -Algorithm SHA256).Hash -ne $Matches[1]) {
        throw "Checksum mismatch for $name"
    }
    $files.Remove($name)
}
if ($files.Count) { throw 'Use a fresh, empty directory. Unexpected files found.' }
$images = Get-Content -Raw -LiteralPath (Join-Path $root 'images.json') -Encoding UTF8 | ConvertFrom-Json
$roles = @('app','database','init','backup')
$refs = @($images.PSObject.Properties)
if ($refs.Count -ne $roles.Count) { throw 'Expected four release images.' }
$tag = $null
foreach ($ref in $refs) {
    if ($ref.Name -cnotmatch '^demiglace-local/([a-z]+):(rc-[a-f0-9]{12})$') { throw 'Invalid image reference.' }
    if (!$tag) { $tag = $Matches[2] }
    if ($Matches[1] -cnotin $roles -or $Matches[2] -cne $tag) { throw 'Inconsistent image set.' }
    $roles = @($roles | Where-Object { $_ -cne $Matches[1] })
    if ($ref.Value -cnotmatch '^sha256:[a-f0-9]{64}$') { throw 'Invalid image ID.' }
}
Write-Output "PASS files $tag"
if (!$LoadImages) { return }

if ($env:COMPOSE_FILE -or $env:COMPOSE_ENV_FILES) { throw 'Use a shell without Compose overrides.' }
if ($env:DOCKER_HOST -and $env:DOCKER_CONTEXT) { throw 'Ambiguous Docker engine.' }
$endpoint = $env:DOCKER_HOST
if (!$endpoint) {
    $endpoint = docker context inspect --format '{{.Endpoints.docker.Host}}'
    if ($LASTEXITCODE) { throw 'Cannot inspect Docker context.' }
}
if ($endpoint -cnotmatch '^(npipe:////\./pipe/|unix:///)') { throw 'Select a local Docker engine.' }
$present = @(docker image ls --no-trunc --filter "reference=demiglace-local/*:$tag" --format '{{.Repository}}:{{.Tag}} {{.ID}}')
if ($LASTEXITCODE) { throw 'Cannot check existing Docker tags.' }
foreach ($ref in $refs) {
    foreach ($line in $present) {
        $existingName, $existingId = $line -split ' ', 2
        if ($existingName -ceq $ref.Name -and $existingId -cne $ref.Value) {
            throw "An existing Docker tag points to a different image. Stopped before loading $existingName"
        }
    }
}
docker load -i (Join-Path $root 'images.tar')
if ($LASTEXITCODE) { throw 'Could not load Docker images.' }
foreach ($ref in $refs) {
    $identity = docker image inspect --format '{{.Os}} {{.Architecture}} {{.Id}}' $ref.Name
    if ($LASTEXITCODE -or $identity -cne "linux amd64 $($ref.Value)") { throw "Unexpected image $($ref.Name)" }
}
Write-Output "PASS images $tag"
