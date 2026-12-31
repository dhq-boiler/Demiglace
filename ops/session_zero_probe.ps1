function New-ZeroAction([string]$Sid,[int]$Stamp) {
    if ($Sid -cnotmatch '\AS-1-5-21-[0-9]+-[0-9]+-[0-9]+-[0-9]+\z' -or $Stamp -lt 0x5000 -or $Stamp -gt 0x5fff) {
        throw 'Invalid diagnostic subject or stamp'
    }
    # A single exit code avoids a writable rendezvous directory shared by two logon sessions.
    $code={
        $ErrorActionPreference='Stop'
        $me=[Security.Principal.WindowsIdentity]::GetCurrent()
        $session=[Diagnostics.Process]::GetCurrentProcess().SessionId
        $groups=& ([IO.Path]::Combine([Environment]::SystemDirectory,'whoami.exe')) /groups /fo csv /nh
        if($LASTEXITCODE -ne 0 -or $session -lt 0 -or $session -gt 254){exit 2}
        $flags=0
        if($me.User.Value -ceq '__SID__'){$flags+=1}
        if(!([Security.Principal.WindowsPrincipal]::new($me)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){$flags+=2}
        if(!($groups -match '\bS-1-5-32-544\b')){$flags+=4}
        if($groups -match '\bS-1-5-32-545\b'){$flags+=8}
        if($groups -match '\bS-1-16-8192\b'){$flags+=16}
        if($groups -match '\bS-1-5-3\b'){$flags+=32}
        if(![Environment]::UserInteractive){$flags+=64}
        exit ((__STAMP__ -shl 16) -bor ($flags -shl 8) -bor $session)
    }
    $line=($code.ToString().Trim() -split '\r?\n' | ForEach-Object { $_.Trim() }) -join ';'
    $line=$line.Replace('__SID__',$Sid).Replace('__STAMP__',[string]$Stamp)
    [pscustomobject]@{
        Path=Join-Path ([Environment]::SystemDirectory) 'WindowsPowerShell\v1.0\powershell.exe'
        WorkingDirectory=''; TimeoutSeconds=30
        Arguments='-NoLogo -NoProfile -NonInteractive -Command "'+$line+'"'
    }
}

function Read-ZeroReceipt([long]$Code,[int]$Stamp) {
    if (($Code -shr 16) -ne $Stamp -or $Stamp -lt 0x5000 -or $Stamp -gt 0x5fff) { throw 'No diagnostic receipt' }
    $flags=($Code -shr 8) -band 255
    [pscustomobject]@{
        Session=$Code -band 255; SameUser=[bool]($flags -band 1)
        NonAdmin=[bool]($flags -band 2); NoAdminGroup=[bool]($flags -band 4)
        Users=[bool]($flags -band 8); Medium=[bool]($flags -band 16)
        Batch=[bool]($flags -band 32); NonInteractive=[bool]($flags -band 64)
        Valid=(($Code -band 255) -eq 0 -and $flags -eq 127)
    }
}

function New-ReplayAction([guid]$Trial) {
    if ($Trial -eq [guid]::Empty) { throw 'Missing replay identity' }
    $hex=$Trial.ToString('N')
    $base='C:\Program Files\DG50-'+$hex
    $agent=Join-Path $base 'experiments\aws-agent\bin\Release\net10.0-windows10.0.19041.0'
    # S4U has no interactive DOTNET_ROOT. Use the verified host in the protected kit.
    [pscustomobject]@{
        Path=Join-Path $base 'dotnet\dotnet.exe'
        WorkingDirectory=$agent
        Arguments='exec "'+$agent+'\Agent.dll" --session-zero '+$hex
        TimeoutSeconds=60
    }
}

function Assert-ZeroTask($Task,$Name,$Marker,$Sid,$Action,[bool]$Enabled) {
    Assert-SplitOwner $Task $Name $Marker $Sid
    $def=$Task.Definition
    $settings=$def.Settings
    $a=$def.Actions.Item(1)
    if ($def.Principal.GroupId -or $def.Principal.LogonType -ne 2 -or $def.Principal.RunLevel -ne 0 -or
        $def.Triggers.Count -ne 0 -or $def.Actions.Count -ne 1 -or $a.Type -ne 0 -or
        $a.Path -ine $Action.Path -or $a.Arguments -cne $Action.Arguments -or
        [string]$a.WorkingDirectory -ine $Action.WorkingDirectory -or
        $settings.Enabled -ne $Enabled -or $Task.Enabled -ne $Enabled -or !$settings.AllowDemandStart -or
        $settings.RestartCount -ne 0 -or $settings.MultipleInstances -ne 2 -or
        [Xml.XmlConvert]::ToTimeSpan($settings.ExecutionTimeLimit) -ne [TimeSpan]::FromSeconds($Action.TimeoutSeconds) -or
        $Task.LastTaskResult -ne 0x41303 -or $Task.GetInstances(0).Count -ne 0) { throw 'Unexpected diagnostic task' }
}

function Wait-ZeroResult($Folder,$Name,$Marker,$Sid,$TimeoutSeconds) {
    $watch=[Diagnostics.Stopwatch]::StartNew()
    do {
        Start-Sleep -Milliseconds 250
        $task=Get-SplitTask $Folder $Name
        Assert-SplitOwner $task $Name $Marker $Sid
        if ($task.State -eq 3 -and $task.LastTaskResult -ne 0x41303 -and $task.GetInstances(0).Count -eq 0) {
            return $task.LastTaskResult
        }
    } while ($watch.Elapsed.TotalSeconds -lt ($TimeoutSeconds+5))
    throw 'Diagnostic timeout'
}

function Remove-ZeroTask($Folder,$Name,$Marker,$Sid,$Report) {
    $task=Get-SplitTask $Folder $Name
    if (!$task) { return }
    Assert-SplitOwner $task $Name $Marker $Sid
    if ($task.Enabled) { $task.Enabled=$false }
    if ($task.GetInstances(0).Count -gt 0) {
        $Report.Stopped=$true
        $task.Stop(0)
        $watch=[Diagnostics.Stopwatch]::StartNew()
        while ($task.GetInstances(0).Count -gt 0 -and $watch.Elapsed.TotalSeconds -lt 5) { Start-Sleep -Milliseconds 100 }
    }
    $task=Get-SplitTask $Folder $Name
    Assert-SplitOwner $task $Name $Marker $Sid
    $Report.Idle=(!$task.Enabled -and $task.GetInstances(0).Count -eq 0)
    if (!$Report.Idle) { throw 'Still running' }
    $Folder.DeleteTask($Name,0)
    $Report.Deleted=$true
}

function Invoke-ZeroTrial($Service,$Rights,[pscredential]$Principal,[string]$Sid,
                          [guid]$ReplayTrial=[guid]::Empty,[IO.Stream]$ReplaySignal=$null) {
    $ErrorActionPreference='Stop'
    $account=$Principal.UserName
    if ((Resolve-SplitSid $account) -cne $Sid) { throw 'Wrong credential subject' }
    $name='Demiglace-Check-'+[guid]::NewGuid().ToString('N')
    $marker='Demiglace.Zero.'+[guid]::NewGuid().ToString('N')
    $stamp=0x5000 -bor [Convert]::ToInt32($marker.Substring($marker.Length-3),16)
    $replay=$ReplayTrial -ne [guid]::Empty
    if ($replay) {
        if (!$ReplaySignal -or !$ReplaySignal.CanWrite) { throw 'Missing recording peer' }
        $name='Demiglace-Replay-'+$ReplayTrial.ToString('N')
        $action=New-ReplayAction $ReplayTrial
    } else {
        if ($ReplaySignal) { throw 'No trial for recording peer' }
        $action=New-ZeroAction $Sid $stamp
    }
    $folder=$Service.GetFolder('\')
    $def=New-SplitDefinition $Service $account $marker
    $def.Actions.Item(1).Path=$action.Path
    $def.Actions.Item(1).Arguments=$action.Arguments
    if ($replay) { $def.Actions.Item(1).WorkingDirectory=$action.WorkingDirectory }
    $def.Settings.AllowDemandStart=$true
    $def.Settings.ExecutionTimeLimit=[Xml.XmlConvert]::ToString([TimeSpan]::FromSeconds($action.TimeoutSeconds))
    $def.Settings.DisallowStartIfOnBatteries=$false
    $def.Settings.StopIfGoingOnBatteries=$false
    $def.Settings.MultipleInstances=2
    if ($def.Settings.Enabled -or $def.Triggers.Count -or $def.Principal.RunLevel -ne 0 -or
        $def.Principal.LogonType -ne 2 -or $def.Actions.Count -ne 1 -or $def.Actions.Item(1).Arguments -cne $action.Arguments) {
        throw 'Unsafe definition'
    }
    if (Get-SplitTask $folder $name) { throw 'Existing task' }
    $before=$Rights.State()
    if ($before -notin 'none','group','direct','both') { throw 'Policy not verified' }
    $r=[ordered]@{
        Name=$name;Marker=$marker;Stage='registration';Error='none';Registered=$false
        Before=$before;RegisteredRights='unknown';GrantRequested=$false;GrantAdded=$false;AtStart='unknown'
        Runs=0;Result='none';Receipt=$null;Stopped=$false;Idle=$false;Deleted=$false;Absent=$false
        After='unknown';Restored=$false;Final='unknown';Pass=$false
    }
    $owned=$false
    try {
        $null=$folder.RegisterTaskDefinition($name,$def,18,$account,$Principal.GetNetworkCredential().Password,2)
        $r.Registered=$true
        $r.Stage='readback'
        $task=Get-SplitTask $folder $name
        Assert-SplitOwner $task $name $marker $Sid
        $owned=$true
        $r.RegisteredRights=$Rights.State()
        Assert-ZeroTask $task $name $marker $Sid $action $false
        $r.Stage='policy'
        if ($r.RegisteredRights -ne $before -and
            !($before -eq 'none' -and $r.RegisteredRights -eq 'direct') -and
            !($before -eq 'group' -and $r.RegisteredRights -eq 'both')) { throw 'Changed policy before grant' }
        if ($before -eq 'none' -and $r.RegisteredRights -eq 'none') {
            $r.GrantRequested=$true
            $Rights.GrantForTrial()
            if (!$Rights.GrantAdded) { throw 'No grant confirmation' }
        }
        $r.AtStart=$Rights.State()
        $expected=if ($r.GrantRequested) { 'direct' } else { $r.RegisteredRights }
        if ($r.AtStart -ne $expected -or $r.AtStart -notin 'direct','group','both') { throw 'Unexpected policy transition' }
        $r.Stage='enable'
        $task.Enabled=$true
        $task=Get-SplitTask $folder $name
        Assert-ZeroTask $task $name $marker $Sid $action $true
        if ($Rights.State() -ne $r.AtStart) { throw 'Changed rights' }
        $r.Stage='start'
        $r.Runs=1
        $instance=$task.Run($null)
        if ($replay) {
            $r.Stage='handoff'
            $watch=[Diagnostics.Stopwatch]::StartNew()
            do {
                Start-Sleep -Milliseconds 250
                $active=Get-SplitTask $folder $name
                Assert-SplitOwner $active $name $marker $Sid
                $running=$active.GetInstances(0)
                if ($running.Count -eq 1 -and $active.State -eq 4) { break }
                if ($active.State -eq 3 -and $active.LastTaskResult -ne 0x41303) { throw 'Controller exited before handoff' }
            } while ($watch.Elapsed.TotalSeconds -lt 8)
            if ($active.State -ne 4 -or $running.Count -ne 1 -or !$instance.InstanceGuid -or
                [guid]$instance.InstanceGuid -eq [guid]::Empty -or
                [guid]$instance.InstanceGuid -ne [guid]$running.Item(1).InstanceGuid) { throw 'Controller instance mismatch' }
            $ReplaySignal.WriteByte(66)
            $ReplaySignal.Flush()
        }
        $r.Stage='wait'
        $code=Wait-ZeroResult $folder $name $marker $Sid $action.TimeoutSeconds
        $r.Result='0x{0:X8}' -f $code
        $r.Stage='receipt'
        if ($replay) {
            # The exit status covers only the controller. The recording needs an independent archive check.
            $r.Receipt=[pscustomobject]@{Trial=$ReplayTrial.ToString('N');Valid=($code -eq 0)}
        } else { $r.Receipt=Read-ZeroReceipt $code $stamp }
        $r.Stage='finished'
    } catch { $r.Error='0x{0:X8}' -f $_.Exception.GetBaseException().HResult }
    finally {
        try {
            if (!$owned) {
                $candidate=Get-SplitTask $folder $name
                if ($candidate) {
                    Assert-SplitOwner $candidate $name $marker $Sid
                    $owned=$true
                    $r.RegisteredRights=$Rights.State()
                }
            }
        } catch { $r.RegisteredRights='unknown' }
        try { Remove-ZeroTask $folder $name $marker $Sid $r } catch { $r.Deleted=$false }
        try { $r.Absent=!(Get-SplitTask $folder $name) } catch { $r.Absent=$false }
        try {
            $r.GrantAdded=$Rights.GrantAdded
            $r.After=$Rights.State()
            # A failed request is not proof that the grant we observe was made by this process.
            if ($owned -and (($before -eq 'none' -and $r.After -eq 'direct' -and
                ($r.GrantAdded -or $r.RegisteredRights -eq 'direct')) -or
                ($before -eq 'group' -and $r.RegisteredRights -eq 'both' -and $r.After -eq 'both'))) {
                $Rights.RestoreNewGrant()
                $r.Restored=$true
            }
        } catch { $r.Restored=$false }
        try { $r.Final=$Rights.State() } catch { $r.Final='unknown' }
    }
    $r.Pass=($r.Stage -eq 'finished' -and $r.Receipt.Valid -and $r.Idle -and !$r.Stopped -and $r.Deleted -and
        $r.Absent -and $r.Before -eq $r.Final -and ($r.After -eq $r.Before -or $r.Restored))
    [pscustomobject]$r
}
