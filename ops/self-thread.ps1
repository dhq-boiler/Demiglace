#requires -Version 7.5
param(
    [Parameter(Mandatory,Position=0)][ValidateSet('Link','Threads','Issues','Unlink')][string]$Action,
    [Parameter(Position=1)][int]$Number,
    [string]$ThreadUri,
    [string]$Reason
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# The trace reference has a 96-character limit. Keep all UUIDs, including delegated task IDs.
$uuid = '[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}'
$delegation = 'thread:delegated-task:command%3Amcp%3A'
$separator = '%3Adelegate-task%3A'
function New-ThreadRecord([string]$Uri) {
    if ($Uri -cnotmatch "\At3-thread://v2/($uuid)/(?:($uuid)|$delegation($uuid)$separator($uuid))\z") {
        throw 'T3 Code の v2 スレッド URI を指定してください。'
    }
    $hex = ($Matches[1]+$Matches[2]+$Matches[3]+$Matches[4]).Replace('-','')
    if ($Matches.Values -contains [guid]::Empty.ToString()) { throw '空の ID は使えません。' }
    $bytes = [Convert]::FromHexString($hex)
    $token = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
    $ref = 't3-v2.'+$token
    $digest = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($Uri)))
    [pscustomobject]@{ uri=$Uri; reference=$ref; digest=$digest; node=@{type='minutes_snapshot';id="$ref.$digest"} }
}
function Read-ThreadRecord([string]$Id) {
    if ($Id -cnotmatch '\At3-v2\.([A-Za-z0-9_-]{43}|[A-Za-z0-9_-]{64})\.[A-F0-9]{64}\z') {
        throw '作業スレッドの参照形式が不正です。'
    }
    $token = $Matches[1].Replace('-','+').Replace('_','/')
    if ($token.Length -eq 43) { $token += '=' }
    $hex = [Convert]::ToHexStringLower([Convert]::FromBase64String($token))
    $ids = @(for ($offset=0; $offset -lt $hex.Length; $offset+=32) {
        [guid]::ParseExact($hex.Substring($offset,32),'N').ToString()
    })
    $thread = if ($ids.Count -eq 2) { $ids[1] } else { $delegation+$ids[1]+$separator+$ids[2] }
    $record = New-ThreadRecord "t3-thread://v2/$($ids[0])/$thread"
    if ($record.node.id -cne $Id) { throw '作業スレッドの参照先と記録が一致しません。' }
    $record
}

if (($Action -eq 'Issues' -and $PSBoundParameters.ContainsKey('Number')) -or
    ($Action -ne 'Issues' -and $Number -le 0)) { throw '対象の課題番号を確認してください。' }
if ($Action -eq 'Unlink' -and (!$Reason.Trim() -or $Reason.Length -gt 500)) { throw '解除理由は1～500文字で指定してください。' }
if ($ThreadUri) {
    $record = New-ThreadRecord $ThreadUri
    if ($Action -eq 'Link' -and $env:T3CODE_THREAD_ID -and $ThreadUri.Split('/')[-1] -cne $env:T3CODE_THREAD_ID) {
        throw '実行中の T3 Code スレッドと指定された URI が一致しません。'
    }
}

. "$PSScriptRoot/self-api.ps1"
$all = @(Get-SelfIssues)
$ledger = $all | Where-Object number -eq 102
if (!$ledger) { throw '自己開発のスレッド参照台帳 #102 がありません。' }
if ($Number) {
    $issue = $all | Where-Object number -eq $Number
    if (!$issue) { throw "未登録 #$Number" }
}

