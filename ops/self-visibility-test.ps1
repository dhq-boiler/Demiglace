#requires -Version 7.5
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$folder=[IO.Directory]::CreateTempSubdirectory('dg-visibility-')
$testScript=Join-Path $folder.FullName 'self-work.ps1'
$fixture=Join-Path $folder.FullName 'self-api.ps1'
try {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'self-work.ps1') -Destination $testScript
    @'
$dgProject='54b779ea-27e8-411b-bd8a-d13e743e1b62'
$dgRoot='https://example.invalid/api/projects'
function Get-SelfIssues {
    [pscustomobject]@{number=2;id='id2';title='First';milestone='Test'}
}
function Invoke-SelfProject($Route,$Data=$null,$Method='Post') {
    switch ($Route) {
        'tags' {return [pscustomobject]@{items=@();canTriage=$false}}
        'guest' {
            $live=$test.mode -ne 'private'
            $listed=$test.created.Count -and $test.created[0].audience -ceq 'public'
            if ($test.mode -eq 'wrongScope') {$listed=!$listed}
            $path=if ($test.mode -eq 'other') {'/public/other'} else {'/public/dogfooding'}
            return [pscustomobject]@{
                mode=if ($live) {'live'} else {'stopped'}
                canPost=$live -and $test.mode -ne 'revoked'
                canManage=$true;path=$path;revision=7+$test.created.Count
                items=@([pscustomobject]@{id='id3';number=3;listed=$listed;body=$listed;publicNumber=if($listed){1}})
            }
        }
        'issues' {
            $test.created+=@($Data)
            if ($test.mode -eq 'stale') { throw '409' }
            if ($test.mode -eq 'unsafe') { throw '422' }
            return [pscustomobject]@{number=3;id='id3';state='open'}
        }
        'issues/id3/comments' {
            $test.comments+=@($Data)
            if ($test.mode -eq 'noteFailed') {throw 'unavailable'}
            return [pscustomobject]@{id='note1'}
        }
        'issues/id3' {
            $note=$test.comments[0]
            $private=$note.audience -ceq 'project' -and $test.mode -ne 'noteUnverified'
            return [pscustomobject]@{entries=@([pscustomobject]@{id='note1';text=$note.text;projectOnly=$private})}
        }
    }
    throw "Unexpected request $Method $Route"
}
'@ | Set-Content -LiteralPath $fixture -Encoding utf8NoBOM
    $new=@{Title='  Permissions  ';Text=' Body ';Milestone='Test';DependsOn=@(2);EstimateHours=3;RemainingHours=2}
    $reason='公開すると修正前の悪用につながるため'
    $test=@{mode='live';created=@();comments=@()}
    $result=& $testScript New @new
    $request=$test.created[0]
    if ($test.created.Count -ne 1 -or $test.comments.Count -or $request.audience -cne 'public' -or $request.guestRevision -ne 7 -or
        $request.fields.title -cne 'Permissions' -or $request.fields.body -cne 'Body' -or $request.fields.dependencies[0] -cne 'id2' -or
        $request.fields.estimateHours -ne 3 -or $request.fields.remainingHours -ne 2 -or
        $result.number -ne 3 -or $result.audience -cne 'public' -or $result.publicUrl -cne 'https://example.invalid/public/dogfooding#/issues/1') {
        throw 'Public issue or assigned public link changed'
    }
    'PASS normal creation pins the public settings, preserves fields and reports the actual public number'
    $test=@{mode='live';created=@();comments=@()}
    $result=& $testScript New @new -VulnerabilityReason $reason
    $request=$test.created[0]
    if ($test.created.Count -ne 1 -or $test.comments.Count -ne 1 -or $request.audience -cne 'project' -or
        $request.guestRevision -ne 7 -or ($request|ConvertTo-Json -Depth 6).Contains($reason) -or
        $test.comments[0].audience -cne 'project' -or !$test.comments[0].text.Contains($reason) -or
        $result.publicUrl -or $result.audience -cne 'project') { throw 'Project-only reason was not isolated' }
    'PASS vulnerability reason only in the separate internal note'
    foreach($bad in @('','  ',('a'*501))) {
        $test=@{mode='live';created=@();comments=@()}
        try { & $testScript New @new -VulnerabilityReason $bad; throw 'Invalid reason accepted' }
        catch [System.Management.Automation.ParameterBindingException] { }
        if($test.created.Count){throw 'Wrong scope on empty reason'}
    }
    'PASS a missing, blank or oversized explicit reason never falls back to public'
    foreach ($mode in 'private','revoked','other','stale','unsafe','wrongScope','noteFailed','noteUnverified') {
        $test=@{mode=$mode;created=@();comments=@()}
        $extra=if($mode.StartsWith('note')){@{VulnerabilityReason=$reason}}else{@{}}
        $expected=switch($mode){
            'private' {'一般公開で起票できません'}
            'revoked' {'一般公開で起票できません'}
            'other' {'自己開発の公開設定を確認できない'}
            'stale' {'409'}
            'unsafe' {'422'}
            default {'起票済み #3'}
        }
        try { & $testScript New @new @extra; throw "Unexpected success: $mode" }
        catch { if (!$_.Exception.Message.StartsWith($expected) -or $_.Exception.Message.Contains($reason)) {throw} }
        $writes=if ($mode -in 'private','revoked','other'){0}else{1}
        if ($test.created.Count -ne $writes -or $test.comments.Count -gt 1){throw "Unexpected retry: $mode"}
    }
    'PASS scope, permission, stale settings, unsafe text and partial failures without retries'
} finally {
    foreach ($file in $testScript,$fixture) {
        if(Test-Path -LiteralPath $file){Remove-Item -LiteralPath $file}
    }
    $folder.Delete()
}
