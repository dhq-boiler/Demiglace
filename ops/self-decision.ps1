#requires -Version 7.5
param(
    [Parameter(Mandatory)][string]$Path,
    [Parameter(Mandatory)][string]$ThreadUri,
    [switch]$Record
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
. "$PSScriptRoot/self-api.ps1"

# Only the selected exchange belongs in the ledger. No thread history, transcript or approval is requested here.
$rows=@(Get-Content -Raw -LiteralPath $Path -Encoding utf8 | ConvertFrom-Json -AsHashtable -DateKind String)
if(!$rows.Count -or !$ThreadUri.StartsWith('t3-thread://v2/') -or
    ($env:T3CODE_THREAD_ID -and $ThreadUri.Split('/')[-1] -cne $env:T3CODE_THREAD_ID)){throw '対象の作業スレッドを確認してください。'}
$digest=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($ThreadUri)))
$issues=@{}
foreach($item in Get-SelfIssues){$issues[[int]$item.number]=$item}
$viewer=(Invoke-SelfProject 'issues').viewer
$known=@{}
$batch=foreach($row in $rows){
    $number=[int]$row.number
    $item=$issues[$number]
    if(!$item -or $item.revision -ne $row.revision){throw "対象の課題版を確認してください #$number"}
    if(!$known.ContainsKey($number)){
        $detail=Invoke-SelfProject "issues/$($item.id)?withMinutes=true"
        $pins=@($detail.minutes.ids | Where-Object {$_.StartsWith('t3-v2.') -and $_.EndsWith('.'+$digest)})
        if($pins.Count -ne 1){throw "作業スレッドとのリンクを確認してください #$number"}
        $known[$number]=$pins[0]
    }
    $question=$null
    $answer=[string]$row.message
    if($row.kind -ceq 'choice'){
        $at=$answer.LastIndexOf([char]10)
        if($at -lt 1){throw '選択式の質問と回答が必要です。'}
        $question=$answer.Substring(0,$at).TrimEnd([char]13)
        $answer=$answer.Substring($at+1)
    }elseif($row.kind -cne 'statement'){throw '判断の出典種別を確認してください。'}
    if($row.position -isnot [long] -and $row.position -isnot [int] -or $row.position -lt 0){throw '発言位置が必要です。'}
    $inputData=@{
        requestId=$row.requestId; revision=$row.revision; category=$row.category; title=$row.title
        context=$row.context; question=$question; options=@($row.options); answer=$answer; summary=$row.summary
        consequences=$row.consequences; proposer=$row.proposer; source='t3'; recordedBy=$row.recordedBy
        sourceId="T3 Code · $($row.position)"; thread=$known[$number]; decidedAt=$row.decidedAt
        decider=if($row['decider']){$row.decider}else{$viewer}
        supersedes=$row['supersedes']
        related=@(foreach($n in $row.related){if(!$issues[[int]$n]){throw "参照先がありません #$n"};$issues[[int]$n].id})
        documents=@($row.documents); commits=@($row.commits); tests=@($row.tests)
    }
    [pscustomobject]@{number=$number;route="issues/$($item.id)/decision-records";payload=$inputData}
}
foreach($entry in $batch){
    if(!$Record){$entry;continue}
    $saved=Invoke-SelfProject $entry.route $entry.payload
    [pscustomobject]@{issue=$entry.number;number=$saved.number;digest=$saved.digest}
}
