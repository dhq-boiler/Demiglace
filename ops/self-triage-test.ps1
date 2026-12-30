#requires -Version 7.5
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$folder = [IO.Directory]::CreateTempSubdirectory('dg-triage-')
$runner = Join-Path $folder.FullName 'self-work.ps1'
$fixture = Join-Path $folder.FullName 'self-api.ps1'
try {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'self-work.ps1') -Destination $runner
    @'
$dgProject='54b779ea-27e8-411b-bd8a-d13e743e1b62'
$dgRoot='https://example.invalid/api/projects'
function Get-SelfIssues {
    foreach ($n in 1..5) {
        $row=[ordered]@{number=$n;id="i$n";state='open';type='task';title="Ticket $n";revision=1;tags=@()}
        if ($n -eq 1) { $row.classified=$false }
        if ($n -eq 2) { $row.classified=$true }
        if ($n -eq 5) { $row.tags=@('already') }
        [pscustomobject]$row
    }
}
function Invoke-SelfProject($Route,$Data=$null,$Method='Post') {
    if ($Route -eq 'tags') {
        $catalog=@{revision=1;items=@([pscustomobject]@{id='t1';label='feature'})}
        if ($mode -ne 'off') { $catalog.canTriage=$mode -eq 'allowed' }
        return [pscustomobject]$catalog
    }
    if ($Route -eq 'guest') {
        return [pscustomobject]@{path='/public/dogfooding';mode='live';canPost=$true;canManage=$true;revision=7
            items=@([pscustomobject]@{id='i6';number=6;listed=$true;body=$true;publicNumber=3})}
    }
    if ($Route -eq 'issues' -and $Data.audience -ceq 'public' -and $Data.guestRevision -eq 7 -and $Data.fields.tags.Count -eq 0) { return [pscustomobject]@{number=6;state='open';id='i6'} }
    if ($Route -eq 'issues/i1/tags' -and $Method -eq 'Put' -and $mode -eq 'allowed' -and
        $Data.tagRevision -eq 0 -and $Data.revision -eq 1 -and $Data.tags[0] -eq 't1') {
        $script:savedTag=$true
        return [pscustomobject]@{tagRevision=1}
    }
    if ($Route -in 'issues/i1','issues/i3','issues/i4') {
        $detail=[ordered]@{item=[pscustomobject]@{revision=1;fields=[pscustomobject]@{tags=@()}};tagRevision=0}
        if ($script:savedTag) { $detail.tagRevision=1; $detail.item.fields.tags=@('t1') }
        elseif ($Route -ne 'issues/i4') { $detail.needsInitialTags=$true }
        return [pscustomobject]$detail
    }
    throw "Unexpected request $Method $Route"
}
$script:savedTag=$false
'@ | Set-Content -LiteralPath $fixture -Encoding utf8
    $mode='off'
    if ((@(& $runner Triage).number -join ',') -ne '1,2,3,4') { throw 'Unrestricted listing' }
    $mode='restricted'
    if ((@(& $runner Triage).number -join ',') -ne '1,3') { throw 'First classification listing' }
    $fields=@{Title='Title';Text='Body';Milestone='Test'}
    if ((& $runner New @fields).number -ne 6) { throw 'Missing untagged issue' }
    try { & $runner New @fields -Tags feature; throw 'Accepted a tag at creation' }
    catch { if (!$_.Exception.Message.StartsWith('初回のタグ付けを制限中')) { throw } }
    try { & $runner Tag 1 -Tags feature; throw 'Accepted an undesignated user' }
    catch { if (!$_.Exception.Message.StartsWith('初回タグの保存には')) { throw } }
    $mode='allowed'
    if ((& $runner Tag 1 -Tags feature) -ne 'Tagged #1') { throw 'Missing initial tags' }
    'PASS self-work tagless creation, unassigned user, designated triager, legacy and removed tags'
} finally {
    foreach ($file in $runner,$fixture) {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    }
    $folder.Delete()
}
