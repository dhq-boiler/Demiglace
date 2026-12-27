#requires -Version 5.1
[CmdletBinding(DefaultParameterSetName='Probe')]
param(
    [Parameter(ParameterSetName='Replay',Mandatory)][switch]$RegisterForReplay,
    [Parameter(ParameterSetName='Replay')][guid]$QueueAttempt=[guid]::Empty,
    [Parameter(ParameterSetName='Verify')][Parameter(ParameterSetName='Replay')][ValidateNotNullOrEmpty()][string]$Inbox,
    [Parameter(Mandatory,ParameterSetName='Verify')][guid]$VerifyTrial,
    [Parameter(Mandatory,ParameterSetName='Verify')][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$EvidenceSha256
)
$ErrorActionPreference='Stop'
$base=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
if (![Environment]::Is64BitProcess) { throw 'x64 required' }
$files=@{}
foreach ($line in [IO.File]::ReadAllLines("$base\SHA256SUMS")) {
    if ($line -cnotmatch '^([0-9a-f]{64})  ([a-zA-Z0-9_.+/-]+)$') { throw 'Invalid kit manifest' }
    $files.Add($Matches[2],$Matches[1])
}
foreach ($file in [IO.Directory]::EnumerateFiles($base,'*','AllDirectories')) {
    $name=$file.Substring($base.Length+1).Replace('\','/')
    if ($name -ceq 'SHA256SUMS') {continue}
    if (!$files.ContainsKey($name) -or (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ine $files[$name]) {
        throw 'Unexpected or corrupt kit file'
    }
    $files.Remove($name)
}
if ($files.Count) { throw 'Incomplete kit' }
if ($Inbox) {
    if ($RegisterForReplay -and $QueueAttempt -eq [guid]::Empty) { throw 'QueueAttempt required for delivery' }
    $directory=Get-Item -LiteralPath $Inbox -Force
    if ($directory -isnot [IO.DirectoryInfo]) { throw 'Inbox directory required' }
    $Inbox=$directory.FullName
}
function Send-DemiglaceSessionEvidence([guid]$Attempt,[string]$Checksum) {
    & "$base\python\python.exe" -B -X utf8 "$PSScriptRoot\aws_session_test.py" --deliver $Attempt.ToString('D') $Checksum $Inbox
    if ($LASTEXITCODE -ne 0) { throw 'Session delivery failed. Retry with VerifyTrial and EvidenceSha256.' }
}
if ($PSCmdlet.ParameterSetName -eq 'Verify') {
    $archive=Join-Path $env:LOCALAPPDATA ('Demiglace\session-evidence\'+$VerifyTrial.ToString('N')+'.zip')
    $oldPath=$env:PATH
    try {
        $env:PATH="$base\media;$env:SystemRoot\System32;$env:SystemRoot"
        if ($Inbox) {
            Send-DemiglaceSessionEvidence $VerifyTrial $EvidenceSha256.ToLowerInvariant()
            return
        }
        & "$base\python\python.exe" -B -X utf8 "$PSScriptRoot\aws_session_test.py" --verify $archive $VerifyTrial.ToString('D') $EvidenceSha256.ToLowerInvariant()
        if ($LASTEXITCODE -ne 0) { throw 'Session evidence verification failed' }
    } finally { $env:PATH=$oldPath }
    return
}
. "$PSScriptRoot\aws_session_identity.ps1"
$trial=[guid]::NewGuid().ToString('N')
$controller=Get-DemiglaceControllerAction $trial
$svc=New-Object -ComObject Schedule.Service
$svc.Connect()
$definition=$svc.NewTask(0)
$action=$definition.Actions.Create(0)
$action.Path=$controller.Path
$action.Arguments=$controller.Arguments
$action.WorkingDirectory=$controller.WorkingDirectory
$mock=[pscustomobject]@{Definition=$definition}
Assert-DemiglaceControllerAction $mock $controller
$action.Arguments='--session-zero '+[guid]::NewGuid().ToString('N')
try {
    Assert-DemiglaceControllerAction $mock $controller
    throw 'Modified action accepted'
} catch { if ($_.Exception.Message -ne 'Unexpected controller action') {throw} }
$settings=@{
    PATH="$env:SystemRoot\System32;$env:SystemRoot;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
    DOTNET_ROOT=$null;DOTNET_ROOT_X64=$null;DOTNET_MULTILEVEL_LOOKUP='0'
    DOTNET_STARTUP_HOOKS=$null;DOTNET_ADDITIONAL_DEPS=$null;PYTHONPATH=$null;PYTHONHOME=$null
}
$previous=@{}
try {
    foreach ($key in $settings.Keys) {
        $previous[$key]=[Environment]::GetEnvironmentVariable($key)
        [Environment]::SetEnvironmentVariable($key,$settings[$key])
    }
    if ([Diagnostics.Process]::GetCurrentProcess().SessionId -le 0) {throw 'Interactive session required'}
    $start=[Diagnostics.ProcessStartInfo]::new($controller.Path,$controller.Arguments)
    $start.WorkingDirectory=$controller.WorkingDirectory
    $start.UseShellExecute=$false
    $start.CreateNoWindow=$true
    $child=[Diagnostics.Process]::Start($start)
    try {
        if (!$child.WaitForExit(15000)) { $child.Kill(); throw 'Controller probe timeout' }
        if ($child.ExitCode -ne 10) { throw "Expected desktop refusal, got $($child.ExitCode)" }
    } finally { $child.Dispose() }
    $env:PATH="$base\python;$base\media;$base\dotnet;$env:PATH"
    $env:DOTNET_ROOT=$env:DOTNET_ROOT_X64="$base\dotnet"
    $check=& "$PSScriptRoot\aws_session_test.ps1" -PreflightOnly
    if (!$check.DesktopOwner -or @($check.Missing | Where-Object {$_ -ne 'standard Windows account outside Administrators'}).Count) {
        throw 'Missing replay prerequisites'
    }
    $check | ConvertTo-Json -Compress
    if ($RegisterForReplay) {
        if (!$check.Ready) { throw 'Standard desktop required before task registration' }
        $receipt=$null
        & "$PSScriptRoot\aws_session_test.ps1" -QueueAttempt $QueueAttempt | ForEach-Object {
            if ($_ -cmatch '^PASS Session 0 replay ([0-9a-f-]+) ZIP .+ SHA256 ([0-9a-f]{64})$' -and
                $Matches[1] -ceq $QueueAttempt.ToString('D')) { $receipt=$Matches[2] }
            Write-Output $_
        }
        if ($Inbox) {
            if (!$receipt) { throw 'No matching replay receipt' }
            Send-DemiglaceSessionEvidence $QueueAttempt $receipt
        }
    }
} finally {
    foreach ($key in $previous.Keys) { [Environment]::SetEnvironmentVariable($key,$previous[$key]) }
}
