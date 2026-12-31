$ErrorActionPreference='Stop'
. "$PSScriptRoot/session_split_registration.ps1"
Add-Type -Path "$PSScriptRoot/session_split_rights.cs"
$who=[Security.Principal.WindowsIdentity]::GetCurrent()
$account=$who.Name
$sid=$who.User.Value
$credential=[pscredential]::new($account,(ConvertTo-SecureString ([guid]::NewGuid().ToString()) -AsPlainText -Force))
$factory=New-Object -ComObject Schedule.Service
$factory.Connect()

function Assert-Rejected([scriptblock]$Action, [string]$Reason) {
    try { & $Action }
    catch { if ($_.Exception.Message -like $Reason) { return }; throw }
    throw "Should have stopped: $Reason"
}

$desktop='S-1-5-21-101-102-103-1002'
$admin='S-1-5-21-101-102-103-1001'
$users=@('S-1-5-32-545','S-1-1-0')
$target=[Environment]::MachineName+'\lab-subject'
Assert-SplitAccount $target $target.ToLowerInvariant()
foreach ($wrong in '', 'lab-subject', '.\lab-subject', ('other-'+$target), ($target+'\extra'), ([Environment]::MachineName+'\')) {
    Assert-Rejected { Assert-SplitAccount $wrong $wrong } 'Unexpected check target'
}
Assert-Rejected { Assert-SplitAccount $target ($target+'2') } 'Unexpected check target'
Assert-Rejected { & "$PSScriptRoot/session_split_registration.ps1" -CheckSessionZero -Credential $credential } 'Unexpected check target'
Assert-SplitContext $true $admin $desktop 6 $desktop $users
foreach ($case in @(
    @($false,$admin,$desktop,6,$desktop,$users),
    @($true,$desktop,$desktop,6,$desktop,$users),
    @($true,$admin,$desktop,0,$desktop,$users),
    @($true,$admin,$desktop,6,$admin,$users),
    @($true,$admin,$desktop,6,$desktop,($users+'S-1-5-32-544')),
    @($true,$admin,$desktop,6,$desktop,($users+'bad')),
    @($true,$admin,$desktop,6,$desktop,@('S-1-1-0'))
)) { Assert-Rejected { Assert-SplitContext @case } 'An administrator*' }
Assert-Rejected { & "$PSScriptRoot/session_split_registration.ps1" -CheckRegistration } 'Unexpected check target'
if ((& "$PSScriptRoot/session_split_registration.ps1").Registration -cne 'skipped') { throw 'Default was not inert' }
'PASS G1 separate registrar, matching standard desktop owner, default inert'

$marker='Demiglace.Split.'+[guid]::NewGuid().ToString('N')
foreach ($change in @(
    {$d.Settings.Enabled=$true}, {$d.Settings.AllowDemandStart=$true},
    {$d.Settings.ExecutionTimeLimit='PT5M'},
    {$d.Principal.RunLevel=1}, {$d.Principal.LogonType=3},
    {$null=$d.Triggers.Create(1)}, {$null=$d.Actions.Create(0)},
    {$d.Actions.Item(1).Arguments='extra'}, {$d.Actions.Item(1).Path='other.exe'},
    {$d.Actions.Item(1).WorkingDirectory='C:\'}, {$d.RegistrationInfo.Source='unexpected'}
)) {
    $d=New-SplitDefinition $factory $account $marker
    Assert-SplitDefinition $d $sid $marker
    & $change
    Assert-Rejected { Assert-SplitDefinition $d $sid $marker } 'Invalid *'
}
'PASS G2 real in-memory definitions reject runnable, elevated or modified checks'

function New-SplitFixture([string]$Case,[string]$Initial) {
    $rights=[pscustomobject]@{Value=$Initial;Original=$Initial;Removals=0;Case=$Case}
    $rights | Add-Member ScriptMethod State { return $this.Value }
    $rights | Add-Member ScriptMethod RestoreNewGrant {
        $this.Removals++
        if ($this.Case -eq 'revoke-error') { throw 'No revoke' }
        $this.Value=$this.Original
    }
    $folder=[pscustomobject]@{
        Case=$Case; Rights=$rights; Reads=0; Creates=0; Deletes=0; Stored=$null; Contract=$false
    }
    $folder | Add-Member ScriptMethod GetTask {
        param($Name)
        $this.Reads++
        if ($this.Case -eq 'collision') { return [pscustomobject]@{Name=$Name} }
        if ($this.Case -eq 'denied' -or ($this.Case -eq 'lost-read' -and $this.Reads -eq 2) -or
            ($this.Case -eq 'final-unknown' -and $this.Reads -eq 4)) { throw [UnauthorizedAccessException]::new() }
        if (!$this.Stored) { throw [IO.FileNotFoundException]::new() }
        if ($this.Case -eq 'replaced' -and $this.Reads -eq 3) { $this.Stored.Definition.RegistrationInfo.Source='foreign' }
        return $this.Stored
    }
    $folder | Add-Member ScriptMethod RegisterTaskDefinition {
        param($Name,$Definition,$Flags,$User,$Password,$Mode)
        $this.Creates++
        $this.Contract=($Name -cmatch '^Demiglace-Check-[0-9a-f]{32}$' -and $Flags -eq 18 -and
            $Mode -eq 2 -and $User -eq $Definition.Principal.UserId -and $Password.Length -eq 36)
        if ($this.Case -eq 'rejected') { throw [UnauthorizedAccessException]::new() }
        $subject=Resolve-SplitSid $User
        if ($this.Case -eq 'wrong-xml') { $subject='S-1-5-18' }
        if ($this.Case -eq 'wrong-com') { $Definition.Principal.UserId='S-1-5-18' }
        if ($this.Case -eq 'alias') { $Definition.Principal.UserId=$User.Split('\')[-1] }
        $xml="<Task><Principals><Principal><UserId>$subject</UserId></Principal></Principals></Task>"
        $this.Stored=[pscustomobject]@{Path='\'+$Name;Definition=$Definition;Xml=$xml;Enabled=$false;State=1;LastTaskResult=0x41303}
        if ($this.Case -eq 'unknown-run') { $this.Stored.LastTaskResult=0 }
        if ($this.Case -in 'grant','lost-response','lost-read','lost-delete','revoke-error','bad-readback') {
            $this.Rights.Value=if ($this.Rights.Original -eq 'group') { 'both' } else { 'direct' }
        }
        if ($this.Case -eq 'drift') { $this.Rights.Value='drift' }
        if ($this.Case -eq 'bad-readback') { $this.Stored.Enabled=$true }
        if ($this.Case -eq 'lost-response') { throw [TimeoutException]::new() }
        return $this.Stored
    }
    $folder | Add-Member ScriptMethod DeleteTask {
        param($Name,$Flags)
        if ($Flags -ne 0 -or $this.Stored.Path -cne ('\'+$Name)) { throw 'Wrong deletion' }
        $this.Deletes++
        if ($this.Case -eq 'delete-error') { throw [UnauthorizedAccessException]::new() }
        $this.Stored=$null
        if ($this.Case -eq 'lost-delete') { throw [TimeoutException]::new() }
    }
    $service=[pscustomobject]@{Folder=$folder;Factory=$factory}
    $service | Add-Member ScriptMethod NewTask { return $this.Factory.NewTask(0) }
    $service | Add-Member ScriptMethod GetFolder { return $this.Folder }
    return $service
}

foreach ($test in 'collision','denied','pre-denied','pre-unknown') {
    $initial=switch ($test) { 'pre-denied' {'denied'} 'pre-unknown' {'unknown'} default {'none'} }
    $svc=New-SplitFixture $test $initial
    $reason=switch ($test) { 'collision' {'Check name*'} 'denied' {'*GetTask*'} default {'Cannot establish*'} }
    Assert-Rejected { Invoke-SplitTrial $svc $svc.Folder.Rights $credential $sid } $reason
    if ($svc.Folder.Creates -or $svc.Folder.Deletes -or $svc.Folder.Rights.Removals) { throw "Precheck $test" }
}
'PASS G3 collisions, unreadable scheduler, denied and ambiguous rights stop before creation'

foreach ($row in @(
    @('success','none',1,0,$true,$true), @('grant','none',1,1,$true,$true),
    @('grant','group',1,1,$true,$true),
    @('alias','none',1,0,$true,$true), @('unknown-run','none',1,0,$true,$false),
    @('wrong-com','none',0,0,$false,$false), @('wrong-xml','none',0,0,$false,$false),
    @('success','direct',1,0,$true,$true), @('success','group',1,0,$true,$true),
    @('success','both',1,0,$true,$true), @('rejected','none',0,0,$true,$false),
    @('replaced','none',0,0,$false,$false), @('lost-response','none',1,1,$true,$false),
    @('lost-read','none',1,1,$true,$false), @('bad-readback','none',1,1,$true,$false),
    @('delete-error','none',1,0,$false,$false), @('lost-delete','none',1,1,$true,$false),
    @('drift','none',1,0,$true,$false), @('revoke-error','none',1,1,$true,$false),
    @('final-unknown','none',1,0,$false,$false)
)) {
    $test,$initial,$deletes,$revokes,$absent,$pass=$row
    $svc=New-SplitFixture $test $initial
    $f=$svc.Folder
    $outcome=Invoke-SplitTrial $svc $f.Rights $credential $sid
    if ($f.Creates -ne 1 -or !$f.Contract -or $f.Deletes -ne $deletes -or $f.Rights.Removals -ne $revokes -or
        $outcome.Absent -ne $absent -or $outcome.Pass -ne $pass -or
        ($pass -and $outcome.Final -ne $initial) -or ($outcome|ConvertTo-Json).Contains($credential.GetNetworkCredential().Password)) {
        throw "$test/$initial result $($outcome | ConvertTo-Json -Compress)"
    }
}
$credential.Password.Dispose()
'PASS G4 one create only, readback, ownership, lost replies, cleanup, isolated grant rollback and failures'
