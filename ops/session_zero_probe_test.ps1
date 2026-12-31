$ErrorActionPreference='Stop'
. "$PSScriptRoot/session_split_registration.ps1"
. "$PSScriptRoot/session_zero_probe.ps1"
$id=[Security.Principal.WindowsIdentity]::GetCurrent()
$sid=$id.User.Value
$cred=[pscredential]::new($id.Name,(ConvertTo-SecureString ([guid]::NewGuid().ToString()) -AsPlainText -Force))
$factory=New-Object -ComObject Schedule.Service
$factory.Connect()
$action=New-ZeroAction $sid 0x5321
$local=Start-Process -FilePath $action.Path -ArgumentList $action.Arguments -WindowStyle Hidden -Wait -PassThru
$receipt=Read-ZeroReceipt $local.ExitCode 0x5321
if ($receipt.Session -ne [Diagnostics.Process]::GetCurrentProcess().SessionId -or
    !$receipt.SameUser -or $receipt.Valid -or $receipt.Session -eq 0) { throw 'Wrong interactive control' }
foreach ($bad in 0,1,0x41303,0x53227f00) {
    $refused=$false
    try { $null=Read-ZeroReceipt $bad 0x5321 } catch { $refused=$true }
    if (!$refused) { throw 'Stale or missing result' }
}
for($bit=0;$bit -lt 7;$bit++) {
    $code=0x53217f00 -bxor (1 -shl ($bit+8))
    if ((Read-ZeroReceipt $code 0x5321).Valid) { throw "Missing evidence $bit" }
}
if (!(Read-ZeroReceipt 0x53217f00 0x5321).Valid -or (Read-ZeroReceipt 0x53217f06 0x5321).Valid) {
    throw 'Session mismatch'
}
'PASS G1/G2 local control, token, batch, medium integrity, session, receipt binding'

