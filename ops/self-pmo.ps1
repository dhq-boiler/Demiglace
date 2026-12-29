#requires -Version 7.5
[CmdletBinding(DefaultParameterSetName='Preview')]
param(
    [guid]$ProductProject,
    [Parameter(Mandatory,ParameterSetName='Preview')][int[]]$Number,
    [Parameter(ParameterSetName='Preview')][Nullable[guid]]$RetryRequest,
    [Parameter(Mandatory,ParameterSetName='Register')][string]$Register
)
. "$PSScriptRoot/self-api.ps1"
$live = Join-Path $dgFolder 'justice'
if ($PSBoundParameters.ContainsKey('ProductProject')) {
    if ($ProductProject -eq [guid]::Empty -or $ProductProject -eq $dgProject) { throw '製品プロジェクトを指定' }
    $dgProject = "$ProductProject"
    $live = Join-Path $live "projects/$dgProject"
}
if ($PSCmdlet.ParameterSetName -eq 'Register') {
    $expected = Get-Content -LiteralPath $Register -Raw | ConvertFrom-Json -AsHashtable
    $Number = @($expected.targets | ForEach-Object { $_.number })
    $RetryRequest = $expected['retryRequest']
}
if ($Number.Count -notin 1..32 -or @($Number | Sort-Object -Unique).Count -ne $Number.Count) {
    throw '対象は重複のない1〜32件に限定'
}
if ($null -ne $RetryRequest -and $Number.Count -ne 1) { throw '再依頼は前回の依頼IDを指定して1件ずつ確認' }
$issues = @(Get-SelfIssues)
$charter = Invoke-SelfProject 'constitution'
$control = Invoke-SelfProject 'automation'
$flow = Invoke-SelfProject 'issue-flow'
if (!$charter.document.pmoAcceptance -or $control.stopped) { throw '通常課題の受入れが無効または緊急停止中' }
$config = Get-Content -LiteralPath "$live/suite.json" -Raw | ConvertFrom-Json -AsHashtable
if ($ProductProject -and ($config.project -cne $dgProject -or $Number.Count -ne 1)) { throw '配布済みの製品と対象1件を確認' }
$hash = python -B -I -c "import sys,pathlib; sys.path.insert(0,sys.argv[1]); from justice_ai import fingerprint; print(fingerprint(pathlib.Path(sys.argv[2])))" $PSScriptRoot "$live/suite"
if ($LASTEXITCODE -or $hash -cne $config.sha256) { throw '配布済みの検証一式と不一致' }
if (!$ProductProject) {
    $catalogDigest=(Get-FileHash -LiteralPath "$live/suite/src/ReviewCatalog.json").Hash.ToLowerInvariant()
    if ((Invoke-SelfProject 'pmo/catalog').sha256 -cne $catalogDigest) {
        throw 'Webと司法AIの審査対応表が一致しません。self-review-catalog.ps1 で差分を確認してください。'
    }
}
$targets = foreach ($n in $Number) {
    $rows = @($issues | Where-Object number -eq $n)
    if ($rows.Count -ne 1 -or $rows[0].state -notin 'working','review') { throw "対象外 #$n" }
    $i = $rows[0]
    if ($i.PSObject.Properties['agentName'] -and $i.agentName -eq 'demiglace-pmo' -and
        (!$i.PSObject.Properties['reviewTransfer'] -or !$i.reviewTransfer -or
         $i.reviewTransfer.implementerAgent -eq 'demiglace-pmo' -or $i.reviewTransfer.coordinator -ne $i.assignee)) {
        throw "PMO自身の担当課題は独立受入れ対象外 #$n"
    }
    $revision = $i.revision + [int]($i.state -eq 'working')
    $pin = $config.versions[$i.id]
    if (!$pin -or $pin[0] -ne $n -or $pin[1] -ne $revision) { throw "配布済みの課題版と不一致 #$n" }
    $r = Invoke-SelfProject "issues/$($i.id)/rechecks"
    if ($ProductProject) {
        if ($r.total+1 -ne $config.sequence) { throw '許可された依頼回数と不一致' }
        $detail = Invoke-SelfProject "issues/$($i.id)"
        $checks = @(Get-Content -LiteralPath "$live/suite/checks.json" -Raw | ConvertFrom-Json)
        $actual = @($detail.item.fields.body -split '\n' | ForEach-Object {
            if ($_.Trim() -match '^- \[[x ]\] (.+)$') { $Matches[1].Trim() }
        })
        if (!$checks.Count -or ($checks -join "`n") -cne ($actual -join "`n")) { throw '検証項目と不一致' }
    }
    if (!$r.online -or !$r.automatic -or $r.governed -or $r.stopped -or $r.revision -ne $i.revision -or
        $r.state -in 'running','pending') { throw "依頼不可 #$n" }
    $repeat = $r.total -gt 0 -and $r.request.revision -eq $revision -and $null -ne $r.request.acceptance
    if ($repeat -and ($null -eq $RetryRequest -or $RetryRequest -ne $r.request.id)) {
        throw "再依頼には前回の独立受入れの依頼IDを -RetryRequest で指定 #$n"
    }
    if (!$repeat -and $null -ne $RetryRequest) { throw "再依頼対象に変更あり #$n" }
    [ordered]@{issue=$i.id; number=$n; revision=$revision; entries=$r.entries; sequence=$r.total}
}
$release = [ordered]@{
    charterRevision=$charter.latest; flowRevision=$flow.revision; controlRevision=$control.revision
    artifact=$hash; targets=@($targets)
}
if (!$ProductProject) { $release.catalogDigest=$catalogDigest }
if ($null -ne $RetryRequest) { $release.retryRequest = "$RetryRequest" }
if ($PSCmdlet.ParameterSetName -eq 'Preview') { $release | ConvertTo-Json -Depth 5; return }
if (($expected | ConvertTo-Json -Depth 5 -Compress) -cne ($release | ConvertTo-Json -Depth 5 -Compress)) {
    throw '確認した配布対象や運用条件に変更あり。依頼を中止'
}
$release.Remove('retryRequest')
Invoke-SelfProject 'pmo/intake' $release
