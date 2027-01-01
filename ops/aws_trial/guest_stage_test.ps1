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
function Get-SyntheticInfo ($TaskName) {if ($scenario -eq 'observe'){throw 'fixture'};return [pscustomobject]@{LastTaskResult=$(if($scenario -eq 'exit'){1}else{0})}}
function Test-SyntheticPath ($LiteralPath, $PathType) { return $scenario -ne 'no-receipt' }
function Wait-SyntheticStep ($Seconds) {$script:elapsed+=$Seconds}
function Get-SyntheticTime { return [datetime]::new(2027,1,1).AddSeconds($script:elapsed) }
$local=[pscustomobject]@{SID=[pscustomobject]@{Value='S-1-5-21-80000000-80000000-80000000-1100'}}
$root='C:\Program Files\synthetic'
$out=Join-Path $root 'result'
$task='Unregistered'
$expected=@{ok='result';setup='task-setup';registration='task-register';principal='task-check';dispatch='task-start';observe='task-observe';timeout='task-timeout';exit='task-exit';'no-receipt'='task-receipt'}
foreach($scenario in 'ok','observe','setup','registration','principal','dispatch','timeout','exit','no-receipt'){
 $script:elapsed=0
 $script:definition=$null
 $stage='sentinel'
 try {. $block; $stage='result'}catch{
  if ($_.Exception.Message -notin @('fixture registration','principal','fixture dispatch','fixture')){throw}
 }
 if ($stage -cne $expected[$scenario]){throw 'unexpected classification'}
 Write-Output "$scenario -> $stage"
}
