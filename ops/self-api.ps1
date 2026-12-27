#requires -Version 7.5
$ErrorActionPreference = 'Stop'
$dgProject = '54b779ea-27e8-411b-bd8a-d13e743e1b62'
$dgRoot = 'https://demiglace.dhq-boiler.dev/api/projects'
$dgFolder = Join-Path $env:LOCALAPPDATA 'Demiglace'
$dgThumb = (Get-Content (Join-Path $dgFolder 'owner.thumbprint') -Raw).Trim()
$dgAuth = @{
    Certificate = Get-Item "Cert:\CurrentUser\My\$dgThumb"
    Authentication = 'Bearer'
    Token = Get-Content (Join-Path $dgFolder 'demiglace-owner-lightsail.dpapi') -Raw | ConvertTo-SecureString
    MaximumRedirection = 0
    TimeoutSec = 25
}
function Invoke-SelfProject([string]$Route, $Data=$null, [string]$Method='Post') {
    $request = @{Uri="$dgRoot/$dgProject/$Route"}
    if ($null -ne $Data) {
        $request.Method=$Method
        $request.ContentType='application/json; charset=utf-8'
        $request.Body=($Data | ConvertTo-Json -Compress -Depth 12)
    }
    Invoke-RestMethod @dgAuth @request
}
function Get-SelfIssues {
    $account = Invoke-RestMethod @dgAuth -Uri $dgRoot
    if ($account.user -cne 'demiglace-owner' -or $account.projects.id -notcontains $dgProject) { throw '自己開発の接続先不一致' }
    for ($page=0; ; $page+=25) {
        $part = Invoke-SelfProject "issues?page=$page&pages=25"
        $part.items
        if (!$part.more) { break }
    }
}
