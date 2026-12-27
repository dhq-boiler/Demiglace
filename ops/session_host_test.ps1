$ErrorActionPreference='Stop'
. "$PSScriptRoot/session-kit/host-check.ps1"

function Assert-HostResult($expected,$standard,$folder,$allow,$deny) {
    $actual=Get-DemiglaceHostCheck $standard $folder $allow $deny
    if ($actual -cne $expected) { throw "Expected $expected, received $actual" }
}
Assert-HostResult 'standard-user-required' $false 'allowed' 'matched' 'none'
Assert-HostResult 'task-folder-denied' $true 'denied' 'matched' 'none'
Assert-HostResult 'batch-denied' $true 'allowed' 'matched' 'matched'
Assert-HostResult 'batch-denied' $true 'unknown' 'none' 'matched'
Assert-HostResult 'batch-not-assigned' $true 'allowed' 'none' 'none'
Assert-HostResult 'rights-unknown' $true 'allowed' 'unknown-C0000022' 'unknown-C0000022'
Assert-HostResult 'rights-unknown' $true 'allowed' 'matched' 'unknown'
Assert-HostResult 'rights-unknown' $true 'unknown-80070005' 'matched' 'none'
Assert-HostResult 'rights-unknown' $true 'allowed' '' 'none'
Assert-HostResult 'prerequisites-observed' $true 'allowed' 'matched' 'none'
Write-Output 'PASS ten host decisions including unavailable policy, missing grant and explicit denial'

function Assert-KitSpace($expected,$dest,$temp,$shared,$before) {
    $actual=Get-DemiglaceKitSpace 200 500 $dest $temp $shared $before
    if ($actual -cne $expected) { throw "Expected $expected, received $actual" }
}
Assert-KitSpace 'sufficient' 700 700 $true $true
Assert-KitSpace 'temp-short' 700 699 $true $true
Assert-KitSpace 'temp-short' 699 700 $true $true
Assert-KitSpace 'archive-short' 199 500 $false $true
Assert-KitSpace 'temp-short' 200 499 $false $true
Assert-KitSpace 'sufficient' 200 500 $false $true
Assert-KitSpace 'sufficient' 500 500 $true $false
Assert-KitSpace 'temp-short' 499 499 $true $false
Assert-KitSpace 'unknown' 700 -1 $true $false
Write-Output 'PASS nine kit space decisions before transfer and before extraction'

function Assert-ReplaySpace($expected,$drives,$free,$before=$true) {
    $actual=Get-DemiglaceReplaySpace 200 500 $drives $free $before
    if ($actual -cne $expected) { throw "Expected $expected, received $actual" }
}
$peak=5554831360L
$same=@('C:\','c:\','C:\','C:\')
$split=@('D:\','T:\','C:\','E:\')
Assert-ReplaySpace 'sufficient' $same (@(($peak+700))*4)
Assert-ReplaySpace 'capture-short' $same (@(($peak+699))*4)
Assert-ReplaySpace 'sufficient' $same (@(($peak+500))*4) $false
Assert-ReplaySpace 'capture-short' $same (($peak+499),9GB,9GB,9GB) $false
Assert-ReplaySpace 'install-short' $split (200,$peak,499,130MB)
Assert-ReplaySpace 'capture-short' $split (200,($peak-1),500,130MB)
Assert-ReplaySpace 'evidence-short' $split (200,$peak,500,(130MB-1))
Assert-ReplaySpace 'sufficient' $split (200,$peak,500,130MB)
Assert-ReplaySpace 'unknown' $split (200,$peak,500,-1)
Assert-ReplaySpace 'unknown' ('D:\','T:\','C:\','') (200,$peak,500,130MB)
Assert-ReplaySpace 'evidence-short' ('D:\','T:\','C:\','D:\') (130MB,$peak,500,130MB)
Write-Output 'PASS eleven replay capacity decisions across shared and separate drives'
