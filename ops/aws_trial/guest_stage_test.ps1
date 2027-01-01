$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$raw=Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'guest.ps1') -Encoding Ascii
$line='    $act = New-ScheduledTaskAction'
if (!$raw.Contains($line)){ throw 'missing setup' }
$raw=$raw.Replace($line,'    if ($scenario -eq ''setup'') {throw ''fixture''}'+[Environment]::NewLine+$line)
$i=$raw.IndexOf('$stage = ''task-setup''')
$j=$raw.IndexOf('$stage = ''result''')
$body=$raw.Substring($i,$j-$i)
# Bind outside operations to fakes so no task is registered and no process is created.
$names=[ordered]@{'Register-ScheduledTask'='Save-SyntheticTask';'Start-ScheduledTask'='Start-SyntheticTask';'Get-ScheduledTaskInfo'='Get-SyntheticInfo';'Get-ScheduledTask'='Get-SyntheticTask';'Test-Path'='Test-SyntheticPath';'Start-Sleep'='Wait-SyntheticStep';'Get-Date'='Get-SyntheticTime'}
foreach($op in $names.Keys){if (!$body.Contains($op)){throw 'missing fake'};$body=$body.Replace($op,$names[$op])}
$block=[scriptblock]::Create($body)
foreach($cmd in $block.Ast.FindAll({param($n) $n -is [System.Management.Automation.Language.CommandAst]},$true)){
 if (($names.Values -notcontains $cmd.GetCommandName()) -and $cmd.GetCommandName() -notin @('New-ScheduledTaskAction','New-ScheduledTaskPrincipal','New-ScheduledTaskSettingsSet','Join-Path','New-TimeSpan','Out-Null')){throw ('unmocked command '+$cmd.GetCommandName())}
}
function Save-SyntheticTask ($TaskName,$Action,$Principal,$Settings) {
 $script:definition=New-ScheduledTask -Action $Action -Principal $Principal -Settings $Settings
 if($scenario -eq 'registration'){throw 'fixture registration'}
}
function Get-SyntheticTask ($TaskName) {
 if ($scenario -eq 'principal'){return [pscustomobject]@{Principal=[pscustomobject]@{LogonType='S4U';RunLevel='Limited'}}}
 return [pscustomobject]@{Principal=$script:definition.Principal;State=$(if($scenario -eq 'timeout'){'Running'}else{'Ready'})}
}
function Start-SyntheticTask ($TaskName) {if ($scenario -eq 'dispatch'){throw 'fixture dispatch'}}
function Get-SyntheticInfo ($TaskName) {
 if ($scenario -eq 'observe'){throw 'fixture'}
 if ($scenario -eq 'delayed' -and $script:elapsed -lt 6) {return [pscustomobject]@{LastTaskResult=0x41303}}
 return [pscustomobject]@{LastTaskResult=$code}
}
function Test-SyntheticPath ($LiteralPath, $PathType) { return $scenario -ne 'no-receipt' }
function Wait-SyntheticStep ($Seconds) {$script:elapsed+=$Seconds}
function Get-SyntheticTime { return [datetime]::new(2027,1,1).AddSeconds($script:elapsed) }
$local=[pscustomobject]@{SID=[pscustomobject]@{Value='S-1-5-21-80000000-80000000-80000000-1100'}}
$root='C:\Program Files\synthetic'
$out=Join-Path $root 'result'
$task='Unregistered'
function Assert-Stage ($scenario, $expected, $code=0) {
 $script:elapsed=0
 $script:definition=$null
 $stage='sentinel'
 try {. $block; $stage='result'}catch{
  if ($_.Exception.Message -notin @('fixture registration','principal','fixture dispatch','fixture')){throw}
 }
 if ($stage -cne $expected){throw "$scenario expected $expected, got $stage"}
 Write-Output "$scenario -> $stage"
}
Assert-Stage ok result
Assert-Stage delayed result
Assert-Stage observe task-observe
Assert-Stage setup task-setup
Assert-Stage registration task-register
Assert-Stage principal task-check
Assert-Stage dispatch task-start
Assert-Stage timeout task-timeout 0x445001
Assert-Stage no-receipt task-receipt
Assert-Stage never-ran task-not-run 0x41303
Assert-Stage running task-timeout 0x41301
Assert-Stage missing-file task-path 0x80070002
Assert-Stage missing-directory task-path ([uint32]2147942403)
Assert-Stage access task-access ([uint32]2147942405)
Assert-Stage unknown task-exit 1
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
Assert-Stage reserved task-exit 0x44500E

# Exercise the real projection without touching the guest account, task, network or filesystem.
$end=$raw.IndexOf('$stage = ''done''')+'$stage = ''done'''.Length
$resultBody=$raw.Substring($j,$end-$j).Replace('Get-Item ','Get-SyntheticDirectory ').Replace('Read-Result ','Read-SyntheticResult ')
$start=$raw.IndexOf('if (!$report.ok)')
$end=$raw.IndexOf('$wc.Dispose()')
$finish=[scriptblock]::Create($raw.Substring($start,$end-$start))
$read=[scriptblock]::Create($resultBody)
foreach($part in @($read,$finish)){
 foreach($cmd in $part.Ast.FindAll({param($n) $n -is [System.Management.Automation.Language.CommandAst]},$true)){
  if ($cmd.GetCommandName() -notin @('Get-SyntheticDirectory','Read-SyntheticResult','ConvertFrom-Json','ForEach-Object')){throw 'unexpected result command'}
 }
}
function Get-SyntheticDirectory ($LiteralPath) {
 $attributes=if ($scenario -eq 'link'){[IO.FileAttributes]::ReparsePoint}else{[IO.FileAttributes]::Directory}
 return [pscustomobject]@{Attributes=$attributes}
}
function Read-SyntheticResult ($leaf,$max) {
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
function Assert-Report ($scenario,$expected) {
 $id=[pscustomobject]@{instanceId='synthetic'}
 $attempt='trial'
 $digest='fixture'
 $desk=@([pscustomobject]@{SessionId=1})
 $report=@{attempt=$attempt;instance=$id.instanceId;kit=$digest;ok=$false}
 $stage='sentinel'
 try { . $read } catch { $report.ok=$false }
 if ($scenario -eq 'cleanup' -and $report.ok) {$report.ok=$false;$stage='cleanup'}
 . $finish
 if ($report.phase -cne $expected -or $report.ok -ne ($expected -eq 'done')) {throw "$scenario expected $expected, got $stage"}
 if ($report.ok) {
  if ($report.frames.Count -ne 4 -or $report.steps.Count -ne 5 -or $report.steps.end -ne 60000) {throw 'bad projection'}
 } elseif (($report.Keys | Sort-Object) -join ',' -cne 'attempt,instance,kit,ok,phase') {throw 'extra failure fields'}
 if (($report | ConvertTo-Json -Depth 5) -match 'private log'){throw 'log leaked'}
 Write-Output "$scenario -> $stage"
}
Assert-Report complete done
Assert-Report link result
Assert-Report missing-step result-steps
Assert-Report wrong-type result-steps
Assert-Report negative result-steps
Assert-Report unordered result-steps
Assert-Report overrun result-steps
Assert-Report bad-header result-frames
Assert-Report bad-image result-frames
Assert-Report cleanup cleanup
