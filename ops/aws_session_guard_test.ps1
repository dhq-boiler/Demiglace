$ErrorActionPreference='Stop'
. "$PSScriptRoot\aws_session_identity.ps1"
if ((Get-DemiglaceTaskFailure 0x51050005) -ne 'Task setup failed at registration (HRESULT low word 0x0005)' -or
    (Get-DemiglaceTaskFailure 17) -notlike '*administrator token*' -or
    (Get-DemiglaceTaskFailure 1) -ne 'Task result 0x00000001') {throw 'Incorrect setup diagnostic'}
Write-Output 'PASS registration failure distinguished from controller exit'
Assert-DemiglaceDesktopState 2 0 $true
foreach ($case in @(@(0,0,$true),@(1,4,$true),@(1,-1,$true),@(2,0,$false))) {
    $rejected=$false
    try { Assert-DemiglaceDesktopState @case }
    catch { $rejected=$_.Exception.Message -in 'An interactive desktop is required','Current Windows session is not active','Current desktop is not receiving input' }
    if (!$rejected) { throw 'Inactive desktop accepted' }
}
Write-Output 'PASS Session 0, disconnected, unknown and non-input desktop rejected'
$desktop=Get-DemiglaceDesktopSid
$hostExe=(Get-Process -Id $PID).Path
& $hostExe -NoProfile -NonInteractive -File "$PSScriptRoot\aws_session_task.ps1" -Trial ([guid]::NewGuid().ToString('N')) -DesktopSid 'S-1-5-18'
if (($LASTEXITCODE -shr 16) -ne 0x5102) { throw "Wrong desktop SID not rejected before registration: $LASTEXITCODE" }
Write-Output 'PASS registration refuses a different desktop SID before creating a task'

foreach ($loss in @(@(4,$true),@(0,$false),@(-1,$true))) {
    $guard=[Demiglace.ReplayDesktop]::new()
    $guard.Check()
    foreach ($sample in @($loss,@(0,$true))) {
        $refused=$false
        try { $guard.Observe($sample[0],$sample[1]) }
        catch { $refused=$_.Exception.GetBaseException().Message -eq 'Replay desktop interrupted' }
        if (!$refused) {throw 'Interrupted recording accepted after reconnect'}
    }
}
Write-Output 'PASS disconnect, input loss and unknown session invalidate the rest of the recording'
$identity=[Security.Principal.WindowsIdentity]::GetCurrent()
if (!$identity.User.Equals($desktop)) {throw 'Not the desktop owner'}
foreach ($name in @($desktop.Value,$identity.Name)) {
    $principal=[pscustomobject]@{UserId=$name;LogonType=2;RunLevel=0}
    $mock=[pscustomobject]@{Definition=[pscustomobject]@{Principal=$principal}}
    Assert-DemiglaceTaskIdentity $mock $desktop
    foreach ($bad in @(@('UserId','S-1-5-18'),@('LogonType',1),@('RunLevel',1))) {
        $property=$bad[0]
        $old=$principal.$property
        $principal.$property=$bad[1]
        $rejected=$false
        try { Assert-DemiglaceTaskIdentity $mock $desktop }
        catch { $rejected=$_.Exception.Message -in 'Missing limited S4U task','Task principal does not match desktop user' }
        if (!$rejected) { throw "Unexpected principal accepted: $property" }
        $principal.$property=$old
    }
}
Write-Output 'PASS desktop owner name and SID, wrong owner, logon type and elevation'
$trial=[guid]::NewGuid().ToString('N')
$exe=(Resolve-Path "$PSScriptRoot\..\experiments\aws-agent\bin\Release\net10.0-windows10.0.19041.0\Agent.exe").Path
if ([Diagnostics.Process]::GetCurrentProcess().SessionId -eq 0) { throw 'Requires interactive session' }
$pipeName="dg-replay-$trial"
if ($PSVersionTable.PSEdition -eq 'Desktop') {
    $acl=[IO.Pipes.PipeSecurity]::new()
    $acl.SetAccessRuleProtection($true,$false)
    $acl.AddAccessRule([IO.Pipes.PipeAccessRule]::new($identity.User,[IO.Pipes.PipeAccessRights]::FullControl,
        [Security.AccessControl.AccessControlType]::Allow))
    $pipe=[IO.Pipes.NamedPipeServerStream]::new($pipeName,[IO.Pipes.PipeDirection]::InOut,1,
        [IO.Pipes.PipeTransmissionMode]::Byte,[IO.Pipes.PipeOptions]::None,0,0,$acl)
} else {
    $pipe=[IO.Pipes.NamedPipeServerStream]::new($pipeName,[IO.Pipes.PipeDirection]::InOut,1,
        [IO.Pipes.PipeTransmissionMode]::Byte,[IO.Pipes.PipeOptions]::CurrentUserOnly)
}
$work=New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) "dg-guard-$trial")
Push-Location $work.FullName
try {
    [IO.Directory]::CreateDirectory('' + $work.FullName + '\subject') | Out-Null
    [IO.File]::WriteAllText((Join-Path $work.FullName 'subject\trial.txt'),$trial)
    & $exe --session-zero $trial
    if ($LASTEXITCODE -ne 10) {throw 'Desktop allowed as Session 0 controller'}
    & $exe --interactive ([guid]::NewGuid().ToString('N'))
    if ($LASTEXITCODE -ne 2) {throw 'Wrong attempt accepted'}
    & $exe --interactive $trial
    if ($LASTEXITCODE -ne 13) {throw "Same-session pipe accepted or unexpected error $LASTEXITCODE"}
    if (Test-Path .\helper.pid) {throw 'Helper started before verification'}
    Write-Output 'PASS wrong controller session, mismatched attempt and same-session pipe refused'
} finally {
    Pop-Location
    $pipe.Dispose()
    [IO.File]::Delete((Join-Path $work.FullName 'subject\trial.txt'))
    [IO.Directory]::Delete((Join-Path $work.FullName 'subject'))
    $work.Delete()
}
