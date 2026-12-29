#requires -Version 7.5
[CmdletBinding(DefaultParameterSetName='Preview')]
param(
    [Parameter(Mandatory,ParameterSetName='Apply')][string]$Apply,
    [Parameter(ParameterSetName='Preview')][ValidateRange(0,2147483647)][Nullable[int]]$Restore
)
. "$PSScriptRoot/self-api.ps1"
$live=Join-Path $dgFolder 'justice'
if($PSCmdlet.ParameterSetName -eq 'Apply'){
    $expected=Get-Content -LiteralPath $Apply -Raw | ConvertFrom-Json -AsHashtable
    if($null -ne $expected['restore']){$Restore=$expected['restore']}
}
# A preview must never be able to supply a path or substitute its own file contents.
$file=Join-Path $live 'suite/src/ReviewCatalog.json'
$bytes=[IO.File]::ReadAllBytes($file)
$digest=[Convert]::ToHexStringLower([Security.Cryptography.SHA256]::HashData($bytes))
$artifact=python -B -I -c "import sys,pathlib; sys.path.insert(0,sys.argv[1]); from justice_candidate_check import installed_catalog; print(installed_catalog(pathlib.Path(sys.argv[2])))" $PSScriptRoot $live
if($LASTEXITCODE -or $artifact -cnotmatch '^[a-f0-9]{64}$' -or (Get-FileHash $file).Hash -ne $digest){
    throw '配布済みの司法AIと検証一式を確認してください。'
}
$current=Invoke-SelfProject 'pmo/catalog'
$numbers=@(([Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json).items.number | Sort-Object)
$plan=[ordered]@{
    project=$dgProject; revision=$current.revision; previous=$current.sha256
    sha256=$digest; artifact=$artifact; restore=$Restore
    added=@($numbers | Where-Object {$_ -notin $current.numbers})
    removed=@($current.numbers | Where-Object {$_ -notin $numbers})
}
if($null -eq $Restore -and $plan.removed.Count){throw '既存項目を削除できません。切り戻しには保存済みの版を指定してください。'}
if($PSCmdlet.ParameterSetName -eq 'Preview'){ $plan | ConvertTo-Json -Depth 5; return }
if(($expected | ConvertTo-Json -Depth 5 -Compress) -cne ($plan | ConvertTo-Json -Depth 5 -Compress)){
    throw '確認後に版または検証一式が変わりました。'
}
if($current.revision -gt 0 -and $current.sha256 -ceq $digest){$current;return}
$body=@{revision=$current.revision;sha256=$digest}
if($null -ne $Restore){$body.restore=$Restore}
else{$body.content=[Convert]::ToBase64String($bytes)}
$result=Invoke-SelfProject 'pmo/catalog' $body Put
if($result.revision -ne $current.revision+1 -or $result.sha256 -cne $digest -or
   ($result.numbers -join ',') -cne ($numbers -join ',')){throw '反映後の対応表が一致しません。'}
$result
