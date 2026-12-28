#requires -Version 7.5
$ErrorActionPreference = 'Stop'
$fixture = New-TemporaryFile
$work = New-Item -ItemType Directory -Path ($fixture.FullName + '.pmo')
try {
    $script = Join-Path $work 'self-pmo.ps1'
    $file = Join-Path $work 'preview.json'
    $config = Join-Path $work 'justice/suite.json'
    New-Item -ItemType Directory -Path (Join-Path $work 'justice/suite') | Out-Null
    foreach ($name in 'self-pmo.ps1','justice_ai.py','justice_env.py') {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $work
    }
    $id = [guid]::NewGuid().ToString()
    $last = [guid]::NewGuid()
    $i = @{id=$id;number=93;state='review';revision=3}
    $review = @{online=$true;automatic=$true;revision=3;entries=1;state='answered';total=1;governed=$false;stopped=$false
        request=@{id="$last";revision=3;acceptance=@{}}}
    $submissions = [System.Collections.Generic.List[object]]::new()
    @{
        versions=@{$id=@(93,3)}
        sha256=[Convert]::ToHexStringLower([Security.Cryptography.SHA256]::HashData([byte[]]::new(0)))
    } | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $config
    @'
$dgFolder = $PSScriptRoot
$dgProject = '54b779ea-27e8-411b-bd8a-d13e743e1b62'
function Get-SelfIssues { [pscustomobject]$scriptIssue }
function Invoke-SelfProject($path,$body) {
    switch ($path) {
        'constitution' { @{document=@{pmoAcceptance=$true};latest=3} }
        'automation' { @{revision=0;stopped=$false} }
        'issue-flow' { @{revision=0} }
        "issues/$id/rechecks" { $review }
        "issues/$id" { @{item=@{fields=@{body=$bodyText}}} }
        'pmo/intake' { $submissions.Add($body) }
        default { throw 'unexpected route' }
    }
}
'@ | Set-Content -LiteralPath (Join-Path $work 'self-api.ps1')
    function Assert-Denied([scriptblock]$operation,[string]$reason) {
        try { & $operation | Out-Null } catch {
            if ($_.Exception.Message.Contains($reason)) { return }
            throw
        }
        throw "Expected refusal for $reason"
    }
    $scriptIssue = $i
    Assert-Denied { & $script -Number 93 } '再依頼'
    Assert-Denied { & $script -Number 93 -RetryRequest ([guid]::NewGuid()) } '再依頼'
    Assert-Denied { & $script -Number 93,94 -RetryRequest $last } '1件'
    & $script -Number 93 -RetryRequest $last | Set-Content -LiteralPath $file
    $review.request.id = [guid]::NewGuid().ToString()
    Assert-Denied { & $script -Register $file } '再依頼'
    $review.request.id = "$last"
    $review.state = 'running'
    Assert-Denied { & $script -Register $file } '依頼不可'
    $review.state = 'answered'
    $review.total++
    Assert-Denied { & $script -Register $file } '変更あり'
    $review.total--
    if ($submissions.Count) { throw 'Unexpected registration' }
    & $script -Register $file
    if ($submissions.Count -ne 1 -or $submissions[0].Contains('retryRequest') -or
        $submissions[0].targets[0].sequence -ne 1) { throw 'Unexpected intake payload' }
    $review.request.acceptance = $null
    Assert-Denied { & $script -Number 93 -RetryRequest $last } '再依頼'
    $preview = & $script -Number 93 | ConvertFrom-Json
    if ($preview.targets[0].revision -ne 3 -or $preview.PSObject.Properties['retryRequest']) { throw 'Reference answer blocked first intake' }
    $i.state = 'working'
    $i.revision = $review.revision = 2
    $preview = & $script -Number 93 | ConvertFrom-Json
    if ($preview.targets[0].revision -ne 3) { throw 'Wrong future version' }
    $i.agentName = 'demiglace-pmo'
    Assert-Denied { & $script -Number 93 } 'PMO'
    if ($submissions.Count -ne 1) { throw 'Unexpected registration' }
    $i.Remove('agentName')
    $review.request = $null
    $review.total = 0
    $review.state = 'none'
    & $script -Number 93 | Set-Content -LiteralPath $file
    & $script -Register $file
    if ($submissions.Count -ne 2 -or $submissions[1].targets[0].sequence -ne 0 -or
        $submissions[1].targets[0].revision -ne 3) { throw 'First registration blocked' }
    'PASS self-pmo preview, future version, self-assignment, explicit single retry and stale registration'
    $product = [guid]::NewGuid()
    $folder = Join-Path $work "justice/projects/$product"
    New-Item -ItemType Directory -Path "$folder/suite" | Out-Null
    '["画面","結果"]' | Set-Content -LiteralPath "$folder/suite/checks.json"
    $hash = python -B -I -c "import sys,pathlib; sys.path.insert(0,sys.argv[1]); from justice_ai import fingerprint; print(fingerprint(pathlib.Path(sys.argv[2])))" $work.FullName "$folder/suite"
    @{project="$product";sequence=1;sha256=$hash;versions=@{$id=@(93,3)}} |
        ConvertTo-Json -Depth 5 | Set-Content -LiteralPath "$folder/suite.json"
    $bodyText = "- [ ] 画面`n- [ ] 結果"
    & $script -ProductProject $product -Number 93 | Set-Content -LiteralPath $file
    Assert-Denied { & $script -Register $file } '変更あり'
    $bodyText = "- [ ] 結果`n- [ ] 画面"
    Assert-Denied { & $script -ProductProject $product -Register $file } '検証項目'
    $bodyText = "- [ ] 画面`n- [ ] 結果"
    & $script -ProductProject $product -Register $file
    $review.total++
    Assert-Denied { & $script -ProductProject $product -Register $file } '依頼回数'
    if ($submissions.Count -ne 3) { throw 'Unexpected product intake' }
    'PASS G2/G4 product profile, sequence and exact ordered checklist'
} finally {
    if ($work.FullName -eq ($fixture.FullName + '.pmo') -and $work.Parent.FullName -eq $fixture.DirectoryName) {
        Remove-Item -LiteralPath $work.FullName -Recurse -Force
    }
    Remove-Item -LiteralPath $fixture.FullName
}
