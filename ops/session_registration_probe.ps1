param([switch]$CheckRegistration,[switch]$ScheduledTasks)
$ErrorActionPreference='Stop'
$id=[Security.Principal.WindowsIdentity]::GetCurrent()
$account=$id.User.Translate([Security.Principal.NTAccount]).Value
if ($CheckRegistration) {
    $session=[Diagnostics.Process]::GetCurrentProcess().SessionId
    if ($session -le 0 -or $account -ine 'BOILER-SL3\TEST') { throw 'Unexpected account or session' }
    $shells=@(Get-CimInstance Win32_Process -Filter "Name='explorer.exe' AND SessionId=$session")
    if (!$shells.Count) { throw 'Missing desktop' }
    foreach ($shell in $shells) {
        $owner=Invoke-CimMethod -InputObject $shell -MethodName GetOwnerSid
        if ($owner.ReturnValue -ne 0 -or $owner.Sid -ne $id.User.Value) { throw 'Wrong desktop' }
    }
    $groups=$id.Groups.Value
    if ($groups -notcontains 'S-1-5-32-545' -or $groups -contains 'S-1-5-32-544') { throw 'Standard user required' }
}
$svc=New-Object -ComObject Schedule.Service
$svc.Connect()
$folder=$svc.GetFolder('\')
function Assert-TaskAbsent([string]$Name) {
    try { $found=$folder.GetTask($Name) }
    catch {
        if ($_.Exception.GetBaseException().HResult -eq -2147024894) { return }
        throw
    }
    if ($null -ne $found) { throw "Unexpected task $Name" }
}
if ($ScheduledTasks) {
    $name='Demiglace-Check-'+[guid]::NewGuid().ToString('N')
    Assert-TaskAbsent $name
    $principal=New-ScheduledTaskPrincipal -UserId $account -LogonType S4U -RunLevel Limited
    $settings=New-ScheduledTaskSettingsSet -Disable -DisallowDemandStart -ExecutionTimeLimit (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $action=New-ScheduledTaskAction -Execute (Join-Path $env:SystemRoot 'System32\whoami.exe')
    $definition=New-ScheduledTask -Action $action -Settings $settings -Principal $principal
    function Assert-DisabledDefinition($Definition) {
        if ($Definition.Settings.Enabled -ne $false -or $Definition.Settings.AllowDemandStart -ne $false -or
            $Definition.Triggers.Count -or [int]$Definition.Principal.LogonType -ne 2 -or
            [int]$Definition.Principal.RunLevel -ne 0 -or $Definition.Principal.UserId -notin $account,$id.User.Value) {
            throw 'Unexpected task settings'
        }
    }
    Assert-DisabledDefinition $definition
    $registration='skipped'
    $category='none'
    if ($CheckRegistration) {
        $created=$false
        try {
            try {
                $task=Register-ScheduledTask -TaskName $name -TaskPath '\' -InputObject $definition -ErrorAction Stop
                $created=$true
            } catch {
                $registration='0x{0:X8}' -f $_.Exception.GetBaseException().HResult
                $category=$_.CategoryInfo.Category.ToString()
                if ($_.FullyQualifiedErrorId -match '0x[0-9a-f]{8}') { $registration=$Matches[0] }
            }
            if ($created) {
                Assert-DisabledDefinition $task
                $registration='disabled'
            }
        } finally {
            if ($created) {
                try { Unregister-ScheduledTask -TaskName $name -TaskPath '\' -Confirm:$false -ErrorAction Stop }
                catch { throw "Check cleanup $name" }
            }
            Assert-TaskAbsent $name
        }
    }
    [pscustomobject]@{Case='scheduledtasks-s4u';Settings='disabled';Registration=$registration;Category=$category;Absent=$true}
    return
}
foreach ($label in 'interactive','s4u-account','s4u-sid','s4u-principal') {
    $name='Demiglace-Check-'+[guid]::NewGuid().ToString('N')
    Assert-TaskAbsent $name
    $mode=if ($label -eq 'interactive') { 3 } else { 2 }
    $principal=if ($label -eq 's4u-sid') { $id.User.Value } else { $account }
    $user=if ($label -ne 's4u-principal') { $principal }
    $def=$svc.NewTask(0)
    $def.Principal.UserId=$principal
    $def.Principal.LogonType=$mode
    $def.Principal.RunLevel=0
    $def.Settings.Enabled=$false
    $def.Settings.AllowDemandStart=$false
    $def.Settings.ExecutionTimeLimit='PT1M'
    $def.Settings.DisallowStartIfOnBatteries=$false
    $def.Settings.StopIfGoingOnBatteries=$false
    $act=$def.Actions.Create(0)
    $act.Path=Join-Path $env:SystemRoot 'System32\whoami.exe'
    if ($def.Triggers.Count -or $def.Settings.Enabled -or $def.Settings.AllowDemandStart) { throw 'Unsafe definition' }
    $validation='OK'
    $registration='skipped'
    try { $null=$folder.RegisterTaskDefinition($name,$def,1,$user,$null,$mode) }
    catch { $validation='0x{0:X8}' -f $_.Exception.GetBaseException().HResult }
    Assert-TaskAbsent $name
    if ($CheckRegistration -and $validation -eq 'OK') {
        $created=$false
        try {
            try {
                $task=$folder.RegisterTaskDefinition($name,$def,2,$user,$null,$mode)
                $created=$true
            } catch { $registration='0x{0:X8}' -f $_.Exception.GetBaseException().HResult }
            if ($created) {
                if ($task.Enabled -or $task.Definition.Settings.AllowDemandStart -or $task.Definition.Triggers.Count) { throw 'Unsafe task' }
                $registration='disabled'
            }
        } finally {
            if ($created) {
                try { $folder.DeleteTask($name,0) } catch { throw "Check cleanup $name" }
            }
            Assert-TaskAbsent $name
        }
    }
    [pscustomobject]@{Case=$label;Validation=$validation;Registration=$registration;Absent=$true}
}
