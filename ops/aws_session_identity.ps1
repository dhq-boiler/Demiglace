function Get-DemiglaceTaskFailure([int]$Code) {
    if ($Code -eq 17) { return 'Session 0 administrator token refused before replay (17)' }
    $stages=@('unknown','scheduler','desktop identity','task definition','controller action','registration','task status','deletion')
    $index=($Code -shr 16) -band 255
    if (($Code -shr 24) -eq 0x51 -and $index -lt $stages.Count) {
        return ('Task setup failed at {0} (HRESULT low word 0x{1:X4})' -f $stages[$index],($Code -band 65535))
    }
    return ('Task result 0x{0:X8}' -f $Code)
}

function Assert-DemiglaceDesktopState([int]$Session,[int]$State,[bool]$ReceivingInput) {
    if ($Session -le 0) { throw 'An interactive desktop is required' }
    if ($State -ne 0) { throw 'Current Windows session is not active' }
    if (!$ReceivingInput) { throw 'Current desktop is not receiving input' }
}

function Assert-DemiglaceActiveDesktop {
    if (!('Demiglace.DesktopProbe' -as [type])) {
        Add-Type -Path (Join-Path $PSScriptRoot '..\experiments\aws-recorder\DesktopProbe.cs')
    }
    $session=[Diagnostics.Process]::GetCurrentProcess().SessionId
    Assert-DemiglaceDesktopState $session ([Demiglace.DesktopProbe]::State($session)) ([Demiglace.DesktopProbe]::ReceivingInput())
}

function Get-DemiglaceDesktopSid {
    Assert-DemiglaceActiveDesktop
    $session=[Diagnostics.Process]::GetCurrentProcess().SessionId
    if ($session -le 0) { throw 'An interactive desktop is required' }
    $shells=@(Get-CimInstance Win32_Process -Filter "Name='explorer.exe' AND SessionId=$session")
    if (!$shells.Count) { throw 'No desktop shell in this session' }
    $owners=@(foreach ($shell in $shells) {
        $owner=Invoke-CimMethod -InputObject $shell -MethodName GetOwnerSid
        if ($owner.ReturnValue -ne 0 -or !$owner.Sid) { throw 'Cannot identify desktop user' }
        $owner.Sid
    })
    if (@($owners | Sort-Object -Unique).Count -ne 1) { throw 'Ambiguous desktop identity' }
    return [Security.Principal.SecurityIdentifier]::new($owners[0])
}

function Test-DemiglaceStandardUser {
    # WindowsIdentity.Groups can omit the deny-only Administrators SID of a filtered token.
    $groups=& "$env:SystemRoot\System32\whoami.exe" /groups /fo csv /nh
    if ($LASTEXITCODE -ne 0 -or !($groups -match '"S-1-5-32-545"')) { throw 'Cannot confirm Users membership' }
    return !($groups -match '"S-1-5-32-544"')
}

function Assert-DemiglaceTaskIdentity($task,[Security.Principal.SecurityIdentifier]$expected) {
    if (!$task -or $task.Definition.Principal.LogonType -ne 2 -or $task.Definition.Principal.RunLevel -ne 0) {
        throw 'Missing limited S4U task'
    }
    $account=$task.Definition.Principal.UserId
    $sid=if ($account -match '^S-1-') { [Security.Principal.SecurityIdentifier]::new($account) }
         else { [Security.Principal.NTAccount]::new($account).Translate([Security.Principal.SecurityIdentifier]) }
    if (!$sid.Equals($expected)) { throw 'Task principal does not match desktop user' }
}

function Get-DemiglaceControllerAction([ValidatePattern('^[0-9a-f]{32}$')][string]$Trial) {
    $base=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
    $dir=Join-Path $base 'experiments\aws-agent\bin\Release\net10.0-windows10.0.19041.0'
    $program=Join-Path $dir 'Agent.exe'
    $arguments="--session-zero $Trial"
    if (Test-Path -LiteralPath "$PSScriptRoot\aws_session_portable.ps1" -PathType Leaf) {
        # S4U does not inherit DOTNET_ROOT from the interactive process.
        $program=Join-Path $base 'dotnet\dotnet.exe'
        $dll=Join-Path $dir 'Agent.dll'
        if (![IO.File]::Exists($dll)) { throw 'Missing controller assembly' }
        $arguments='exec "'+$dll+'" '+$arguments
    }
    if (![IO.File]::Exists($program)) { throw 'Missing controller executable' }
    [pscustomobject]@{Path=$program;WorkingDirectory=$dir;Arguments=$arguments}
}

function Assert-DemiglaceControllerAction($task,$expected) {
    $actions=$task.Definition.Actions
    if ($actions.Count -ne 1) { throw 'Unexpected task action count' }
    $action=$actions.Item(1)
    if ($action.Type -ne 0 -or $action.Path -ine $expected.Path -or
        $action.WorkingDirectory -ine $expected.WorkingDirectory -or
        $action.Arguments -cne $expected.Arguments) { throw 'Unexpected controller action' }
}
