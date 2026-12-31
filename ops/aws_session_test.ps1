param([switch]$PreflightOnly,[guid]$QueueAttempt=[guid]::Empty)
$ErrorActionPreference='Stop'
. "$PSScriptRoot\aws_session_identity.ps1"
$desktop=Get-DemiglaceDesktopSid
if (!$desktop.Equals([Security.Principal.WindowsIdentity]::GetCurrent().User)) {throw 'Not the desktop owner'}
$standard=Test-DemiglaceStandardUser
$missing=[Collections.Generic.List[string]]::new()
if (!$standard) { $missing.Add('standard Windows account outside Administrators') }
$python=Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (!$python -or $python.Source -like '*\Microsoft\WindowsApps\*') {
    $missing.Add('Python interpreter')
} else {
    & $python.Source -B -X utf8 -c 'from PIL import Image, ImageChops' 2>$null
    if ($LASTEXITCODE -ne 0) { $missing.Add('Pillow') }
}
if (!(Get-Command ffprobe.exe -CommandType Application -ErrorAction SilentlyContinue)) { $missing.Add('ffprobe') }
$ffmpeg=Get-Command ffmpeg.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (!$ffmpeg) { $missing.Add('ffmpeg') }
else {
    $encoders=& $ffmpeg.Source -hide_banner -encoders
    if ($LASTEXITCODE -ne 0 -or !($encoders -match '\blibx264\b')) { $missing.Add('ffmpeg libx264') }
}
$runtimes=@()
if (Get-Command dotnet.exe -CommandType Application -ErrorAction SilentlyContinue) {
    $runtimes=& dotnet.exe --list-runtimes
}
foreach ($runtime in 'Microsoft.WindowsDesktop.App','Microsoft.AspNetCore.App') {
    if (!($runtimes -like "$runtime 10.*")) { $missing.Add("$runtime 10") }
}
$build=Join-Path $PSScriptRoot '..\experiments\aws-agent\bin\Release\net10.0-windows10.0.19041.0'
$fixture=Join-Path $PSScriptRoot '..\experiments\replay-poc\Fixture\bin\Release\net10.0-windows\publish'
foreach ($file in 'Agent.exe','Agent.dll','Agent.deps.json','Agent.runtimeconfig.json','Recorder.dll','FlaUI.Core.dll','FlaUI.UIA3.dll') {
    if (!(Test-Path -LiteralPath (Join-Path $build $file) -PathType Leaf)) { $missing.Add($file) }
}
foreach ($file in 'Fixture.exe','Fixture.dll','Original.dll','Fixed.dll','Regression.dll','Fixture.deps.json','Fixture.runtimeconfig.json') {
    if (!(Test-Path -LiteralPath (Join-Path $fixture $file) -PathType Leaf)) { $missing.Add($file) }
}
if ($PreflightOnly) {
    [pscustomobject]@{DesktopOwner=$true;StandardUser=$standard;RegistrationAttempted=$false
        Ready=($missing.Count -eq 0);Missing=$missing.ToArray()}
    return
}
if ($missing.Count) { throw ('No registration attempted. Missing: '+($missing -join ', ')) }
$trial=if ($QueueAttempt -eq [guid]::Empty) { [guid]::NewGuid().ToString('N') } else { $QueueAttempt.ToString('N') }
$controller=Get-DemiglaceControllerAction $trial
$name='Demiglace-Synthetic-'+$trial
$svc=New-Object -ComObject Schedule.Service
$svc.Connect()
$root=$svc.GetFolder('\')
$script=Join-Path $PSScriptRoot 'aws_session_task.ps1'
$policy=''
if ((Get-ExecutionPolicy -Scope Process) -eq 'RemoteSigned') {
    if ((Get-ExecutionPolicy -Scope MachinePolicy) -ne 'Undefined' -or (Get-ExecutionPolicy -Scope UserPolicy) -ne 'Undefined') {
        throw 'Managed execution policy'
    }
    $policy='-ExecutionPolicy RemoteSigned'
}
$proc=Start-Process -FilePath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -WorkingDirectory "$env:SystemRoot\System32" -WindowStyle Hidden -PassThru -ArgumentList "-NoProfile -NonInteractive $policy -File `"$script`" -Trial $trial -DesktopSid $($desktop.Value)"
$started=$false
$failure=$null
try {
    $deadline=[DateTime]::UtcNow.AddSeconds(20)
    do {
        if ($proc.HasExited) { throw "Registration exited before task start" }
        Start-Sleep -Milliseconds 200
        try { $task=$root.GetTask($name) } catch { $task=$null }
    } until ($task -or [DateTime]::UtcNow -ge $deadline)
    Assert-DemiglaceTaskIdentity $task $desktop
    Assert-DemiglaceControllerAction $task $controller
    Assert-DemiglaceActiveDesktop
    $instance=$task.Run($null)
    $started=$true
    Write-Output "Running $name"
    if ($proc.WaitForExit(1500)) {throw 'Session 0 controller exited before desktop connection'}
    Assert-DemiglaceActiveDesktop
    $replayArguments=@($trial)
    if ($QueueAttempt -ne [guid]::Empty) { $replayArguments+='--queued' }
    $staged=@(& $python.Source -B -X utf8 "$PSScriptRoot\aws_session_test.py" @replayArguments)
    if ($LASTEXITCODE -ne 0) {throw 'Session replay failed'}
    if ($staged.Count -ne 1 -or $staged[0] -cnotmatch '^[0-9a-f]{64}$') {throw 'Invalid staged evidence checksum'}
} catch {
    $failure=$_.Exception.Message
} finally {
    if (!$proc.WaitForExit(100000)) {throw "Cleanup timeout $name"}
    try {
        if ($root.GetTask($name)) { throw "Task still registered $name" }
        throw "Task absence not confirmed $name"
    } catch {
        if ($_.Exception.GetBaseException().HResult -ne 0x80070002) { throw }
    }
    if ($started) { Write-Output "Removed $name" } else { Write-Output "No task remains $name" }
}
if ($proc.ExitCode -ne 0) {
    $detail=Get-DemiglaceTaskFailure $proc.ExitCode
    if ($failure) { throw "$failure / $detail" }
    throw $detail
}
if ($failure) { throw $failure }
& $python.Source -B -X utf8 "$PSScriptRoot\aws_session_test.py" --complete $trial $staged[0]
if ($LASTEXITCODE -ne 0) {throw 'Session evidence completion failed'}
