function Get-DemiglaceHostCheck([bool]$Standard,[string]$FolderAccess,[string]$BatchAllow,[string]$BatchDeny) {
    # An interactive token cannot prove that Task Scheduler will accept an S4U logon.
    if (!$Standard) { return 'standard-user-required' }
    if ($FolderAccess -eq 'denied') { return 'task-folder-denied' }
    if ($BatchDeny -eq 'matched') { return 'batch-denied' }
    if ($BatchAllow -eq 'none') { return 'batch-not-assigned' }
    if ($FolderAccess -ne 'allowed' -or $BatchAllow -ne 'matched' -or $BatchDeny -ne 'none') {
        return 'rights-unknown'
    }
    return 'prerequisites-observed'
}

function Get-DemiglaceKitSpace([long]$ArchiveBytes,[long]$ExpandedBytes,[long]$DestinationFree,
                                [long]$TempFree,[bool]$Shared,[bool]$BeforeTransfer) {
    if ($ArchiveBytes -le 0 -or $ExpandedBytes -le 0 -or $TempFree -lt 0 -or
        ($BeforeTransfer -and $DestinationFree -lt 0)) { return 'unknown' }
    if ($BeforeTransfer -and $DestinationFree -lt $ArchiveBytes) { return 'archive-short' }
    # The archive already occupies space at the second check.
    if ($BeforeTransfer -and $Shared) {
        $TempFree=[Math]::Min($TempFree,$DestinationFree)-$ArchiveBytes
    }
    if ($TempFree -lt $ExpandedBytes) { return 'temp-short' }
    return 'sufficient'
}

function Get-DemiglaceReplaySpace([long]$ArchiveBytes,[long]$ExpandedBytes,[string[]]$Drives,
                                    [long[]]$Free,[bool]$BeforeTransfer) {
    # Roles in order: staging, scratch, protected installation, retained evidence.
    if ($Drives.Count -ne 4 -or $Free.Count -ne 4 -or $ArchiveBytes -le 0 -or $ExpandedBytes -le 0) {
        return 'unknown'
    }
    $available=@{}
    for ($i=0;$i -lt 4;$i++) {
        $drive=$Drives[$i]
        if ($drive -notmatch '^[A-Za-z]:\\$' -or $Free[$i] -lt 0) { return 'unknown' }
        if (!$available.ContainsKey($drive) -or $available[$drive] -gt $Free[$i]) {
            $available[$drive]=$Free[$i]
        }
    }
    if ($BeforeTransfer) { $available[$Drives[0]]-=$ArchiveBytes }
    $available[$Drives[2]]-=$ExpandedBytes
    if ($available[$Drives[2]] -lt 0) { return 'install-short' }
    # Capture.cs polls at 32 ms for 8 s. Budget 256 raw frames and both PNG sets.
    $capture=256L*(1600*1000*4 + 7MB) + 257L*7MB + 128MB + 16MB
    $scratch=$Drives[1]
    $evidence=$Drives[3]
    # Frame files are gone when retain() verifies the stored ZIP against another MP4.
    $verify=128MB + 1MB + 64KB + 128MB
    if ($scratch -eq $evidence) { $verify+=130MB }
    if ($available[$scratch] -lt [Math]::Max([long]$capture,[long]$verify)) { return 'capture-short' }
    if ($available[$evidence] -lt 130MB) { return 'evidence-short' }
    return 'sufficient'
}
