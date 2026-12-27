param([Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{32}$')][string]$Trial,
      [Parameter(Mandatory)][Security.Principal.SecurityIdentifier]$DesktopSid)
$ErrorActionPreference='Stop'
$stage=1
trap {
    # Report only the stage and HRESULT to the unprivileged caller.
    exit (0x51000000 -bor ($stage -shl 16) -bor ($_.Exception.HResult -band 0xffff))
}
$svc=New-Object -ComObject Schedule.Service
$svc.Connect()
$root=$svc.GetFolder('\')
$name='Demiglace-Synthetic-'+$Trial
. "$PSScriptRoot\aws_session_identity.ps1"
$stage=2
$owner=Get-DemiglaceDesktopSid
if (!$owner.Equals($DesktopSid) -or !$owner.Equals([Security.Principal.WindowsIdentity]::GetCurrent().User) -or !(Test-DemiglaceStandardUser)) {
    throw 'Only the standard desktop owner can register their own task'
}
$stage=3
$account=$owner.Translate([Security.Principal.NTAccount]).Value
$def=$svc.NewTask(0)
$def.Principal.UserId=$account
$def.Principal.LogonType=2
$def.Principal.RunLevel=0
$def.Settings.ExecutionTimeLimit='PT1M'
$def.Settings.DisallowStartIfOnBatteries=$false
$def.Settings.StopIfGoingOnBatteries=$false
$act=$def.Actions.Create(0)
$stage=4
$controller=Get-DemiglaceControllerAction $Trial
$act.Path=$controller.Path
$act.WorkingDirectory=$controller.WorkingDirectory
$act.Arguments=$controller.Arguments
# Another account registering S4U would require the desktop user's password.
$stage=5
$task=$root.RegisterTaskDefinition($name,$def,2,$account,$null,2)
try {
    $stage=6
    $result=267011
    $until=[DateTime]::UtcNow.AddSeconds(90)
    while ([DateTime]::UtcNow -lt $until) {
        Start-Sleep -Milliseconds 400
        if ($task.State -eq 3 -and $task.LastTaskResult -ne 267011) { $result=$task.LastTaskResult; break }
    }
} finally {
    $previousStage=$stage
    $stage=7
    $root.DeleteTask($name,0)
    $stage=$previousStage
}
exit $result
