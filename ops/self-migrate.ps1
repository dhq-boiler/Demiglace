#requires -Version 7.5
param([switch]$Apply,[switch]$Verify)
. "$PSScriptRoot/self-api.ps1"
$mutex=[Threading.Mutex]::new($false,'Local\DemiglaceSelfMigration9319')
if (!$mutex.WaitOne(0)) {throw '移行中'}
try {
    $tasks = python -X utf8 "$PSScriptRoot/self-migrate.py" | ConvertFrom-Json -DateKind String
    if ($LASTEXITCODE -or $tasks.Count -ne 68 -or $Apply -and $Verify) {throw '移行計画を確認'}
    $all = @(Get-SelfIssues)
    $known = @{}
    $notes = @{}
    $rows = @()
    $writes = 0
    $closed = '旧計画 9319c4cfcc96 の完了記録を移行。移行時の状態遷移は新規の検証・承認ではない。'
    foreach ($t in $tasks) {
        $deps = @($t.deps | ForEach-Object {
            if (!$known.ContainsKey($_)) {throw "未解決 $_"}
            $known[$_].id
        } | Select-Object -Unique)
        if ($t.existing) {
            $item = @($all | Where-Object number -eq $t.existing)
            if ($item.Count -ne 1) {throw '既存課題が不明'}
            $item = $item[0]
            $notes[$item.id] += "【旧計画から移行】$($t.title)`n$($t.body)`n`n"
        } else {
            if ($t.body.Length -gt 8000 -or $t.title.Length -gt 160 -or $t.milestone.Length -gt 160) {throw $t.key}
            $fields = @{title=$t.title;milestone=$t.milestone;type='task';body=$t.body;dependencies=$deps}
            $matchesFound = @($all | Where-Object { $_.milestone -eq $t.milestone -or $_.title -eq $t.title })
            if ($matchesFound.Count -gt 1) {throw "重複 $($t.key)"}
            if (!$matchesFound.Count) {
                $writes++
                if ($Apply) {
                    $item=Invoke-SelfProject issues @{fields=$fields}
                } else {
                    $item=[pscustomobject]@{id=[guid]::NewGuid().ToString();number=0;state='open';revision=1}
                }
            } else {
                $item=(Invoke-SelfProject "issues/$($matchesFound[0].id)").item
                $f=$item.fields
                if ($f.title -cne $t.title -or $f.milestone -cne $t.milestone -or $f.body -cne $t.body -or
                    $f.type -ne 'task' -or ($f.dependencies -join ',') -ne ($deps -join ',')) {throw "差異 $($t.key)"}
            }
            if (!$t.left) {
                foreach ($step in @(@('open','start',1),@('working','review',2),@('review','complete',3))) {
                    if ($item.state -ne $step[0]) { continue }
                    if ($item.revision -ne $step[2]) {throw "競合 $($t.key)"}
                    $writes++
                    if (!$Apply -and !$Verify) {
                        $item.state=@{start='working';review='review';complete='done'}[$step[1]]
                        $item.revision++
                    }
                    if ($Apply) {
                        $item=Invoke-SelfProject "issues/$($item.id)/transition" @{revision=$item.revision;action=$step[1];reason=$closed}
                    }
                }
                if (($Apply -or $Verify) -and ($item.state -ne 'done' -or $item.reason -cne $closed)) {throw "完了確認 $($t.key)"}
            }
        }
        $known[$t.key]=$item
        $rows+=[pscustomobject]@{key=$t.key;number=$item.number;id=$item.id;state=$item.state;hours=$t.left;dependencies=($t.deps -join ',')}
        if ($Apply) {Write-Host "$($t.key) #$($item.number) $($item.state)"}
    }
    foreach ($id in $notes.Keys) {
        $text=$notes[$id].Trim()
        if ($text.Length -gt 4000) {throw 'コメント長超過'}
        $detail=Invoke-SelfProject "issues/$id"
        $present=@($detail.entries | Where-Object {$_.text -ceq $text})
        if ($present.Count -gt 1) {throw '重複コメント'}
        if (!$present.Count) {
            $writes++
            if ($Apply) {$null=Invoke-SelfProject "issues/$id/comments" @{text=$text}}
        }
    }
    if ($Verify -and $writes) {throw "未反映 $writes"}
    if ($Verify) {
        $rows | Sort-Object number | Export-Csv -LiteralPath "$PSScriptRoot/../artifacts/self-migration.csv"
    }
    "tasks=$($rows.Count) distinct=$(@($rows.id|Sort-Object -Unique).Count) remaining=$(@($rows|Where-Object hours -gt 0).Count) writes=$writes"
} finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
