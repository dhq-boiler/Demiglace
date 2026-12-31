param(
    [switch]$CheckRegistration,
    [switch]$CheckSessionZero,
    [pscredential]$Credential,
    [string]$DesktopSid,
    [string[]]$GroupSids,
    [int]$DesktopSession,
    [string]$ExpectedAccount
)

function New-SplitDefinition($Service, $Account, $Marker) {
    $definition=$Service.NewTask(0)
    $definition.RegistrationInfo.Source=$Marker
    $definition.Principal.UserId=$Account
    $definition.Principal.LogonType=2
    $definition.Principal.RunLevel=0
    $definition.Settings.Enabled=$false
    $definition.Settings.AllowDemandStart=$false
    $definition.Settings.ExecutionTimeLimit='PT1M'
    $action=$definition.Actions.Create(0)
    $action.Path=Join-Path ([Environment]::SystemDirectory) 'whoami.exe'
    return $definition
}

function Resolve-SplitSid([string]$Account) {
    if (!$Account) { throw 'Missing task principal' }
    if ($Account -match '^S-1-') { return [Security.Principal.SecurityIdentifier]::new($Account).Value }
    if ($Account.StartsWith('.\')) { $Account=[Environment]::MachineName+$Account.Substring(1) }
    return [Security.Principal.NTAccount]::new($Account).Translate([Security.Principal.SecurityIdentifier]).Value
}

function Assert-SplitDefinition($Definition, $Sid, $Marker) {
    $p=$Definition.Principal
    if (!$Definition -or $Definition.RegistrationInfo.Source -cne $Marker -or
        (Resolve-SplitSid $p.UserId) -cne $Sid -or $p.GroupId -or $p.LogonType -ne 2 -or $p.RunLevel -ne 0 -or
        $Definition.Settings.Enabled -ne $false -or $Definition.Settings.AllowDemandStart -ne $false -or
        [Xml.XmlConvert]::ToTimeSpan($Definition.Settings.ExecutionTimeLimit) -ne [TimeSpan]::FromMinutes(1) -or
        $Definition.Triggers.Count -ne 0 -or $Definition.Actions.Count -ne 1) {
        throw 'Invalid split definition'
    }
    $action=$Definition.Actions.Item(1)
    if ($action.Type -ne 0 -or $action.Path -ine (Join-Path ([Environment]::SystemDirectory) 'whoami.exe') -or
        $action.Arguments -or $action.WorkingDirectory) { throw 'Invalid check action' }
}

function Get-SplitTask($Folder, $Name) {
    try { $task=$Folder.GetTask($Name) }
    catch {
        if ($_.Exception.GetBaseException().HResult -eq -2147024894) { return }
        throw
    }
    if (!$task) { throw 'No task lookup result' }
    return $task
}

function Assert-SplitOwner($Task, $Name, $Marker, $Sid) {
    # COM can return a different account spelling after registration. Check the persisted principal too.
    if ($Task.Path -cne ('\'+$Name) -or $Task.Definition.RegistrationInfo.Source -cne $Marker) {
        throw 'Task identity changed'
    }
    $xml=[xml]$Task.Xml
    $principals=@($xml.Task.Principals.Principal)
    if ($principals.Count -ne 1 -or (Resolve-SplitSid $principals[0].UserId) -cne $Sid -or
        (Resolve-SplitSid $Task.Definition.Principal.UserId) -cne $Sid) { throw 'Task subject changed' }
}

function Invoke-SplitTrial($Service, $Rights, [pscredential]$Principal, $Sid) {
    $ErrorActionPreference='Stop'
    $account=$Principal.UserName
    $name='Demiglace-Check-'+[guid]::NewGuid().ToString('N')
    $marker='Demiglace.Split.'+[guid]::NewGuid().ToString('N')
    $folder=$Service.GetFolder('\')
    $definition=New-SplitDefinition $Service $account $marker
    Assert-SplitDefinition $definition $Sid $marker
    if (Get-SplitTask $folder $name) { throw 'Check name already exists' }
    $before=$Rights.State()
    if ($before -notin 'none','direct','group','both') { throw 'Cannot establish batch policy' }
    $r=[ordered]@{
        Name=$name; Marker=$marker; Registration='unknown'; Verified=$false; Cleanup='pending'; Absent=$false
        NeverRan=$false; Failure='none'
        Before=$before; During='unknown'; AfterDelete='unknown'; Restored=$false; Final='unknown'
    }
    $deleting=$false
    try {
        # TASK_CREATE | TASK_DONT_ADD_PRINCIPAL_ACE. Never update or permit demand start.
        try {
            $null=$folder.RegisterTaskDefinition($name,$definition,18,$account,$Principal.GetNetworkCredential().Password,2)
            $r.Registration='accepted'
        } catch { $r.Registration='0x{0:X8}' -f $_.Exception.GetBaseException().HResult }
        $task=Get-SplitTask $folder $name
        if ($task) {
            Assert-SplitOwner $task $name $marker $Sid
            $r.During=$Rights.State()
            Assert-SplitDefinition $task.Definition $Sid $marker
            $r.Verified=($task.Enabled -eq $false -and $task.State -eq 1)
            $r.NeverRan=($task.LastTaskResult -eq 0x41303)
        }
    } catch {
        $r.Verified=$false
        $r.Failure=if ($_.Exception.Message -in 'Task identity changed','Task subject changed','Invalid split definition','Invalid check action') {
            $_.Exception.Message
        } else { 'Readback failed' }
    }
    finally {
        try {
            $current=Get-SplitTask $folder $name
            if ($current) {
                Assert-SplitOwner $current $name $marker $Sid
                if ($r.During -eq 'unknown') {
                    try { $r.During=$Rights.State() } catch { $r.During='unknown' }
                }
                $deleting=$true
                $folder.DeleteTask($name,0)
                $r.Cleanup='deleted'
            } else { $r.Cleanup='not-found' }
        } catch { $r.Cleanup='unconfirmed' }
        try { $r.Absent=!(Get-SplitTask $folder $name) } catch { $r.Absent=$false }
        $added=($before -eq 'none' -and $r.During -eq 'direct') -or ($before -eq 'group' -and $r.During -eq 'both')
        try {
            $r.AfterDelete=$Rights.State()
            if ($added -and $r.AfterDelete -eq $r.During -and $r.Absent -and $deleting) {
                $Rights.RestoreNewGrant()
                $r.Restored=$true
            }
        } catch { $r.Restored=$false }
        try { $r.Final=$Rights.State() } catch { $r.Final='unknown' }
    }
    $r.Pass=($r.Registration -eq 'accepted' -and $r.Verified -and $r.NeverRan -and $r.Cleanup -eq 'deleted' -and
        $r.Absent -and $r.Before -eq $r.Final -and
        ($r.During -eq $before -or $added) -and
        ($r.AfterDelete -eq $before -or $r.Restored))
    [pscustomobject]$r
}

function Assert-SplitAccount([string]$Expected, [string]$Actual) {
    # Inferring the target from the credential would let a credential for the wrong host select its own target.
    $parts=$Expected.Split('\')
    if ($parts.Count -ne 2 -or $parts[0] -ine [Environment]::MachineName -or
        [string]::IsNullOrWhiteSpace($parts[1]) -or $Expected -ine $Actual) {
        throw 'Unexpected check target'
    }
}

function Assert-SplitContext($Admin, $RegistrarSid, $TargetSid, $Session, $ShellSid, $Groups) {
    if ($Admin -ne $true -or !$RegistrarSid -or $RegistrarSid -eq $TargetSid -or
        $TargetSid -cnotmatch '\AS-1-5-21-[0-9]+-[0-9]+-[0-9]+-[0-9]+\z' -or
        $Session -le 0 -or $ShellSid -cne $TargetSid -or
        $Groups -notcontains 'S-1-5-32-545' -or $Groups -contains 'S-1-5-32-544' -or
        $Groups -contains $TargetSid -or ($Groups | Where-Object {$_ -cnotmatch '\AS-1-[0-9]+(-[0-9]+)+\z'})) {
        throw 'An administrator and a distinct standard desktop owner are required'
    }
}

if ($MyInvocation.InvocationName -eq '.') { return }
$ErrorActionPreference='Stop'
$id=[Security.Principal.WindowsIdentity]::GetCurrent()
$service=New-Object -ComObject Schedule.Service
$service.Connect()
if ($CheckSessionZero -and $CheckRegistration) { throw 'Choose one probe only' }
if (!$CheckRegistration -and !$CheckSessionZero) {
    $marker='Demiglace.Split.'+[guid]::NewGuid().ToString('N')
    $definition=New-SplitDefinition $service $id.Name $marker
    Assert-SplitDefinition $definition $id.User.Value $marker
    [pscustomobject]@{Definition='disabled';Registration='skipped'}
    return
}
if (!$Credential) { throw 'Unexpected check target' }
Assert-SplitAccount $ExpectedAccount $Credential.UserName
$account=$ExpectedAccount
$session=[Diagnostics.Process]::GetCurrentProcess().SessionId
if (!$Credential.Password.Length -or $session -ne $DesktopSession -or
    [Security.Principal.NTAccount]::new($account).Translate([Security.Principal.SecurityIdentifier]).Value -ne $DesktopSid) {
    throw 'Unexpected check target'
}
. "$PSScriptRoot/aws_session_identity.ps1"
$admin=([Security.Principal.WindowsPrincipal]::new($id)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$owner=Get-DemiglaceDesktopSid
Assert-SplitContext $admin $id.User.Value $DesktopSid $session $owner.Value $GroupSids
if ((Get-LocalGroupMember -SID 'S-1-5-32-544').SID.Value -contains $DesktopSid) { throw 'Administrator refused' }
if (!('Demiglace.SessionBatchRights' -as [type])) { Add-Type -Path "$PSScriptRoot/session_split_rights.cs" }
if ($CheckSessionZero) { . "$PSScriptRoot/session_zero_probe.ps1" }
$policy=[Demiglace.SessionBatchRights]::new($DesktopSid,$GroupSids,[bool]$CheckSessionZero)
try {
    if ($CheckSessionZero) { Invoke-ZeroTrial $service $policy $Credential $DesktopSid }
    else { Invoke-SplitTrial $service $policy $Credential $DesktopSid }
}
finally { $policy.Dispose() }
