$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$raw=(Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'guest.ps1') -Encoding Ascii).Replace([string][char]13,'')
$line='    $act = New-ScheduledTaskAction'
if (!$raw.Contains($line)){ throw 'missing setup' }
$raw=$raw.Replace($line,'    if ($scenario -eq ''setup'') {throw ''fixture''}'+[Environment]::NewLine+$line)
$i=$raw.IndexOf('$stage = ''task-setup''')
$j=$raw.IndexOf('$stage = ''result''')
$body=$raw.Substring($i,$j-$i).Replace('[Diagnostics.Stopwatch]::StartNew()', '$script:clock')
$a=$raw.IndexOf('function Read-TrialTask')
$b=$raw.IndexOf('function Clear-TrialLogin')
$helpers=$raw.Substring($a,$b-$a)
$a=$raw.IndexOf('finally {'+[char]10+'    if ($restoreLog)')
$b=$raw.IndexOf('if (!$bound)', $a)
$body="try {"+[char]10+$body+[char]10+'$stage = ''result''} '+$raw.Substring($a,$b-$a)
$a=$raw.IndexOf('try {'+[char]10+'    if ($ownedTask)')
$b=$raw.IndexOf('try {',$a+5)
$cleanupBlock=[scriptblock]::Create($raw.Substring($a,$b-$a))
# Bind outside operations to fakes so no task is registered and no process is created.
$names=[ordered]@{
 'Register-ScheduledTask'='Save-SyntheticTask';'Start-ScheduledTask'='Start-SyntheticTask'
 'Stop-ScheduledTask'='Stop-SyntheticTask';'Unregister-ScheduledTask'='Remove-SyntheticTask'
 'Get-ScheduledTaskInfo'='Get-SyntheticInfo';'Get-ScheduledTask'='Get-SyntheticTask'
 'Test-Path'='Test-SyntheticPath';'Start-Sleep'='Wait-SyntheticStep';'Get-Date'='Get-SyntheticTime'
 'Get-Process '='Get-SyntheticShell ';'Get-WinEvent '='Get-SyntheticEvent '
 '[Security.Principal.NTAccount]::new($user).Translate([Security.Principal.SecurityIdentifier]).Value'='$script:resolvedSid'
 "[Diagnostics.Process]::GetProcessesByName('Guest')"='(Get-SyntheticProcesses)'
 '[System.Diagnostics.Eventing.Reader.EventLogConfiguration]::new($channel)'='(New-SyntheticLog $channel)'
 '[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()'='$script:nowSeconds'
}
foreach($op in $names.Keys){
 if (!$body.Contains($op) -and !$helpers.Contains($op)){throw "missing fake $op"}
 $body=$body.Replace($op,$names[$op])
 $suffix=if ($op -eq 'Get-ScheduledTask'){' '}else{''}
 $helpers=$helpers.Replace($op+$suffix,$names[$op]+$suffix)
}
if ($helpers -match 'Diagnostics\.Process|EventLogConfiguration' -or !$helpers.Contains('(New-SyntheticLog $channel)')) {throw 'unexpected lookup'}
$block=[scriptblock]::Create($body)
$observers=[scriptblock]::Create($helpers)
$allow=@('New-ScheduledTaskAction','New-ScheduledTaskPrincipal','New-ScheduledTaskSettingsSet','Join-Path',
 'New-TimeSpan','Out-Null','Find-GuestProcess','Get-ReadyBucket','Read-GuestSession','Read-StopReason',
 'Read-TrialTask','Read-TrialProcess','Read-HistoryEnabled','Set-TrialHistory','Check-Time','Remove-TrialTask',
 'Get-SyntheticProcesses','Get-SyntheticShell','Get-SyntheticEvent','Where-Object','New-SyntheticLog')
