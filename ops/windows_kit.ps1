#requires -Version 5.1
param(
    [Parameter(Mandatory)][string]$Archive,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$ExpectedDigest,
    [switch]$Smoke,
    [switch]$ToolsOnly
)
$ErrorActionPreference='Stop'
if (![Environment]::Is64BitProcess) { throw 'Requires Windows x64 PowerShell' }
Add-Type -AssemblyName System.IO.Compression.FileSystem
$hash=[Security.Cryptography.SHA256]::Create()
$stream=[IO.File]::OpenRead((Resolve-Path -LiteralPath $Archive).Path)
$root=$null
$previous=@{}
try {
    $actual=[BitConverter]::ToString($hash.ComputeHash($stream)).Replace('-','')
    if ($actual -ne $ExpectedDigest) { throw 'Archive digest mismatch' }
    $path=Join-Path ([IO.Path]::GetTempPath()) ('dg-kit-'+[guid]::NewGuid().ToString('N'))
    $root=(New-Item -ItemType Directory -Path $path).FullName
    [IO.Compression.ZipFile]::ExtractToDirectory($stream.Name,$root)
    $entries=@{}
    foreach ($line in [IO.File]::ReadAllLines("$root\SHA256SUMS")) {
        if ($line -cnotmatch '^([0-9a-f]{64})  ([a-zA-Z0-9_.+/-]+)$') { throw "Invalid manifest line $line" }
        $entries.Add($Matches[2],$Matches[1])
    }
    foreach ($file in [IO.Directory]::EnumerateFiles($root,'*','AllDirectories')) {
        $name=$file.Substring($root.Length+1).Replace('\','/')
        if ($name -ceq 'SHA256SUMS') { continue }
        $inputFile=[IO.File]::OpenRead($file)
        try { $digest=[BitConverter]::ToString($hash.ComputeHash($inputFile)).Replace('-','') }
        finally { $inputFile.Dispose() }
        if (!$entries.ContainsKey($name) -or $digest -ne $entries[$name]) {
            throw "Unexpected or corrupt file $name"
        }
        $entries.Remove($name)
    }
    if ($entries.Count) { throw 'Incomplete package' }
    $settings=@{
        PATH="$root\python;$root\media;$root\dotnet;$env:SystemRoot\System32;$env:SystemRoot;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
        DOTNET_ROOT="$root\dotnet"
        DOTNET_ROOT_X64="$root\dotnet"
        DOTNET_MULTILEVEL_LOOKUP='0'
        DOTNET_STARTUP_HOOKS=$null
        DOTNET_ADDITIONAL_DEPS=$null
    }
    foreach ($key in $settings.Keys) {
        $previous[$key]=[Environment]::GetEnvironmentVariable($key)
        [Environment]::SetEnvironmentVariable($key,$settings[$key])
    }
    Push-Location -LiteralPath $root
    try {
        foreach ($tool in 'python\python.exe','media\ffmpeg.exe','media\ffprobe.exe','dotnet\dotnet.exe') {
            $command=Get-Command ([IO.Path]::GetFileName($tool)) -CommandType Application | Select-Object -First 1
            if ($command.Source -ne "$root\$tool") { throw "Wrong tool $tool" }
        }
        if ($ToolsOnly) {
            if ($Smoke) { throw 'Select either tools or desktop smoke' }
            & "$root\python\python.exe" -B -X utf8 -c 'from PIL import Image, ImageChops; import aws_recorder'
            if ($LASTEXITCODE) { throw 'Missing Python dependencies' }
            $runtimes=& "$root\dotnet\dotnet.exe" --list-runtimes
            foreach ($framework in 'Microsoft.NETCore.App','Microsoft.WindowsDesktop.App','Microsoft.AspNetCore.App') {
                if ($runtimes -notcontains "$framework 10.0.16 [$root\dotnet\shared\$framework]") {
                    throw "Missing isolated runtime $framework"
                }
            }
            & "$root\media\ffmpeg.exe" -nostdin -v error -f lavfi -i 'color=size=64x64:rate=2:duration=1' -c:v libx264 "$root\probe.mp4"
            if ($LASTEXITCODE) { throw 'Synthetic encoding failed' }
            $codec=& "$root\media\ffprobe.exe" -v error -show_entries stream=codec_name -of csv=p=0 "$root\probe.mp4"
            if ($LASTEXITCODE -or $codec -ne 'h264') { throw 'Synthetic probe failed' }
            Write-Output 'PASS isolated tools and H264'
            return
        }
        $check=& "$root\ops\aws_session_test.ps1" -PreflightOnly
        $check | ConvertTo-Json -Compress
        if (!$check.DesktopOwner -or @($check.Missing | Where-Object {$_ -ne 'standard Windows account outside Administrators'}).Count) {
            throw 'Missing replay prerequisites'
        }
        if ($Smoke) {
            & "$root\python\python.exe" -B -X utf8 "$root\ops\smoke.py"
            if ($LASTEXITCODE) { throw 'Capture failed' }
        }
    } finally { Pop-Location }
} finally {
    foreach ($key in $previous.Keys) { [Environment]::SetEnvironmentVariable($key,$previous[$key]) }
    $stream.Dispose()
    $hash.Dispose()
    if ($root) { [IO.Directory]::Delete($root,$true) }
}
