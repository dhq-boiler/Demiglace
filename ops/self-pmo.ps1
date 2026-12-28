#requires -Version 7.5
[CmdletBinding(DefaultParameterSetName='Preview')]
param(
    [Parameter(Mandatory,ParameterSetName='Preview')][int[]]$Number,
    [Parameter(Mandatory,ParameterSetName='Register')][string]$Register
)
. "$PSScriptRoot/self-api.ps1"
if ($PSCmdlet.ParameterSetName -eq 'Register') {
    $expected = Get-Content -LiteralPath $Register -Raw | ConvertFrom-Json -AsHashtable
    $Number = @($expected.targets | ForEach-Object { $_.number })
}
if ($Number.Count -notin 1..32 -or @($Number | Sort-Object -Unique).Count -ne $Number.Count) {
    throw '対象は重複のない1〜32件に限定'
}
$issues = @(Get-SelfIssues)
$charter = Invoke-SelfProject 'constitution'
$control = Invoke-SelfProject 'automation'
$flow = Invoke-SelfProject 'issue-flow'
if (!$charter.document.pmoAcceptance -or $control.stopped) { throw '通常課題の受入れが無効または緊急停止中' }
$live = Join-Path $dgFolder 'justice'
$config = Get-Content -LiteralPath "$live/suite.json" -Raw | ConvertFrom-Json -AsHashtable
$hash = python -B -I -c "import sys,pathlib; sys.path.insert(0,sys.argv[1]); from justice_ai import fingerprint; print(fingerprint(pathlib.Path(sys.argv[2])))" $PSScriptRoot "$live/suite"
if ($LASTEXITCODE -or $hash -cne $config.sha256) { throw '配布済みの検証一式と不一致' }
$targets = foreach ($n in $Number) {
    $rows = @($issues | Where-Object number -eq $n)
    if ($rows.Count -ne 1 -or $rows[0].state -notin 'working','review') { throw "対象外 #$n" }
    $i = $rows[0]
    $revision = $i.revision + [int]($i.state -eq 'working')
    $pin = $config.versions[$i.id]
    if (!$pin -or $pin[0] -ne $n -or $pin[1] -ne $revision) { throw "配布済みの課題版と不一致 #$n" }
    $r = Invoke-SelfProject "issues/$($i.id)/rechecks"
    if (!$r.online -or !$r.automatic -or $r.governed -or $r.stopped -or $r.revision -ne $i.revision -or
        $r.state -in 'running','pending') { throw "依頼不可 #$n" }
    [ordered]@{issue=$i.id; number=$n; revision=$revision; entries=$r.entries; sequence=$r.total}
}
$release = [ordered]@{
    charterRevision=$charter.latest; flowRevision=$flow.revision; controlRevision=$control.revision
    artifact=$hash; targets=@($targets)
}
if ($PSCmdlet.ParameterSetName -eq 'Preview') { $release | ConvertTo-Json -Depth 5; return }
if (($expected | ConvertTo-Json -Depth 5 -Compress) -cne ($release | ConvertTo-Json -Depth 5 -Compress)) {
    throw '確認した配布対象や運用条件に変更あり。依頼を中止'
}
Invoke-SelfProject 'pmo/intake' $release
