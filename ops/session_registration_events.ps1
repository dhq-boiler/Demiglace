param(
    [Parameter(Mandatory)][DateTimeOffset]$From,
    [Parameter(Mandatory)][DateTimeOffset]$Until,
    [Parameter(Mandatory)][ValidatePattern('^(comparison|[a-f0-9]{32})$')][string]$Trial
)
$ErrorActionPreference='Stop'
if ($Until -le $From -or ($Until-$From).TotalSeconds -gt 180) { throw 'Invalid observation window' }
$channel='Microsoft-Windows-TaskScheduler/Operational'
$pattern=if ($Trial -eq 'comparison') { '^\\?Demiglace-Check-[0-9a-f]{32}$' } else { '^\\?Demiglace-Synthetic-'+[regex]::Escape($Trial)+'$' }
$result=[ordered]@{Channel='unknown';Status='unavailable';Events=@()}
try {
    $log=Get-WinEvent -ListLog $channel -ErrorAction Stop
    $result.Channel=if ($log.IsEnabled) { 'enabled' } else { 'disabled' }
    # A disabled channel can retain older entries.
    $filter=@{LogName=$channel;StartTime=$From.UtcDateTime;EndTime=$Until.UtcDateTime}
    $rows=@(Get-WinEvent -FilterHashtable $filter -ErrorAction Stop -MaxEvents 1001)
    $result.Status=if ($rows.Count -gt 1000) { 'truncated' } else { 'no-match' }
    foreach ($row in $rows) {
        if ($row.ProviderName -ne 'Microsoft-Windows-TaskScheduler') { continue }
        $xml=[xml]$row.ToXml()
        $data=@($xml.Event.EventData.Data)
        $names=@($data | Where-Object { $_.Name -eq 'TaskName' })
        if ($names.Count -ne 1 -or $names[0].InnerText -notmatch $pattern) { continue }
        $codes=@(foreach ($field in $data) {
            if ($field.Name -notin 'ErrorCode','ResultCode','ErrorValue','Result') { continue }
            $value=$field.InnerText
            if ($value -match '^(0x[0-9a-f]{1,8}|-?[0-9]{1,10})$') { $value }
        })
        $result.Events+=@([pscustomobject]@{Id=[int]$row.Id;Codes=$codes})
    }
    if ($result.Events.Count -and $result.Status -ne 'truncated') { $result.Status='matched' }
} catch {
    if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound,*') { $result.Status='no-match' }
    else {
        $result.Status='unavailable'
        $result.Events=@()
        $result['Failure']='0x{0:X8}' -f $_.Exception.GetBaseException().HResult
    }
}
[pscustomobject]$result
