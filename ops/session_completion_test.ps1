$ErrorActionPreference='Stop'
$checksum='c'*64
$shellState=[IO.Path]::Combine([IO.Path]::GetTempPath(), 'dg-completion-'+[guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($shellState) | Out-Null
$driver=Join-Path $shellState 'aws_session_test.ps1'
[IO.File]::Copy((Join-Path $PSScriptRoot 'aws_session_test.ps1'), $driver)
[IO.File]::WriteAllText((Join-Path $shellState 'aws_session_identity.ps1'), @'
function Get-DemiglaceDesktopSid { [Security.Principal.WindowsIdentity]::GetCurrent().User }
function Test-DemiglaceStandardUser { $true }
function Get-DemiglaceControllerAction($trial) { $trial }
function Assert-DemiglaceTaskIdentity($task,$desktop) { if (!$task) { throw 'Missing simulated task' } }
function Assert-DemiglaceControllerAction($task,$controller) {}
function Assert-DemiglaceActiveDesktop {}
function Get-DemiglaceTaskFailure($code) { "Simulated task result $code" }
'@)

function Get-Command {
    [CmdletBinding()]
    param([string]$Name,[string]$CommandType)
    switch ($Name) {
        python.exe { [pscustomobject]@{Source='Invoke-SimulatedPython'} }
        ffmpeg.exe { [pscustomobject]@{Source='Invoke-SimulatedFfmpeg'} }
        ffprobe.exe { $true }
        dotnet.exe { $true }
        default { throw "Unexpected command lookup $Name" }
    }
}

function Invoke-SimulatedPython {
    $global:LASTEXITCODE=0
    if ($args -contains '-c') { return }
    if ($args -contains '--complete') {
        if ($args[-1] -cne $checksum -or $args[-2] -cne $scenario.Trial) { throw 'Wrong completion inputs' }
        $scenario.Events.Add('complete')
        'PASS Session 0 replay simulated'
        return
    }
    $queued=$args -contains '--queued'
    if ($queued -ne $scenario.Queued) { throw 'Wrong recording limit' }
    $scenario.Trial=if ($queued) { $args[-2] } else { $args[-1] }
    $scenario.Events.Add('record')
    if ($scenario.Failure -eq 'record') { $global:LASTEXITCODE=1; return }
    if ($scenario.Failure -eq 'checksum') { return 'invalid' }
    $checksum
}

function Invoke-SimulatedFfmpeg { $global:LASTEXITCODE=0; 'libx264' }
function dotnet.exe { 'Microsoft.WindowsDesktop.App 10.0.0'; 'Microsoft.AspNetCore.App 10.0.0' }
function Test-Path($LiteralPath,$PathType) { $true }
function Get-ExecutionPolicy($Scope) { 'Undefined' }
function Start-Sleep($Milliseconds) {}

function New-Object($ComObject) {
    if ($ComObject -ne 'Schedule.Service') { throw "Unexpected COM request $ComObject" }
    $service=[pscustomobject]@{Scenario=$scenario}
    $service | Add-Member -MemberType ScriptMethod -Name Connect -Value {}
    $service | Add-Member -MemberType ScriptMethod -Name GetFolder -Value { $this }
    $service | Add-Member -MemberType ScriptMethod -Name GetTask -Value {
        if (!$this.Scenario.Started -or $this.Scenario.Failure -eq 'remaining') { return $this }
        if ($this.Scenario.Failure -eq 'lookup') { throw [UnauthorizedAccessException]::new('Simulated lookup failure') }
        if ($this.Scenario.Failure -eq 'unknown') { return $null }
        $this.Scenario.Events.Add('absence')
        throw [IO.FileNotFoundException]::new('Simulated task missing')
    }
    $service | Add-Member -MemberType ScriptMethod -Name Run -Value {
        $this.Scenario.Started=$true
        $this.Scenario.Events.Add('run')
    }
    $service
}

function Start-Process($FilePath,$WorkingDirectory,$WindowStyle,[switch]$PassThru,$ArgumentList) {
    $exitCode=if ($scenario.Failure -eq 'exit') { 1 } else { 0 }
    $process=[pscustomobject]@{Scenario=$scenario;HasExited=$false;ExitCode=$exitCode}
    $process | Add-Member -MemberType ScriptMethod -Name WaitForExit -Value {
        if ($args[0] -eq 1500) { return $false }
        $this.Scenario.Events.Add('wait')
        return $this.Scenario.Failure -ne 'timeout'
    }
    $process
}

function Assert-Completion($Queued,$Failure,$ExpectedError) {
    $scenario=[pscustomobject]@{
        Queued=$Queued; Failure=$Failure; Started=$false; Trial=$null
        Events=[Collections.Generic.List[string]]::new()
    }
    $parameters=@{}
    if ($Queued) { $parameters.QueueAttempt=[guid]::NewGuid() }
    $messages=[Collections.Generic.List[string]]::new()
    $failureMessage=$null
    try { & $driver @parameters | ForEach-Object { $messages.Add($_) } }
    catch { $failureMessage=$_.Exception.Message }
    if ($Failure) {
        if ($failureMessage -notlike $ExpectedError -or 'complete' -in $scenario.Events -or
            $messages -like 'PASS Session 0 replay *' -or 'record' -notin $scenario.Events) {
            throw "Incorrect result for $Failure ($failureMessage)"
        }
    } else {
        if ($failureMessage -or @($messages -like 'PASS Session 0 replay *').Count -ne 1 -or
            ($scenario.Events -join ',') -ne 'run,record,wait,absence,complete' -or
            ($Queued -and $scenario.Trial -cne $parameters.QueueAttempt.ToString('N'))) {
            throw "Incorrect completion ($failureMessage, $($scenario.Events -join ','))"
        }
    }
}

try {
    Assert-Completion $true '' ''
    Assert-Completion $false '' ''
    Assert-Completion $true 'record' 'Session replay failed'
    Assert-Completion $true 'checksum' 'Invalid staged evidence checksum'
    Assert-Completion $true 'remaining' 'Task still registered *'
    Assert-Completion $true 'lookup' '*Simulated lookup failure*'
    Assert-Completion $true 'unknown' 'Task absence not confirmed *'
    Assert-Completion $true 'timeout' 'Cleanup timeout *'
    Assert-Completion $true 'exit' 'Simulated task result 1'
    Write-Output 'PASS replay completion requires a normal controller exit and a removed task'
} finally {
    [IO.Directory]::Delete($shellState,$true)
}
