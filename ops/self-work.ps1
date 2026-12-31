#requires -Version 7.5
param(
    [ValidateSet('List','Show','Start','Note','Progress','Review','New','Preview','Triage','Tag')]
    [string]$Action='List',
    [int]$Number,
    [string]$Text,
    [string]$Title,
    [string]$Milestone,
    [int[]]$DependsOn=@(),
    [ValidateRange(0,100000)][Nullable[decimal]]$RemainingHours,
    [ValidateRange(0,100000)][Nullable[decimal]]$EstimateHours,
    [string[]]$Tags=@(),
    [ValidateNotNullOrWhiteSpace()][ValidateLength(1,500)][string]$VulnerabilityReason
)
if ($Action -ne 'New' -and $PSBoundParameters.ContainsKey('VulnerabilityReason')) {
    throw '公開制限の理由は脆弱性修正の起票時にだけ指定してください。'
}
. "$PSScriptRoot/self-api.ps1"
$all = @(Get-SelfIssues)
if ($Action -eq 'Triage') {
    $restricted = (Invoke-SelfProject 'tags').PSObject.Properties['canTriage']
    $all | Where-Object {
        if ($_.PSObject.Properties['tags'] -and $_.tags) { return $false }
        if (!$restricted) { return $true }
        if ($_.PSObject.Properties['classified']) { return !$_.classified }
        # Older untagged rows may have had tags removed in an ordinary issue edit.
        $detail = Invoke-SelfProject "issues/$($_.id)"
        return $detail.PSObject.Properties['needsInitialTags'] -and $detail.needsInitialTags
    } | Sort-Object number | Select-Object number,state,type,title
    return
}
if ($Action -in 'New','Tag') {
    $catalog=Invoke-SelfProject 'tags'
    if ($Action -eq 'New' -and $Tags.Count -and $catalog.PSObject.Properties['canTriage']) {
        throw '初回のタグ付けを制限中。-Tags を外して起票し、指定されたトリアージ担当者が初回の分類を行う。'
    }
    $ids=@(foreach ($label in $Tags) {
        $match=@($catalog.items | Where-Object label -eq $label)
        if ($match.Count -ne 1) { throw "未登録または一意でないタグ $label" }
        $match[0].id
    })
    if (@($ids | Sort-Object -Unique).Count -ne $ids.Count) { throw 'タグが重複' }
}
if ($Action -eq 'Preview') {
    $preview = @(
        for ($page=0; ; $page++) {
            $part = Invoke-SelfProject "pmo/completions?page=$page"
            $part.items
            if (!$part.more) { break }
        }
    )
    $expected = @($all | Where-Object state -eq 'review')
    if ($preview.Count -ne $expected.Count) { throw 'レビュー待ちの件数が変わったため再取得が必要' }
    foreach ($row in $expected) {
        $matchesForIssue = @($preview | Where-Object { $_.issue -eq $row.id -and $_.revision -eq $row.revision })
        if ($matchesForIssue.Count -ne 1) { throw '対象課題の版が変わったため再取得が必要' }
    }
    $preview | Sort-Object number
    return
}
$byId = @{}
$byNumber = @{}
foreach ($row in $all) {
    $byId[$row.id]=$row
    $byNumber[[int]$row.number]=$row
}
if ($Action -eq 'New') {
    if (!$Title.Trim() -or !$Text.Trim() -or !$Milestone.Trim()) { throw '題名・本文・工程が必要' }
    if ($all | Where-Object { $_.title -eq $Title.Trim() -and $_.milestone -eq $Milestone.Trim() }) { throw '同じ工程と題名の課題あり' }
    $links = @(foreach ($n in $DependsOn) {
        if (!$byNumber.ContainsKey($n)) {throw "先行課題が不明 #$n"}
        $byNumber[$n].id
    })
    $public=!$PSBoundParameters.ContainsKey('VulnerabilityReason')
    $guest=Invoke-SelfProject 'guest'
    if ($dgProject -cne '54b779ea-27e8-411b-bd8a-d13e743e1b62' -or $guest.path -cne '/public/dogfooding' -or
        !$guest.canManage -or $null -eq $guest.revision) { throw '自己開発の公開設定を確認できないため起票を中止' }
    if ($public -and ($guest.mode -cne 'live' -or !$guest.canPost)) {
        throw '一般公開で起票できません。プロジェクトの公開設定と投稿権限を確認してください。'
    }
    $audience=if ($public) {'public'} else {'project'}
    $fields=@{type='task';title=$Title.Trim();body=$Text.Trim();milestone=$Milestone.Trim();dependencies=$links
        estimateHours=$EstimateHours;remainingHours=$RemainingHours;tags=$ids}
    # A stale audience or a rejected post must not silently create an internal ticket.
    $item=Invoke-SelfProject issues @{fields=$fields;audience=$audience;guestRevision=$guest.revision}
    try {
        $now=Invoke-SelfProject 'guest'
        $match=@($now.items | Where-Object id -eq $item.id)
        if ($match.Count -ne 1 -or $match[0].number -ne $item.number -or $match[0].listed -ne $public -or
            $match[0].body -ne $public -or ($public -and ($now.mode -cne 'live' -or !$match[0].publicNumber))) {
            throw '公開範囲が一致しません。'
        }
        $url=$null
        if (!$public) {
            # Initial triage can read the title and body. The reason belongs in a project-only note.
            $route="issues/$($item.id)"
            $note='【脆弱性修正の公開制限理由】'+$VulnerabilityReason.Trim()
            $saved=Invoke-SelfProject "$route/comments" @{text=$note;audience='project'}
            $check=Invoke-SelfProject $route
            if (!$saved.id -or !($check.entries | Where-Object { $_.id -eq $saved.id -and $_.text -ceq $note -and $_.projectOnly })) {
                throw '内部コメントを確認できません。'
            }
        } else {
            $url=([uri]$dgRoot).GetLeftPart([System.UriPartial]::Authority)+$guest.path+'#/issues/'+$match[0].publicNumber
        }
    } catch {
        throw "起票済み #$($item.number)。再起票せず、公開範囲と、脆弱性修正の場合は内部コメントの理由を確認してください。"
    }
    [pscustomobject]@{number=$item.number;state=$item.state;id=$item.id;audience=$audience;publicUrl=$url}
    return
}
if ($Action -eq 'List') {
    foreach ($row in ($all | Where-Object { !$_.resolution -and $_.state -ne "done" } | Sort-Object @{Expression={if ($_.state -eq 'working'){0}else{1}}},number)) {
        $detail=Invoke-SelfProject "issues/$($row.id)"
        $fields=$detail.item.fields
        $waiting=@(foreach ($link in $fields.dependencies) {
            if (!$byId.ContainsKey($link)) {throw '先行課題の参照に失敗'}
            if (!$byId[$link].resolution -and $byId[$link].state -ne 'done') { "#$($byId[$link].number)" }
        })
        $last=$null
        foreach ($entry in $detail.entries) {
            if (!$entry.kind -and $entry.text.StartsWith('【進捗】')) {$last=$entry.text}
        }
        [pscustomobject]@{number=$row.number;state=$row.state;estimateHours=$fields.estimateHours;remainingHours=$fields.remainingHours;waitingOn=$waiting -join ','
            title=$row.title;latest=$last;url="https://demiglace.dhq-boiler.dev/members.html#reportTop/$($row.id)"}
    }
    return
}
if (!$byNumber.ContainsKey($Number)) {throw "未登録 #$Number"}
$ref = $byNumber[$Number]
$route = "issues/$($ref.id)"
$detail = Invoke-SelfProject $route
switch ($Action) {
    'Show' { $detail | ConvertTo-Json -Depth 15 }
    'Tag' {
        if (!$ids.Count) {throw '追加するタグを指定'}
        if ($detail.PSObject.Properties['needsInitialTags'] -and $detail.needsInitialTags -and
            (!$catalog.PSObject.Properties['canTriage'] -or !$catalog.canTriage)) {
            throw '初回タグの保存にはトリアージ担当者の指定が必要。AIの責任者本人には権限が付かない。'
        }
        $current=$detail.item
        if ($current.revision -ne $ref.revision) {throw '課題版が変わったため再取得が必要'}
        $before=@(if ($current.fields.PSObject.Properties['tags']) { $current.fields.tags })
        $next=@($before)+@($ids | Where-Object {$_ -notin $before})
        if ($next.Count -eq $before.Count) {return}
        $saved=Invoke-SelfProject "$route/tags" @{revision=$current.revision;tagRevision=$detail.tagRevision;catalogRevision=$catalog.revision;tags=$next} 'Put'
        $after=Invoke-SelfProject $route
        if ($after.item.revision -ne $current.revision -or $after.tagRevision -ne ($detail.tagRevision+1) -or
            $saved.tagRevision -ne $after.tagRevision -or (Compare-Object $next $after.item.fields.tags)) {throw 'タグ反映の再照合に失敗'}
        "Tagged #$Number"
    }
    {$_ -in 'Start','Review'} {
        $flow=Invoke-SelfProject 'issue-flow'
        $handoffs=Invoke-SelfProject 'assignee-flow'
        $change=@{revision=$detail.item.revision;action=$Action.ToLowerInvariant();flowRevision=$flow.revision}
        if ($handoffs.PSObject.Properties['requirement']) {
            $change.requirementRevision=$handoffs.requirement.revision
            $change.handoffRevision=$handoffs.current.revision
        }
        if ($Action -eq 'Start' -and $detail.item.state -ne 'open') {
            $triage=(Invoke-SelfProject 'tags/triage').current
            $gate=if ($triage.PSObject.Properties['state']) {$triage.state}
            $edge=@($flow.edges | Where-Object {$_.from -eq $gate -and $_.to -eq 'working'})
            if (!$gate -or $gate -ne $detail.item.state -or $gate -in 'working','review','done' -or
                $edge.Count -ne 1 -or $edge[0].requireReason -or
                ($edge[0].PSObject.Properties['role'] -and $edge[0].role -notin $null,'write')) {
                throw '現在の状態から通常の着手経路を確認できません。状態遷移図を確認してください。'
            }
            $change.action='go:working'
        }
        $item=Invoke-SelfProject "$route/transition" $change
        $item | Select-Object number,state,revision
    }
    {$_ -in 'Note','Progress'} {
        if (!$Text.Trim()) {throw '記録内容が必要'}
        $note=$Text.Trim()
        if ($Action -eq 'Progress') {
            if ($null -eq $RemainingHours -or $detail.item.resolution -or $detail.item.state -eq 'done') {throw '未完了の課題と残工数が必要'}
            $note="【進捗】`n$note"
            if ($detail.item.fields.remainingHours -eq $RemainingHours -and $detail.entries.Count -and $detail.entries[-1].text -ceq $note) {return}
            $report=@{revision=$detail.item.revision;remainingHours=$RemainingHours;text=$note}
            if ($RemainingHours -eq 0 -and $detail.item.fields.PSObject.Properties['agentName'] -and $detail.item.fields.agentName) {
                $flow=Invoke-SelfProject 'issue-flow'
                $report.flowRevision=$flow.revision
                $report.aiCompletionRevision=if ($flow.PSObject.Properties['aiCompletion'] -and $flow.aiCompletion) {$flow.aiCompletion.revision} else {0}
            }
            $saved=Invoke-SelfProject "$route/progress" $report
            $check=Invoke-SelfProject $route
            if ($saved.fields.remainingHours -ne $RemainingHours -or $check.item.fields.remainingHours -ne $RemainingHours -or
                !($check.entries | Where-Object { !$_.kind -and $_.text -ceq $note })) {throw '進捗の再照合に失敗'}
            if ($saved.state -ne $detail.item.state) {
                if ($check.item.revision -ne $saved.revision -or $check.item.state -ne $saved.state) {throw '進捗後の状態が変わったため再確認が必要'}
                "Recorded #$Number ($($detail.item.state) → $($saved.state), v$($saved.revision))"
            } else {
                "Recorded #$Number"
            }
            return
        }
        if ($detail.entries | Where-Object { !$_.kind -and $_.text -ceq $note }) {return}
        $saved=Invoke-SelfProject "$route/comments" @{text=$note}
        $check=Invoke-SelfProject $route
        if (!($check.entries | Where-Object { $_.id -eq $saved.id -and $_.text -ceq $note })) {throw '記録の再照合に失敗'}
        "Recorded #$Number"
    }
}