foreach($part in $block,$observers,$cleanupBlock){
 foreach($cmd in $part.Ast.FindAll({param($n) $n -is [System.Management.Automation.Language.CommandAst]},$true)){
  if (($names.Values -notcontains $cmd.GetCommandName()) -and $cmd.GetCommandName() -notin $allow){throw ('unmocked command '+$cmd.GetCommandName())}
 }
}
. $observers
$channel='Microsoft-Windows-TaskScheduler/Operational'
$deadline=1000
$script:nowSeconds=0
$script:enabled=$true
$script:logSaves=0
$script:logDisposals=0
function New-SyntheticLog ($log) {
 if ($log -cne $channel){throw 'wrong event log'}
 $config=[pscustomobject]@{IsEnabled=$script:enabled}
 $config|Add-Member -MemberType ScriptMethod -Name SaveChanges -Value {
  $script:logSaves++
  if ($scenario -in 'restore-failed','rollback-failed' -and !$this.IsEnabled){return}
  if ($scenario -eq 'window-changed' -and $this.IsEnabled){$script:nowSeconds=$deadline-520}
  $script:enabled=$this.IsEnabled
  if ($scenario -eq 'enable-lost' -and $this.IsEnabled){throw 'private save response'}
 }
 $config|Add-Member -MemberType ScriptMethod -Name Dispose -Value {$script:logDisposals++}
 return $config
}
$name='synthetic'
$desk=@([pscustomobject]@{SessionId=3})
function Get-SyntheticProcesses {
 if ($scenario -eq 'lookup-denied') {throw 'private lookup error'}
 if ($scenario -notin 'captured','conflict','multiple','not-exited','other-session','wrong-path','old-process','late-process','same-name','runtime','modules-denied','modules-partial','exit-during-read','short-app') {return}
 if ($scenario -eq 'late-process' -and $script:elapsed -lt 4) {return}
 $times=if ($scenario -in 'multiple','same-name'){2}else{1}
 for($p=1;$p -le $times;$p++){
  $file=if ($scenario -eq 'wrong-path' -or ($scenario -eq 'same-name' -and $p -eq 1)){'C:\unrelated\Guest.exe'}else{"$root\app\Guest.exe"}
  $process=[pscustomobject]@{
   SessionId=$(if($scenario -eq 'other-session'){4}else{3})
   StartTime=$(if($scenario -eq 'old-process'){$started.AddSeconds(-1)}else{$started})
   MainModule=[pscustomobject]@{FileName=$file}
   SafeHandle=1;HasExited=($scenario -ne 'not-exited');ExitCode=$(if($scenario -in 'conflict','captured'){[int]0xC0000135}else{0})
   Disposed=$false
  }
  $process|Add-Member -MemberType ScriptMethod -Name Dispose -Value {$this.Disposed=$true}
  if ($scenario -in 'runtime','modules-denied','modules-partial','exit-during-read','short-app') {
   $process.PSObject.Properties.Remove('HasExited')
   $end=if ($scenario -eq 'short-app'){1550}else{77626}
   $process|Add-Member -MemberType ScriptProperty -Name HasExited -Value {$script:clock.ElapsedMilliseconds -ge $this.Duration}
   $process|Add-Member -NotePropertyName Duration -NotePropertyValue $end
   $process|Add-Member -NotePropertyName ExitTime -NotePropertyValue $started.AddMilliseconds($end)
   $process|Add-Member -NotePropertyName Modules -NotePropertyValue @()
   $process|Add-Member -MemberType ScriptMethod -Name Refresh -Value {
    if ($scenario -eq 'modules-denied' -or ($scenario -eq 'modules-partial' -and $script:elapsed -eq 2)){throw 'private trace'}
    $this.Modules=@()
    foreach ($dll in 'hostfxr.dll','hostpolicy.dll','coreclr.dll','clrjit.dll','Guest.dll','PresentationFramework.dll','wpfgfx_cor3.dll','private.dll'){
     $beforeApp=if ($scenario -eq 'short-app'){$script:elapsed -lt 0.35}else{$script:elapsed -lt 75}
     if ($beforeApp -and $dll -notin 'hostfxr.dll','hostpolicy.dll','coreclr.dll'){continue}
     $this.Modules+=[pscustomobject]@{ModuleName=$dll;FileName="$root\app\$dll"}
    }
    $this.Modules+=[pscustomobject]@{ModuleName='Guest.dll';FileName='C:\private\Guest.dll'}
    if ($scenario -eq 'exit-during-read'){$script:elapsed=78;$script:clock.ElapsedMilliseconds=78000}
   }
  }
  $script:handles.Add($process)
  $process
 }
}
function Get-SyntheticShell ($Name,[switch]$IncludeUserName,$ErrorAction) {
 if($scenario -eq 'no-session'){return}
 if($scenario -eq 'shell-denied'){throw 'private shell error'}
 if($scenario -eq 'other-user'){return [pscustomobject]@{SessionId=3;UserName='someone else'}}
 [pscustomobject]@{SessionId=$(if($scenario -eq 'changed-session'){4}else{3});UserName="$env:COMPUTERNAME\synthetic"}
}
function Get-SyntheticEvent ($ListLog,$LogName,$FilterXPath,$MaxEvents,$ErrorAction) {
 if($ListLog){
  if($scenario -eq 'history-denied'){throw 'private history error'}
  if($scenario -eq 'history-changed' -and $script:launches){return [pscustomobject]@{IsEnabled=$false}}
  return [pscustomobject]@{IsEnabled=$script:enabled}
 }
 if($MaxEvents -ne 33 -or !$FilterXPath.Contains("\$task'") -or !$FilterXPath.Contains('TimeCreated')){throw 'not scoped'}
 if($scenario -eq 'event-denied'){throw 'private event error'}
 if($scenario -eq 'too-many'){return @(1..33)}
 $events=switch($scenario){
  'termination' {111,110}
  'requested' {111,330,100,110}
  'limit' {329,111,100}
  'battery' {327,100}
  'idle' {328,100}
  'start-failed' {103,110}
  'action-failed' {203,100}
  'other-action' {203,100}
  'orphan' {329}
  'other-task' {329,100}
  'other-instance' {329,100}
  'contradiction' {329,330,100}
  'trigger' {108,110}
  default {100}
 }
 foreach($n in $events){
  $field=if($n -in 100,103,110,111){'InstanceId'}else{'TaskInstanceId'}
  $id=if($scenario -eq 'other-instance' -and $n -eq 329){'b'*32}else{'a'*32}
  $key=if($scenario -eq 'other-task'){'unrelated'}else{$task}
  $file=if($scenario -eq 'other-action'){'other.exe'}else{"$root\app\Guest.exe"}
  $row=[pscustomobject]@{Id=$n;Xml="<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><EventData><Data Name='TaskName'>\$key</Data><Data Name='$field'>$id</Data><Data Name='ActionName'>$file</Data><Data Name='UserContext'>private</Data></EventData></Event>"}
  $row|Add-Member -MemberType ScriptMethod -Name ToXml -Value {return $this.Xml}
  $row
 }
}
function Save-SyntheticTask ($TaskName,$TaskPath,$Action,$Principal,$Settings) {
 if ($TaskPath -cne '\' -or $TaskName -cne $task -or $script:definition){throw 'task scope'}
 if ($Action.Arguments -cne $attempt){throw 'unbound task'}
 $script:registeredAction=$Action
 $script:definition=New-ScheduledTask -Action $Action -Principal $Principal -Settings $Settings
 if($scenario -eq 'registration'){throw 'fixture registration'}
}
function Get-SyntheticTask ($TaskName,$TaskPath,$ErrorAction) {
 if ($TaskPath -cne '\'){throw 'task path'}
 if ($TaskName -ceq $task -and !$script:definition -and $ErrorAction -ceq 'Stop'){
  if ($scenario -eq 'readback-denied'){throw 'access denied'}
  throw [Management.Automation.ErrorRecord]::new([Exception]::new('absent'),'CmdletizationQuery_NotFound,Get-ScheduledTask','ObjectNotFound',$null)
 }
 if ($TaskName -cne $task -or !$script:definition){throw 'task identity'}
 if ($scenario -eq 'principal'){return [pscustomobject]@{Principal=[pscustomobject]@{LogonType='S4U';RunLevel='Limited'}}}
 if ($scenario -eq 'foreign') { $script:definition.Actions[0].Arguments='2'*32 }
 if ($scenario -eq 'foreign-user') { $script:definition.Principal.UserId='S-1-5-18' }
 if ($scenario -eq 'foreign-domain') { $script:definition.Principal.UserId="other\$name" }
 if ($scenario -eq 'qualified-user') { $script:definition.Principal.UserId="$env:COMPUTERNAME\$name" }
 if ($scenario -eq 'short-user') { $script:definition.Principal.UserId=$name }
 if ($scenario -like 'limit-*'){$script:definition.Settings.ExecutionTimeLimit='PT'+$scenario.Split('-')[1]+'S'}
 $running=$scenario -eq 'timeout' -or ($scenario -eq 'short-app' -and $script:elapsed -lt 1.55) -or
  ($scenario -like 'stop-*' -and $script:elapsed -lt [double]($scenario.Split('-')[1])) -or
  ($scenario -in 'runtime','modules-denied','modules-partial','exit-during-read' -and $script:elapsed -lt 77.626)
 return [pscustomobject]@{Principal=$script:definition.Principal;Actions=$script:definition.Actions;Triggers=$null
  Settings=$script:definition.Settings;State=$(if($running -and !$script:stopCount){'Running'}else{'Ready'})}
}
function Start-SyntheticTask ($TaskName,$TaskPath) {
 if ($TaskPath -cne '\' -or $TaskName -cne $task -or !$script:enabled -or $script:launches++){throw 'bad start'}
 if ($scenario -in 'dispatch','rollback-failed'){throw 'fixture dispatch'}
}
function Stop-SyntheticTask ($TaskName,$TaskPath) {
 if ($TaskPath -cne '\' -or $TaskName -cne $task -or $script:stopCount++){throw 'bad stop'}
}
function Remove-SyntheticTask ($TaskName,$TaskPath,[switch]$Confirm) {
 if ($TaskPath -cne '\' -or $TaskName -cne $task -or $Confirm){throw 'bad unregister'}
 if ($scenario -ne 'still-registered'){$script:definition=$null}
}
function Get-SyntheticInfo ($TaskName,$TaskPath) {
 if ($TaskPath -cne '\' -or $TaskName -cne $task){throw 'wrong task'}
 if ($scenario -eq 'observe'){throw 'fixture'}
 $last=[datetime]::new(2027,1,1)
 if ($scenario -eq 'delayed' -and $script:elapsed -lt 6) {return [pscustomobject]@{LastTaskResult=0x41303;LastRunTime=$last.AddDays(-1)}}
 if ($scenario -in 'never-ran','timeout','unobserved','stop-68'){$last=$last.AddDays(-1)}
 if ($scenario -eq 'future'){$last=$last.AddDays(1)}
 return [pscustomobject]@{LastTaskResult=$code;LastRunTime=$last}
}
function Test-SyntheticPath ($LiteralPath, $PathType) {
 if ($LiteralPath -like '*\progress.bin') {return $scenario -eq 'stale'}
 if ($scenario -eq 'late-receipt'){
  if ($script:elapsed -lt 130){return $false}
  Wait-SyntheticStep -Milliseconds 1
 }
 if ($scenario -eq 'unreadable-receipt'){throw 'fixture'}
 if ($scenario -eq 'unreadable-failure'){throw 'unexpected receipt access'}
 return $scenario -ne 'no-receipt'
}
function Wait-SyntheticStep ($Seconds,$Milliseconds) {
 $script:clock.ElapsedMilliseconds+=1000*$Seconds+$Milliseconds
 $script:elapsed=$script:clock.ElapsedMilliseconds/1000
 if ($script:elapsed -gt 136){throw 'unbounded wait'}
}
function Get-SyntheticTime { return [datetime]::new(2027,1,1).AddSeconds($script:elapsed) }
$local=[pscustomobject]@{SID=[pscustomobject]@{Value='S-1-5-21-80000000-80000000-80000000-1100'}}
$root='C:\Program Files\synthetic'
$out=Join-Path $root 'result'
$task='Unregistered'
$attempt='3'*32
function Assert-Stage ($scenario, $expected, $code=0) {
 $script:enabled=$scenario -notin 'disabled','enable-lost','restore-failed','rollback-failed','window-changed','dispatch','observe'
 $script:logSaves=$script:logDisposals=$script:stopCount=$script:launches=0
 $ownedTask=$restoreLog=$false
 $report=@{ok=$false}
 $script:elapsed=0
 $script:clock=[pscustomobject]@{ElapsedMilliseconds=0}
 $script:handles=[System.Collections.Generic.List[object]]::new()
 $script:definition=$null
 $stage='sentinel'
 $diagnostic=$null
 try {. $block}catch{
  if ($_.Exception.Message -notin @('fixture registration','principal','action','fixture dispatch','fixture','reuse','limit','cutoff','private history error') -and
      !($scenario -eq 'enable-lost' -and $_.Exception.Message.Contains('private save response'))){throw}
 }
 if ($stage -cne $expected){throw "$scenario expected $expected, got $stage"}
 if (@($script:handles | Where-Object {!$_.Disposed}).Count){throw 'leaked handle'}
 $script:latest=$diagnostic
 if ($stage -in 'task-setup','task-register','task-check','task-start','task-window','task-history','task-history-rollback') {
  if ($null -ne $diagnostic){throw 'result before dispatch'}
 } else {
  if ($diagnostic.taskObserved -ne ($scenario -notin 'observe','never-ran','unobserved','future')){throw "$scenario wrong dispatch observation"}
  if ($stage -eq 'task-observe' -or ($stage -eq 'task-timeout' -and $scenario -ne 'running')) {
   if ($diagnostic.ContainsKey('exitCode')){throw 'unconfirmed exit'}
  } else {
   $hex=[BitConverter]::ToString([BitConverter]::GetBytes($code)[3..0]).Replace('-','')
   if ($diagnostic.exitCode -cne $hex -or $hex -cnotmatch '^[0-9A-F]{8}$'){throw "$scenario expected $hex"}
   Write-Output "$scenario -> $stage 0x$hex"
   return
  }
 }
 Write-Output "$scenario -> $stage (no final value)"
}
Assert-Stage ok result
# BUG-50/G2: a delayed but valid receipt at the next poll after 77.626s must not be lost.
Assert-Stage stop-78 result
if ($script:elapsed -ne 78) {throw 'G2 late receipt'}
Assert-Stage late-receipt task-timeout
Assert-Stage not-exited task-timeout
foreach ($t in @(@('stop-129.999','result'),@('stop-130','result'),@('stop-130.001','task-timeout'))){
 Assert-Stage $t[0] $t[1]
 if ($script:elapsed -ne 130 -or $script:latest.runtime.limitSeconds -ne 120){throw 'G2 observer bound'}
}
foreach ($seconds in 119,120,121) {
 $expect=if ($seconds -eq 120){'result'}else{'task-check'}
 Assert-Stage "limit-$seconds" $expect
 if ($script:launches -ne [int]($seconds -eq 120)){throw 'G2 settings not enforced'}
}
# 330s for the guardian, 130s for the observer, 60s to clean up and send.
foreach ($left in 519,520,521) {
 $script:nowSeconds=$deadline-$left
 $expect=if ($left -gt 520){'result'}else{'task-window'}
 Assert-Stage ok $expect
 if ($script:launches -ne [int]($left -gt 520)){throw 'G2 recovery budget'}
}
$script:nowSeconds=0
Assert-Stage delayed result
Assert-Stage observe task-observe
Assert-Stage setup task-setup
Assert-Stage stale task-setup
Assert-Stage registration task-register
Assert-Stage principal task-check
Assert-Stage foreign task-check
Assert-Stage foreign-user task-check
Assert-Stage foreign-domain task-check
$script:resolvedSid=$local.SID.Value
Assert-Stage qualified-user result
Assert-Stage short-user result
$script:resolvedSid='S-1-5-18'
Assert-Stage short-user task-check
Assert-Stage dispatch task-start
Assert-Stage timeout task-timeout 0x445001
Assert-Stage no-receipt task-receipt
Assert-Stage unreadable-receipt task-receipt
Assert-Stage unreadable-failure task-exit 1
Assert-Stage future task-exit 1
Assert-Stage never-ran task-not-run 0x41303
Assert-Stage running task-timeout 0x41301
Assert-Stage missing-file task-path 0x80070002
Assert-Stage missing-directory task-path ([uint32]2147942403)
Assert-Stage access task-access ([uint32]2147942405)
Assert-Stage unknown task-exit 1
Assert-Stage unobserved task-exit 0x41306
Assert-Stage directory task-exit 0x8007010B
Assert-Stage dependency task-exit 0xC0000135
Assert-Stage runtime task-exit 0xE0434352
Assert-Stage runtime-unsigned task-exit ([uint32]3762504530)
Assert-Stage sign-bit task-exit ([int]::MinValue)
Assert-Stage positive task-exit ([int]::MaxValue)
Assert-Stage unknown-high task-exit ([uint32]4294967295)
Assert-Stage invalid task-observe $null
Assert-Stage invalid-string task-observe '0'
Assert-Stage startup app-start 0x445001
Assert-Stage target app-target 0x445002
Assert-Stage render app-render 0x445003
Assert-Stage overlay app-overlay 0x445004
Assert-Stage isolation app-isolation 0x445005
Assert-Stage save app-save 0x445006
Assert-Stage exception app-exception 0x445007
Assert-Stage guard app-guard 0x445008
Assert-Stage frame app-frame-write 0x445009
Assert-Stage report app-receipt-write 0x44500A
Assert-Stage existing app-output-exists 0x44500B
Assert-Stage denied app-output-denied 0x44500C
Assert-Stage shutdown app-shutdown 0x44500D
Assert-Stage marker app-progress-write 0x44500E
Assert-Stage reserved task-exit 0x44500F

# BUG-50: the same terminal scheduler status once hid all four histories.
foreach($test in @(
 @('stop-2',$false,$true,'early'),@('stop-8',$true,$true,'middle'),
 @('stop-60',$true,$true,'near'),@('stop-68',$true,$false,'late'))){
 Assert-Stage $test[0] task-exit 0x41306
 $o=$script:latest.observation
 if ($o.running -ne $test[1] -or $o.recent -ne $test[2] -or $o.firstReady -ne $test[3] -or
     $script:elapsed -ne 130){throw "G1 merged scheduler observations $($test[0])"}
}
foreach($t in @(@(4999,'early'),@(5000,'early'),@(5001,'middle'),@(54999,'middle'),@(55000,'near'),
                 @(55001,'near'),@(65999,'near'),@(66000,'late'),@(66001,'late'))){
 if ((Get-ReadyBucket $t[0]) -cne $t[1]){throw "G1 ready boundary $($t[0])"}
}
Assert-Stage unobserved task-exit 0x41306
if ($script:latest.observation.firstReady -ne 'none'){throw 'G1 unrelated run'}

foreach($case in 'other-session','old-process','wrong-path','lookup-denied','not-exited'){
 Assert-Stage $case task-exit 0x41306
 $expected=switch($case){'lookup-denied'{'unavailable'} 'not-exited'{'seen'} default{'unseen'}}
 if ($script:latest.observation.process -ne $expected -or $script:latest.observation.ContainsKey('processExit')){
  throw "G2 false process result $case"
 }
}
Assert-Stage same-name result
if($script:latest.observation.processExit -cne '00000000'){throw 'G2 image match'}
Assert-Stage late-process task-exit 0x41306
if($script:latest.observation.processExit -cne '00000000'){throw 'G2 late capture'}
Assert-Stage captured task-exit 0x41306
if($script:latest.observation.processExit -cne 'C0000135' -or $script:latest.exitCode -cne '00041306'){
 throw 'G3 process return lost'
}
Assert-Stage multiple task-conflict
if ($script:latest.observation.process -cne 'ambiguous' -or $script:latest.observation.ContainsKey('processExit')){
 throw 'G3 duplicate selection'
}
Assert-Stage conflict task-conflict
if ($script:latest.observation.processExit -cne 'C0000135'){throw 'G3 false success'}
Assert-Stage limit task-conflict
Assert-Stage termination task-conflict
Assert-Stage disabled result
Assert-Stage other-instance result

foreach($case in @{ok='same';'changed-session'='different';'other-user'='absent';'no-session'='absent';'shell-denied'='unknown'}.GetEnumerator()){
 Assert-Stage $case.Key result
 if ($script:latest.observation.session -cne $case.Value){throw "G4 session $($case.Key)"}
}
foreach($case in @{
 termination='terminated';requested='request';limit='limit';battery='battery';idle='idle'
 'action-failed'='action-failed';'start-failed'='start-failed';'other-action'='unmatched'
 'other-task'='unmatched';'other-instance'='unmatched';orphan='unmatched';contradiction='unmatched'
 'too-many'='unmatched';trigger='none';disabled='none';'event-denied'='unavailable'
}.GetEnumerator()){
 Assert-Stage $case.Key task-exit 0x41306
 if ($script:latest.observation.reason -cne $case.Value){throw "G5 wrong event $($case.Key) -> $($script:latest.observation.reason)"}
 if (($script:latest | ConvertTo-Json -Compress -Depth 4) -match 'private|unrelated|synthetic|aaaaaaaa|\.exe'){
  throw 'G5 raw data in diagnostic'
 }
}
Write-Output 'PASS BUG-50, G1-G5: scheduler, process identity, distinct results, session and event scope'

# Only fixed names from the deployed directory count. Refresh must observe later modules.
Assert-Stage short-app result
if ($script:latest.runtime.modules.wpf -ne 500 -or $script:latest.runtime.firstReadyMs -ne 2000){
 throw 'G3 missed WPF between scheduler polls'
}
foreach ($case in 'runtime','modules-partial','modules-denied','exit-during-read') {
 Assert-Stage $case result
 $rt=$script:latest.runtime
 if ($rt.durationMs -ne 77626 -or $rt.exitSeenMs -ne 78000 -or $rt.firstReadyMs -ne 78000){throw 'G3 process time'}
 if ($case -eq 'exit-during-read'){
  if ($rt.modules.Count -or $rt.moduleRead -ne 'none' -or $rt.maxPollGapMs -ne 78000){throw 'G3 exited process'}
 } elseif ($case -eq 'modules-denied'){
  if ($rt.modules.Count -or $rt.moduleRead -ne 'unavailable'){throw 'G3 inaccessible modules'}
 } else {
  $expected=if ($case -eq 'runtime'){'ok'}else{'partial'}
  if ($rt.moduleRead -ne $expected -or $rt.maxPollGapMs -ne 2000 -or $rt.lastAliveMs -ne 76000 -or
      $rt.modules.Count -ne 7 -or $rt.modules.clr -ne 0 -or $rt.modules.guest -ne 75000 -or $rt.modules.graphics -ne 75000){
   throw 'G3 stale or unrelated modules'
  }
 }
 if (($script:latest | ConvertTo-Json -Compress -Depth 5) -match 'private|synthetic|\.dll|\.exe'){throw 'G4 raw module data'}
}
foreach ($case in 'ok','disabled','enable-lost','history-denied','dispatch','observe','restore-failed','history-changed','rollback-failed','window-changed'){
 $expect=switch ($case){
  'rollback-failed'{'task-history-rollback'} 'window-changed'{'task-window'}
  'dispatch'{'task-start'} 'observe'{'task-observe'} 'restore-failed'{'task-history-restore'}
  'history-changed'{'task-conflict'} 'history-denied'{'task-history'} 'enable-lost'{'task-history'} default{'result'}
 }
 Assert-Stage $case $expect
 $changed=$case -notin 'ok','history-denied','history-changed'
 if ($script:logSaves -ne 2*[int]$changed -or $script:logSaves -ne $script:logDisposals){throw "G5 $case channel writes"}
 if ($script:enabled -ne (!$changed -or $case -in 'restore-failed','rollback-failed')){throw "G5 $case history not restored"}
 if ($script:launches -ne [int]($expect -notin 'task-history','task-window')){throw "G5 $case dispatch count"}
 $script:nowSeconds=0
 if ($script:latest) {
  $expected=if (!$changed){'kept'}elseif ($case -eq 'restore-failed'){'failed'}else{'restored'}
  if ($script:latest.runtime.history -cne $expected){throw "G5 $case history status"}
 }
}
foreach ($scenario in 'timeout','foreign','ok','readback-denied','still-registered') {
 $code=if ($scenario -eq 'timeout'){0x41301}else{0}
 $expect=switch($scenario){'timeout'{'task-timeout'}'foreign'{'task-check'}default{'result'}}
 Assert-Stage $scenario $expect
 $ownedTask=$true
 $act=$script:registeredAction
 $diagnostic=$script:latest
 $report=@{ok=$expect -eq 'result'}
 $stage=$expect
 . $cleanupBlock
 if ($scenario -eq 'foreign') {
  if (!$script:definition -or $script:stopCount -or $stage -ne 'cleanup'){throw 'G5 foreign task modified'}
 } elseif ($scenario -in 'readback-denied','still-registered'){
  if ($stage -ne 'cleanup' -or $report.ok){throw 'G5 unverified removal'}
 } elseif ($script:definition -or $stage -ne $expect -or $script:stopCount -ne [int]($scenario -eq 'timeout') -or
           $diagnostic.runtime.cleanupStop -ne ($scenario -eq 'timeout')){throw "G5 $scenario cleanup, stage $stage, stops $script:stopCount"}
}
Write-Output 'PASS G1-G5: history rollback, runtime, receipt timing and scoped cleanup'

# Exercise the real projection without touching the guest account, task, network or filesystem.
$end=$raw.IndexOf('$stage = ''done''')+'$stage = ''done'''.Length
$resultBody=$raw.Substring($j,$end-$j).Replace('Get-Item ','Get-SyntheticDirectory ').Replace('Read-Result ','Read-SyntheticResult ')
$start=$raw.IndexOf('if (!$report.ok)')
$end=$raw.IndexOf('$wc.Dispose()')
$finish=[scriptblock]::Create($raw.Substring($start,$end-$start))
$start=$raw.IndexOf('function Read-Checkpoint')
$end=$raw.IndexOf('try {'+[char]10+'    Check-Time')
$helper=[scriptblock]::Create($raw.Substring($start,$end-$start).Replace('Get-Item ','Get-SyntheticDirectory ').Replace('Test-Path ','Test-CheckpointPath ').Replace('Read-Result ','Read-SyntheticMarker '))
$start=$raw.IndexOf('if ($null -ne $diagnostic)')
$end=$raw.IndexOf('try { Clear-TrialLogin',$start)
$check=[scriptblock]::Create($raw.Substring($start,$end-$start))
$read=[scriptblock]::Create($resultBody)
foreach($part in @($read,$finish,$helper,$check)){
 foreach($cmd in $part.Ast.FindAll({param($n) $n -is [System.Management.Automation.Language.CommandAst]},$true)){
  if ($cmd.GetCommandName() -notin @('Get-SyntheticDirectory','Read-SyntheticResult','ConvertFrom-Json','ForEach-Object','Read-Checkpoint','Test-CheckpointPath','Read-SyntheticMarker')){throw 'unexpected result command'}
 }
}
. $helper
function Test-CheckpointPath ($LiteralPath) {return $null -ne $trace}
function Read-SyntheticMarker ($leaf, $max) {
 if ($leaf -cne 'progress.bin' -or $max -ne 37 -or $trace.Length -gt $max -or $scenario -eq 'unreadable'){throw 'private log'}
 return ,([Text.Encoding]::UTF8.GetBytes($trace))
}
function Get-SyntheticDirectory ($LiteralPath) {
 $attributes=if ($scenario -eq 'link'){[IO.FileAttributes]::ReparsePoint}else{[IO.FileAttributes]::Directory}
 return [pscustomobject]@{Attributes=$attributes}
}
function Read-SyntheticResult ($leaf,$max) {
 if ($leaf -eq 'capture.mp4.gz') {
  if ($scenario -eq 'missing-video' -or $max -ne 160000){throw 'missing video'}
  $movie=[byte[]]::new(18)
  if ($scenario -ne 'bad-video') {$movie[0]=31;$movie[1]=139;$movie[2]=8}
  return ,$movie
 }
 if ($leaf -eq 'steps.json') {
  $steps=@{covered=1;before=2;invoked=3;observed=4;end=60000;extra='private log'}
  if ($scenario -eq 'missing-step'){$steps.Remove('invoked')}
  if ($scenario -eq 'unordered'){$steps.invoked=1}
  if ($scenario -eq 'overrun'){$steps.end=60001}
  if ($scenario -eq 'negative'){$steps.covered=-1}
  if ($scenario -eq 'wrong-type'){$steps.end='5'}
  return ,([Text.Encoding]::UTF8.GetBytes(($steps | ConvertTo-Json -Compress)))
 }
 if ($scenario -eq 'bad-image' -and $leaf -eq '3.png'){throw 'private log'}
 if ($scenario -eq 'bad-header'){return ,([byte[]]::new(24))}
 return ,([byte[]](137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82,0,0,1,104,0,0,0,216))
}
function Assert-Report ($scenario,$expected,$trace=($attempt+'ERSVF'),$checkpoint='receipt') {
 $film=$scenario -ne 'legacy'
 $id=[pscustomobject]@{instanceId='synthetic'}
 $diagnostic=@{taskObserved=$true;checkpoint='unknown';exitCode='00000000'}
 $digest='fixture'
 $desk=@([pscustomobject]@{SessionId=1})
 $report=@{attempt=$attempt;instance=$id.instanceId;kit=$digest;ok=$false}
 $stage='sentinel'
 try { . $read } catch { $report.ok=$false }
 if ($scenario -eq 'failed') {$report.ok=$false;$stage='task-exit';$diagnostic.exitCode='C0000135'}
 . $check
 if ($scenario -eq 'cleanup' -and $report.ok) {$report.ok=$false;$stage='cleanup'}
 . $finish
 if ($report.phase -cne $expected -or $report.ok -ne ($expected -eq 'done')) {throw "$scenario expected $expected, got $stage"}
 if ($report.ok) {
  if ($report.ContainsKey('video') -ne $film -or $report.frames.Count -ne 4 -or $report.steps.Count -ne 5 -or $report.steps.end -ne 60000) {throw 'bad projection'}
 } elseif (($report.Keys | Sort-Object) -join ',' -cne 'attempt,diagnostic,instance,kit,ok,phase') {throw 'extra failure fields'}
 if ($report.diagnostic.checkpoint -cne $checkpoint) {throw "$scenario unexpected checkpoint"}
 if ($scenario -eq 'failed' -and $report.diagnostic.exitCode -cne 'C0000135') {throw 'lost exit result'}
 if (($report | ConvertTo-Json -Depth 5) -match 'private log|ERSVF'){throw 'log leaked'}
 Write-Output "$scenario -> $stage ($checkpoint)"
}
Assert-Report complete done
Assert-Report legacy done
Assert-Report link result ($attempt+'ERSVF') invalid
Assert-Report absent task-progress $null unknown
Assert-Report unreadable task-progress ($attempt+'ERSVF') invalid
Assert-Report another task-progress (('2'*32)+'ERSVF') invalid
foreach ($bad in @('','ES','ERF','ERSS','ersvf',('ERSVF'+[char]10),'private log')) {
 Assert-Report corrupt task-progress ($attempt+$bad) invalid
}
Assert-Report failed task-exit $null unknown
Assert-Report failed task-exit ($attempt+'R') invalid
foreach ($entry in @{E='entry';ER='rendered';ERS='save-requested';ERSV='exception';ERSVF='receipt'}.GetEnumerator()) {
 Assert-Report failed task-exit ($attempt+$entry.Key) $entry.Value
 if ($entry.Key -ne 'ERSVF') {Assert-Report partial task-progress ($attempt+$entry.Key) $entry.Value}
}
Assert-Report missing-step result-steps
Assert-Report wrong-type result-steps
Assert-Report negative result-steps
Assert-Report unordered result-steps
Assert-Report overrun result-steps
Assert-Report bad-header result-frames
Assert-Report bad-image result-frames
Assert-Report missing-video result-frames
Assert-Report bad-video result-frames
Assert-Report cleanup cleanup

# The guest may hang with its marker still open. No scheduler, desktop or network is needed here.
& {
 $start=$raw.IndexOf('function Read-Result')
 $end=$raw.IndexOf('try {'+[char]10+'    Check-Time')
 $reader=[scriptblock]::Create($raw.Substring($start,$end-$start))
 foreach($cmd in $reader.Ast.FindAll({param($n) $n -is [System.Management.Automation.Language.CommandAst]},$true)){
  if ($cmd.GetCommandName() -notin @('Get-Item','Join-Path','Test-Path','Read-Result')){throw 'unexpected file command'}
 }
 . $reader
 $out=Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetRandomFileName())
 New-Item -ItemType Directory -Path $out | Out-Null
 $file=Join-Path $out 'progress.bin'
 try {
  if ((Read-Checkpoint) -cne 'unknown'){throw 'absent marker'}
  $writer=[IO.File]::Open($file,'CreateNew','Write','Read')
  try {
   $bytes=[Text.Encoding]::ASCII.GetBytes($attempt+'ER')
   $writer.Write($bytes,0,$bytes.Length)
   $writer.Flush($true)
   if ((Read-Checkpoint) -cne 'rendered'){throw 'unreadable live marker'}
   $writer.WriteByte(83)
   $writer.Flush($true)
   if ((Read-Checkpoint) -cne 'save-requested'){throw 'stale marker'}
  } finally { $writer.Dispose() }
  [IO.File]::WriteAllBytes($file,[byte[]]::new(38))
  if ((Read-Checkpoint) -cne 'invalid'){throw 'oversized marker'}
  Write-Output 'local file -> flushed checkpoints survive a stalled writer'
 } finally {
  if (Test-Path -LiteralPath $file) {Remove-Item -LiteralPath $file}
  Remove-Item -LiteralPath $out
 }
}
