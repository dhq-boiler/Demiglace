$ErrorActionPreference='Stop'
$fixture='3ad37c751937460b939fbad3d1453ee5'
$window=@{From='2026-12-27T18:57:00Z';Until='2026-12-27T18:57:25Z';Trial=$fixture}
$denied=$false
function Get-WinEvent($ListLog,$FilterHashtable,$ErrorAction,$MaxEvents) {
    if ($ListLog) { return @{IsEnabled=$false} }
    if ($denied) { throw 'private-error' }
    foreach ($name in "\Demiglace-Synthetic-$fixture","\Demiglace-Check-$fixture",'\private',"\Demiglace-Synthetic-$fixture-extra") {
        $row=[pscustomobject]@{Id=106;ProviderName='Microsoft-Windows-TaskScheduler';TaskName=$name}
        $row | Add-Member ScriptMethod ToXml {
            "<Event><EventData><Data Name='TaskName'>$($this.TaskName)</Data><Data Name='User'>private</Data><Data Name='ErrorCode'>0x80070005</Data><Data Name='Result'>private</Data></EventData></Event>"
        }
        $row
    }
}
foreach ($scope in $fixture,'comparison',('f'*32)) {
    $window.Trial=$scope
    $out=& "$PSScriptRoot/session_registration_events.ps1" @window
    if ($out.Channel -ne 'disabled' -or ($out | ConvertTo-Json -Depth 6) -match 'private|Demiglace') { throw 'Disclosure or wrong channel' }
    if ($scope -eq ('f'*32)) {
        if ($out.Status -ne 'no-match' -or $out.Events.Count) { throw 'Wrong trial matched' }
    } elseif ($out.Events.Count -ne 1 -or $out.Status -ne 'matched' -or $out.Events[0].Codes[0] -ne '0x80070005') { throw 'Missing match' }
}
$denied=$true
$out=& "$PSScriptRoot/session_registration_events.ps1" @window
if ($out.Status -ne 'unavailable' -or ($out | ConvertTo-Json) -match 'private') { throw 'Read failure incorrectly reported' }
$window.Until='2026-12-27T19:57:25Z'
try { & "$PSScriptRoot/session_registration_events.ps1" @window; throw 'Limit missing' }
catch { if ($_.Exception.Message -ne 'Invalid observation window') { throw } }
'PASS registration event scope, redaction, failure and time limit'

