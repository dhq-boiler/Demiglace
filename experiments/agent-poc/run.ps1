#Requires -Version 7.0
[CmdletBinding()]
param(
    [ValidateSet('Agent','Evidence','Cancel')]
    [string]$Mode = 'Agent',
    [string]$VsScripts = "$PSScriptRoot\..\..\..\Unofficial-VS-MCP\scripts"
)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $VsScripts = (Resolve-Path -LiteralPath $VsScripts).Path
    $out = [IO.Path]::GetFullPath("$PSScriptRoot\..\..\artifacts\$([guid]::NewGuid().ToString('N'))")
    $solution = (Resolve-Path -LiteralPath .\Fixture.slnx).Path
    foreach ($project in @($solution, 'Runner/Runner.csproj')) {
        dotnet build $project -v:q
        if ($LASTEXITCODE) { throw "Build failed: $project" }
    }
    $vs = & "$VsScripts\Start-IsolatedVs.ps1" -SolutionPath $solution
    try {
        Write-Host "VS PID $($vs.ProcessId) / $out"
        $options = @()
        if ($Mode -ne 'Agent') { $options += $Mode.ToLowerInvariant() }
        dotnet Runner/bin/Debug/net10.0/Runner.dll $vs.McpUrl $out @options
        $code = $LASTEXITCODE
        if ($Mode -eq 'Cancel') {
            if ($code -ne 2 -or (Test-Path "$out\evidence.json")) { throw 'Expected cancellation without evidence.' }
        } else {
            if ($code) { throw "Probe failed ($code)" }
            $data = Get-Content "$out\evidence.json" -Raw | ConvertFrom-Json
            $line = (Select-String -LiteralPath Fixture/Program.cs -SimpleMatch 'throw new InvalidOperationException').LineNumber
            if ($data.Location -ne "Program.cs:$line" -or
                $data.ExceptionType -ne 'System.InvalidOperationException' -or
                $data.Method -ne 'Demiglace.Fixture.Program.SaveDraft' -or
                $data.Frames.Count -lt 2 -or
                !(Test-Path "$out\before.png")) { throw 'Unexpected fixture evidence.' }
            if ($Mode -eq 'Agent') { Get-Content "$out\report.md" }
        }
    } finally {
        & "$VsScripts\Stop-IsolatedVs.ps1" -StatePath $vs.StatePath -TimeoutSeconds 30
    }
    Write-Host "PASS $Mode"
} finally {
    Pop-Location
}
