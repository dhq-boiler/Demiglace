#Requires -Version 7.0
param([switch]$ExitOnly, [string]$VsScripts = "$PSScriptRoot\..\..\..\Unofficial-VS-MCP\scripts")
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    Get-Command ffmpeg, ffprobe | Out-Null
    $out = [IO.Path]::GetFullPath("$PSScriptRoot\..\..\artifacts\replay-$([guid]::NewGuid().ToString('N'))")
    $solution = (Resolve-Path -LiteralPath .\Fixture.slnx).Path
    foreach ($project in @($solution, 'Runner/Runner.csproj')) {
        dotnet build $project -v:q
        if ($LASTEXITCODE) { throw "Build failed: $project" }
    }
    $vs = & "$VsScripts\Start-IsolatedVs.ps1" -SolutionPath $solution
    try {
        Write-Host "VS PID $($vs.ProcessId) / $out"
        $options = @()
        if ($ExitOnly) { $options += 'exit' }
        dotnet Runner/bin/Debug/net10.0/Runner.dll $vs.McpUrl $out @options
        if ($LASTEXITCODE) { throw 'Replay failed.' }
        if (!$ExitOnly) { & ./verify.ps1 -RunDirectory $out }
    } finally {
        & "$VsScripts\Stop-IsolatedVs.ps1" -StatePath $vs.StatePath -TimeoutSeconds 30
    }
} finally { Pop-Location }
