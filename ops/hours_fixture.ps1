param([switch]$ExerciseFixture)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
function Get-SelfIssues { return @() }
function Invoke-SelfProject($route,$data=$null,$method='Get') {
    if (!$records.ContainsKey($route)) { throw 'Unknown synthetic issue' }
    $detail=$records[$route]
    if ($method -eq 'Put') {
        if ($data.revision -ne $detail.item.revision) { throw 'Stale revision' }
        $detail.item.fields=$data.fields
        $detail.item.revision++
    }
    $detail | ConvertTo-Json -Depth 8 | ConvertFrom-Json
}
if (!$ExerciseFixture) { return }
if ($MyInvocation.MyCommand.Name -ne 'self-api.ps1' -or
    (Test-Path "$PSScriptRoot/../artifacts/self-migration.csv")) { throw 'Requires a fresh fixture' }
$records=@{}
$rows=foreach ($n in 1..65) {
    $id=[guid]::NewGuid().ToString()
    $entries=@()
    $body="合成本文"
    $count=if ($n -eq 1) {3} elseif ($n -eq 6) {2} else {1}
    foreach ($k in 1..$count) {
        $key="example-$n-$k"
        [pscustomobject]@{number=$n;id=$id;key=$key;hours=2}
        $line="見積 5h ／ 残り 2h`n旧ID $key ／ 合成`n移行元　Kudaki 9319c4cfcc96"
        if ($n -le 11) {
            $entries+=@([pscustomobject]@{kind=$null;name='fixture';text="【旧計画から移行】`n$line"})
        } else { $body=$line }
    }
    $entries+=@([pscustomobject]@{kind=$null;name='demiglace-owner';text="【進捗】残り 0h 確認"} )
    $fields=[pscustomobject]@{body=$body;estimateHours=$null;remainingHours=$null}
    $records["issues/$id"]=[pscustomobject]@{
        item=[pscustomobject]@{id=$id;number=$n;revision=1;state='working';fields=$fields}
        entries=$entries
    }
}
$rows | Export-Csv "$PSScriptRoot/../artifacts/self-migration.csv"
$plan=@(& "$PSScriptRoot/self-hours.ps1" -Apply)
if ($plan.Count -ne 65) { throw 'Missing updates' }
foreach ($record in $records.Values) {
    $item=$record.item
    $expected=if ($item.number -eq 1) {15} elseif ($item.number -eq 6) {10} else {5}
    if ($item.fields.estimateHours -ne $expected -or $item.fields.remainingHours -ne 0 -or
        $item.revision -ne 2 -or $item.fields.body.StartsWith('見積 ')) { throw 'Migration mismatch' }
}
if (@(& "$PSScriptRoot/self-hours.ps1" -Apply).Count) {throw 'Unexpected repeated migration'}
Write-Output 'PASS hours migration, 68 synthetic records to 65 issues, zero and repeat'
