#Requires -Version 7.0
param([Parameter(Mandatory)][string]$RunDirectory)
$ErrorActionPreference = 'Stop'
function Measure-Reproduction([string[]]$Verdicts) {
    $hits = @($Verdicts | Where-Object { $_ -eq 'reproduced' }).Count
    $valid = $hits + @($Verdicts | Where-Object { $_ -eq 'normal' }).Count
    [pscustomobject]@{
        Hits = $hits
        Valid = $valid
        Excluded = $Verdicts.Count - $valid
        Percent = if ($valid) { [math]::Round(100.0 * $hits / $valid, 1) } else { $null }
    }
}
function Get-Median([double[]]$Values) {
    if (!$Values.Count) { return $null }
    $sorted = @($Values | Sort-Object)
    $mid = [int][math]::Floor($sorted.Count / 2)
    if ($sorted.Count % 2) { return $sorted[$mid] }
    return ($sorted[$mid - 1] + $sorted[$mid]) / 2
}
$sample = Measure-Reproduction (@('normal') * 6 + @('reproduced') * 2 + @('unknown','cancelled'))
if ($sample.Valid -ne 8 -or $sample.Percent -ne 25 -or $sample.Excluded -ne 2) { throw 'Invalid denominator' }
if ($null -ne (Measure-Reproduction @('unknown','cancelled')).Percent) { throw 'Invalid empty sample' }

$rows = Get-Content -LiteralPath (Join-Path $RunDirectory 'results.json') -Raw | ConvertFrom-Json
if ($rows.Count -ne 19 -or @($rows.Id | Sort-Object -Unique).Count -ne 19) { throw 'Incomplete or duplicated trials' }
foreach ($row in $rows) {
    $path = Join-Path $RunDirectory $row.Folder 'capture.mp4'
    if ((Test-Path -LiteralPath $path) -ne $row.Record) { throw "Recording mismatch: $path" }
    if (!$row.Record) { continue }
    $probe = ffprobe -v error -count_frames -show_entries stream=codec_name,nb_read_frames,duration -of json $path | ConvertFrom-Json
    if ($LASTEXITCODE -or $probe.streams.Count -ne 1 -or $probe.streams[0].codec_name -ne 'h264' -or
        [int]$probe.streams[0].nb_read_frames -lt 3 -or [double]$probe.streams[0].duration -lt 0.4) {
        throw "Unreadable recording: $path"
    }
}
$summary = foreach ($group in ($rows | Group-Object Version,Record)) {
    $set = $group.Group
    $rate = Measure-Reproduction $set.Verdict
    $valid = @($set | Where-Object { $null -ne $_.AppMs })
    [pscustomobject]@{
        Version = $set[0].Version
        Recorded = $set[0].Record
        Hits = $rate.Hits
        Valid = $rate.Valid
        Excluded = $rate.Excluded
        Percent = $rate.Percent
        AppMedianMs = Get-Median @($valid | ForEach-Object { $_.AppMs })
        ObservationMedianMs = Get-Median @($valid | ForEach-Object { $_.ObservedMs - $_.ClickMs })
        EncodingMedianMs = Get-Median $set.EncodingMs
    }
}
$summary | Export-Csv -LiteralPath (Join-Path $RunDirectory 'summary.csv')
$summary | Format-Table -AutoSize