function Assert-ThreadGraph($Graph) {
    # Older Web versions only signal truncation for the entire graph.
    $partial = if ($Graph.PSObject.Properties['directTruncated']) { $Graph.directTruncated }
        else { $Graph.truncated -and ($Graph.nodes.Count -ge 200 -or $Graph.links.Count -ge 800) }
    if ($partial) { throw '追跡結果の上限を確認してください。' }
}
function Get-ThreadEdges([string]$Type,[string]$Id,[string]$Direction) {
    $graph = Invoke-SelfProject "trace/$Type/${Id}?direction=$Direction&depth=1"
    Assert-ThreadGraph $graph
    foreach ($edge in $graph.links) {
        if ($edge.relation -ceq 'documents' -and $edge.from.type -ceq 'minutes_snapshot' -and
            $edge.from.id.StartsWith('t3-v2.',[StringComparison]::Ordinal) -and $edge.to.type -ceq 'issue' -and
            (($Direction -eq 'in' -and $edge.to.id -ceq $Id) -or ($Direction -eq 'out' -and $edge.from.id -ceq $Id))) {
            $edge
        }
    }
}
function Show-Association($Edge) {
    $row = $all | Where-Object id -eq $Edge.to.id
    if (!$row) { throw '関連課題が見つかりません。' }
    [pscustomobject]@{
        number=$row.number; title=$row.title; state=$row.state
        issueUrl="https://demiglace.dhq-boiler.dev/projects/$dgProject/issues/$($row.number)"
        threadUri=(Read-ThreadRecord $Edge.from.id).uri; linkId=$Edge.id
    }
}
if ($Action -eq 'Threads') {
    foreach ($edge in Get-ThreadEdges issue $issue.id in) { Show-Association $edge }
    return
}

$catalog = Invoke-SelfProject "trace/issue/$($ledger.id)?direction=out&depth=1"
Assert-ThreadGraph $catalog
$pins = @($catalog.links | Where-Object {
    $_.relation -ceq 'references' -and $_.from.type -ceq 'issue' -and $_.from.id -ceq $ledger.id -and
    $_.to.type -ceq 'minutes_snapshot' -and $_.to.id.StartsWith('t3-v2.',[StringComparison]::Ordinal)
})
if (!$ThreadUri) {
    if (!$env:T3CODE_THREAD_ID) { throw 'T3 Code のスレッド URI を -ThreadUri に指定してください。' }
    $current = @(foreach ($pin in $pins) {
        $candidate = Read-ThreadRecord $pin.to.id
        if ($candidate.uri.Split('/')[-1] -ceq $env:T3CODE_THREAD_ID) { $candidate }
    })
    if ($current.Count -ne 1) { throw '初回登録時や同名 ID が複数の環境にあるときは -ThreadUri が必要です。' }
    $record = $current[0]
}
$node = $record.node
if (!($pins | Where-Object { $_.to.id -ceq $node.id })) {
    if ($Action -ne 'Link') { return }
    $pin = Invoke-SelfProject 'trace/documents' @{
        issue=$ledger.id; kind='minutes'; reference=$record.reference; digest=$record.digest
    }
    if ($pin.type -cne $node.type -or $pin.id -cne $node.id) { throw '参照票の登録結果が一致しません。' }
}
$edges = @(Get-ThreadEdges $node.type $node.id out)
if ($Action -eq 'Issues') {
    foreach ($edge in $edges) { Show-Association $edge }
    return
}
$existing = $edges | Where-Object { $_.to.id -ceq $issue.id }
if ($Action -eq 'Unlink') {
    if (!$existing) { return }
    $path = "trace/links/$($existing.id)"
    Invoke-SelfProject "$path/unlink" @{reason=$Reason.Trim()} | Out-Null
    $removed = Invoke-SelfProject $path
    if (!$removed.removed -or $removed.reason -cne $Reason.Trim()) { throw '解除履歴を照合できません。' }
} elseif (!$existing) {
    $saved = Invoke-SelfProject 'trace/links' @{from=$node; to=@{type='issue';id=$issue.id}; relation='documents'}
}
$found = Get-ThreadEdges issue $issue.id in | Where-Object { $_.from.id -ceq $node.id }
if ($Action -eq 'Unlink') {
    if ($found) { throw '関連が残っています。' }
    return
}
$expected = if ($existing) { $existing.id } else { $saved.id }
if (!$found -or $found.id -cne $expected) { throw '作業スレッドの関連を再照合できません。' }
Show-Association $found
