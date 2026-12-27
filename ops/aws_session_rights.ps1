param([switch]$CheckBatchWithUac)
. "$PSScriptRoot/session-kit/read-rights.ps1"
if ($CheckBatchWithUac -and ($allow -like 'unknown*' -or $deny -like 'unknown*')) {
    if (!$standard -or ($sids | Where-Object {$_ -cnotmatch '\AS-1-[0-9]+(-[0-9]+)+\z'})) {throw 'Unexpected identity'}
    # Keep the interactive subject fixed across over-the-shoulder elevation.
    $code=@'
$ErrorActionPreference='Stop'
if ((Get-ExecutionPolicy -Scope MachinePolicy) -ne 'Undefined' -or (Get-ExecutionPolicy -Scope UserPolicy) -ne 'Undefined') {exit 1}
Add-Type -TypeDefinition @"
__SOURCE__
"@
$sids='__SIDS__'.Split(',')
function Get-Flag([bool]$deny) {
    switch ([DgTaskRead]::Match($deny,$sids)) {
        'matched' { return 1 }
        'none' { return 2 }
        default { return 3 }
    }
}
exit (200 + 10*(Get-Flag $false) + (Get-Flag $true))
'@
    $code=$code.Replace('__SIDS__',($sids -join ',')).Replace('__SOURCE__',$source)
    $encoded=[Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($code))
    $child=Start-Process -FilePath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -ArgumentList "-NoProfile -NonInteractive -EncodedCommand $encoded" -WorkingDirectory "$env:SystemRoot\System32" -Verb RunAs -PassThru -WindowStyle Hidden -Wait
    if ([string]$child.ExitCode -notmatch '^2[123][123]$') {throw 'No batch policy result'}
    $labels=@('unknown','matched','none','unknown')
    $allow=$labels[[Math]::Floor(($child.ExitCode-200)/10)]
    $deny=$labels[$child.ExitCode%10]
}
[pscustomobject]@{Session=$session;DesktopOwner=$true;StandardUser=$standard
    RootAddFile=$folder;BatchAllow=$allow;BatchDeny=$deny;RegistrationAttempted=$false}