function New-ZeroFixture($Case,$Before) {
    $rights=[pscustomobject]@{Value=$Before;Original=$Before;Case=$Case;Adds=0;Removes=0;GrantAdded=$false}
    $rights|Add-Member ScriptMethod State { $this.Value }
    $rights|Add-Member ScriptMethod GrantForTrial {
        $this.Adds++
        if ($this.Value -ne 'none' -or $this.Case -eq 'refused') { throw 'Blocked' }
        $this.Value='direct'
        if ($this.Case -eq 'concurrent-grant') { throw 'Already granted elsewhere' }
        $this.GrantAdded=$true
        if ($this.Case -eq 'grant-lost') { throw 'Missing acknowledgement' }
    }
    $rights|Add-Member ScriptMethod RestoreNewGrant {
        $this.Removes++
        if ($this.Case -eq 'restore-failed') { throw 'Policy unavailable' }
        $this.Value=$this.Original
    }
    $folder=[pscustomobject]@{Case=$Case;Rights=$rights;Record=$null;Creates=0;Deletes=0;Runs=0;Contract=$false}
    $folder|Add-Member ScriptMethod GetTask {
        param($Name)
        if ($this.Case -eq 'collision') { return [pscustomobject]@{Name=$Name} }
        if (!$this.Record) { throw [IO.FileNotFoundException]::new() }
        $this.Record.Definition.Settings.Enabled=$this.Record.Enabled
        if ($this.Case -eq 'altered' -and $this.Record.Enabled) { $this.Record.Definition.Actions.Item(1).Arguments='changed' }
        if ($this.Case -eq 'wrong-dir') { $this.Record.Definition.Actions.Item(1).WorkingDirectory='C:\' }
        if ($this.Record.Queries -ge 1) { $this.Record.State=3 }
        return $this.Record
    }
    $folder|Add-Member ScriptMethod RegisterTaskDefinition {
        param($Name,$Def,$Flags,$User,$Password,$Type)
        $this.Creates++
        $subject=Resolve-SplitSid $User
        $stamp=0x5000 -bor [Convert]::ToInt32($Def.RegistrationInfo.Source.Substring($Def.RegistrationInfo.Source.Length-3),16)
        $replay=$Name.StartsWith('Demiglace-Replay-')
        $expected=if ($replay) { New-ReplayAction ([guid]$Name.Substring(17)) } else { New-ZeroAction $subject $stamp }
        $this.Contract=($Flags -eq 18 -and $Type -eq 2 -and !$Def.Settings.Enabled -and $Def.Triggers.Count -eq 0 -and
            $Def.Principal.UserId -eq $User -and $Def.Principal.RunLevel -eq 0 -and $Def.Principal.LogonType -eq 2 -and
            $Def.Actions.Item(1).Path -eq $expected.Path -and $Def.Actions.Item(1).Arguments -ceq $expected.Arguments -and
            [string]$Def.Actions.Item(1).WorkingDirectory -ieq $expected.WorkingDirectory)
        if ($this.Case -eq 'rejected') { throw 'Registration failed' }
        $Def.Principal.UserId=$User.Split('\')[-1]
        $this.Record=[pscustomobject]@{
            Path='\'+$Name;Enabled=$false;LastTaskResult=0x41303;Definition=$Def;Stamp=$stamp;Folder=$this
            Xml="<Task><Principals><Principal><UserId>$subject</UserId></Principal></Principals></Task>"
            State=3;Busy=$false;Replay=$replay;InstanceGuid=[guid]::NewGuid().ToString();Queries=0
        }
        $this.Record|Add-Member ScriptMethod GetInstances {
            $list=[pscustomobject]@{Count=[int]$this.Busy;InstanceGuid=$this.InstanceGuid}
            $list|Add-Member ScriptMethod Item { if ($args[0] -eq 1 -and $this.Count) {return $this} }
            if ($this.Busy -and $this.Replay -and $this.Folder.Case -notin 'start-lost','other-instance','signal-lost') {
                $this.Queries++
                if ($this.Queries -ge 1) { $this.Busy=$false }
            }
            return $list
        }
        $this.Record|Add-Member ScriptMethod Stop { $this.Busy=$false }
        $this.Record|Add-Member ScriptMethod Run {
            $this.Folder.Runs++
            if (!$this.Enabled -or $this.Folder.Rights.Value -notin 'direct','both','group') { throw 'Incorrect start' }
            if ($this.Folder.Case -eq 'start-lost') { $this.Busy=$true;throw 'Reply lost' }
            if ($this.Replay) {
                $this.LastTaskResult=if ($this.Folder.Case -eq 'bad-controller') { 17 } else { 0 }
                if ($this.Folder.Case -ne 'early-exit') { $this.State=4; $this.Busy=$true }
                if ($this.Folder.Case -eq 'other-instance') { return [pscustomobject]@{InstanceGuid=[guid]::NewGuid()} }
                return $this
            }
            $this.LastTaskResult=($this.Stamp -shl 16) -bor 0x7f00
            if ($this.Folder.Case -eq 'wrong-desktop') { $this.LastTaskResult+=6 }
            if ($this.Folder.Case -eq 'wrong-receipt') { $this.LastTaskResult=5 }
        }
        if ($this.Case -in 'auto','register-lost') { $this.Rights.Value=if ($this.Rights.Value -eq 'group') {'both'} else {'direct'} }
        if ($this.Case -eq 'register-lost') { throw 'Lost reply' }
        if ($this.Case -eq 'replaced') { $Def.RegistrationInfo.Source='foreign' }
        if ($this.Case -eq 'denied-late') { $this.Rights.Value='denied' }
    }
    $folder|Add-Member ScriptMethod DeleteTask {
        param($Name,$Flags)
        if ($this.Record.Enabled -or $this.Record.Busy -or $this.Record.Path -cne ('\'+$Name) -or $Flags -ne 0) {throw 'Unsafe deletion'}
        $this.Deletes++
        if ($this.Case -eq 'delete-failed') { throw 'Blocked cleanup' }
        $this.Record=$null
    }
    $svc=[pscustomobject]@{Folder=$folder;Factory=$factory}
    $svc|Add-Member ScriptMethod NewTask { $this.Factory.NewTask(0) }
    $svc|Add-Member ScriptMethod GetFolder { $this.Folder }
    return $svc
}

foreach ($policy in 'unknown','denied','drift','collision') {
    $svc=New-ZeroFixture $policy $policy
    $refused=$false
    try { $null=Invoke-ZeroTrial $svc $svc.Folder.Rights $cred $sid } catch { $refused=$true }
    if (!$refused -or $svc.Folder.Creates -or $svc.Folder.Rights.Adds) { throw "Invalid preflight $policy" }
}
'PASS G3 collisions and non-verifiable or denied policy do not register'
foreach ($row in @(
    @('ok','none',1,1,1,1,$true), @('ok','group',0,1,1,0,$true), @('ok','direct',0,1,1,0,$true),
    @('ok','both',0,1,1,0,$true), @('auto','none',0,1,1,1,$true), @('auto','group',0,1,1,1,$true),
    @('register-lost','none',0,0,1,1,$false), @('rejected','none',0,0,0,0,$false),
    @('replaced','none',0,0,0,0,$false), @('denied-late','none',0,0,1,0,$false),
    @('refused','none',1,0,1,0,$false), @('grant-lost','none',1,0,1,1,$false),
    @('concurrent-grant','none',1,0,1,0,$false),
    @('altered','none',1,0,1,1,$false), @('start-lost','none',1,1,1,1,$false),
    @('wrong-desktop','none',1,1,1,1,$false), @('wrong-receipt','none',1,1,1,1,$false),
    @('delete-failed','none',1,1,1,1,$false), @('restore-failed','none',1,1,1,1,$false)
)) {
    $case,$before,$adds,$runs,$deletes,$removes,$pass=$row
    $svc=New-ZeroFixture $case $before
    $f=$svc.Folder
    $r=Invoke-ZeroTrial $svc $f.Rights $cred $sid
    if ($r.Pass -ne $pass -or !$f.Contract -or $f.Creates -ne 1 -or $f.Runs -ne $runs -or $r.Runs -ne $runs -or
        ($case -eq 'concurrent-grant' -and ($r.GrantAdded -or $r.Final -ne 'direct')) -or
        $f.Rights.Adds -ne $adds -or $f.Rights.Removes -ne $removes -or $f.Deletes -ne $deletes -or
        ($pass -and (!$r.Absent -or !$r.Idle -or $r.Final -ne $before)) -or
        ($case -eq 'start-lost' -and !$r.Stopped) -or ($r|ConvertTo-Json).Contains($cred.GetNetworkCredential().Password)) {
        throw "$case/$before $($r|ConvertTo-Json -Compress)"
    }
}
'PASS G3/G4 19 trials, single start, automatic, temporary and concurrent grants, identity and cleanup failures'

$trial=[guid]::NewGuid()
$hex=$trial.ToString('N')
$a=New-ReplayAction $trial
$dir="C:\Program Files\DG50-$hex\experiments\aws-agent\bin\Release\net10.0-windows10.0.19041.0"
if ($a.Path -cne "C:\Program Files\DG50-$hex\dotnet\dotnet.exe" -or $a.WorkingDirectory -cne $dir -or
    $a.Arguments -cne ('exec "'+$dir+'\Agent.dll" --session-zero '+$hex)) { throw 'Unexpected controller path' }
foreach ($case in 'ok','other-instance','wrong-dir','altered','early-exit','start-lost','bad-controller','register-lost','signal-lost') {
    $svc=New-ZeroFixture $case none
    $f=$svc.Folder
    $signal=if ($case -eq 'signal-lost') { [IO.MemoryStream]::new([byte[]]::new(0)) } else { [IO.MemoryStream]::new() }
    try {
        $r=Invoke-ZeroTrial $svc $f.Rights $cred $sid $trial $signal
        $started=$case -notin 'wrong-dir','altered','register-lost'
        $notified=$case -in 'ok','bad-controller'
        if ($r.Pass -ne ($case -eq 'ok') -or !$f.Contract -or $f.Creates -ne 1 -or $f.Runs -ne [int]$started -or
            $f.Deletes -ne 1 -or !$r.Absent -or !$r.Idle -or $r.Final -ne 'none' -or
            $signal.Length -ne [int]$notified -or ($notified -and ($signal.ToArray()[0] -ne 66 -or $r.Receipt.Trial -cne $hex)) -or
            ($case -in 'other-instance','start-lost','signal-lost' -and !$r.Stopped)) {
            throw "Replay $case $($r|ConvertTo-Json -Compress)"
        }
    } finally { $signal.Dispose() }
}
$cred.Password.Dispose()
'PASS replay handoff, one matching instance, interrupted peers, action tampering, failed controller and cleanup'
