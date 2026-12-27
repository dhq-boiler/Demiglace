#requires -Version 7.5
param([switch]$Apply)
. "$PSScriptRoot/self-api.ps1"
$mapping=Import-Csv "$PSScriptRoot/../artifacts/self-migration.csv"
$groups=@($mapping | Group-Object id)
if ($groups.Count -ne 65 -or $mapping.Count -ne 68) {throw '旧作業の対応を確認'}
$null=Get-SelfIssues
$plan=foreach ($group in $groups) {
    $route="issues/$($group.Name)"
    $detail=Invoke-SelfProject $route
    $item=$detail.item
    $n=$item.number
    if ($item.id -ne $group.Name -or $group.Group.Where({[int]$_.number -ne $n}).Count) {throw "対応不一致 #$n"}
    $f=$item.fields
    if ($f.PSObject.Properties['estimateHours'] -and ($null -ne $f.estimateHours -or $null -ne $f.remainingHours)) {continue}
    if ($Apply -and !$f.PSObject.Properties['estimateHours']) {throw 'Web の更新が必要'}
    $source=if ($n -le 11) {
        ($detail.entries | Where-Object {!$_.kind -and $_.text.StartsWith('【旧計画から移行】')}).text -join "`n"
    } else {$f.body}
    $pattern='(?m)^見積 (\d+)h ／ 残り (\d+)h\r?\n旧ID (\S+) ／ '
    $lines=[regex]::Matches($source,$pattern)
    if ($lines.Count -ne $group.Count) {throw "移行行の件数が不一致 #$n"}
    $estimate=0
    $remaining=0
    foreach ($row in $group.Group) {
        $match=@($lines | Where-Object {$_.Groups[3].Value -ceq $row.key})
        if ($match.Count -ne 1 -or [int]$match[0].Groups[2].Value -ne [int]$row.hours) {throw "旧ID不一致 #$n"}
        $estimate+=[int]$match[0].Groups[1].Value
        $remaining+=[int]$match[0].Groups[2].Value
    }
    foreach ($entry in $detail.entries) {
        if (!$entry.kind -and $entry.name -ceq 'demiglace-owner' -and $entry.text -match '^【進捗】残り (\d+)h\s') {
            $remaining=[int]$Matches[1]
        }
    }
    if ($n -gt 11) {
        if ($lines[0].Index -ne 0 -or !$source.Contains('移行元　Kudaki 9319c4cfcc96')) {throw "出典不一致 #$n"}
        $f.body=$source.Substring($source.IndexOf("`n")+1)
    }
    $f | Add-Member -Force NoteProperty estimateHours $estimate
    $f | Add-Member -Force NoteProperty remainingHours $remaining
    [pscustomobject]@{number=$n;route=$route;revision=$item.revision;fields=$f;state=$item.state;entries=$detail.entries.Count}
}
foreach ($step in $plan) {
    $n=$step.number
    if ($Apply) {
        $current=Invoke-SelfProject $step.route
        if ($current.item.revision -ne $step.revision -or $current.entries.Count -ne $step.entries) {throw "競合 #$n"}
        $null=Invoke-SelfProject $step.route @{revision=$step.revision;fields=$step.fields} Put
        $read=Invoke-SelfProject $step.route
        if ($read.item.revision -ne $step.revision+1 -or $read.item.state -ne $step.state -or
            $read.entries.Count -ne $step.entries) {throw "更新不一致 #$n"}
        foreach ($field in $step.fields.PSObject.Properties.Name) {
            if (($step.fields.$field | ConvertTo-Json -Compress) -cne ($read.item.fields.$field | ConvertTo-Json -Compress)) {
                throw "項目不一致 #$n $field"
            }
        }
    }
    [pscustomobject]@{number=$n;estimate=$step.fields.estimateHours;remaining=$step.fields.remainingHours;applied=$Apply.IsPresent}
}
