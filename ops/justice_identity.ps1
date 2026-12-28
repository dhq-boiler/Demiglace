# The Administrators SID may be deny-only in a filtered logon token.
$ErrorActionPreference='Stop'
$identity=[Security.Principal.WindowsIdentity]::GetCurrent()
try {
    $profile=[Environment]::GetFolderPath('LocalApplicationData')
    if (!$profile -or $profile -ne $env:LOCALAPPDATA) { throw 'Unexpected profile' }
    $folder=Join-Path $profile 'Demiglace'
    $rows=& (Join-Path ([Environment]::SystemDirectory) 'whoami.exe') /groups /fo csv /nh
    if ($LASTEXITCODE -ne 0 -or !$rows) { throw 'Cannot verify token groups' }
    $groups=$rows | ConvertFrom-Csv -Header Name,Type,Sid,Attributes
    if (!$groups -or @($groups | Where-Object { $_.Sid -notmatch '^S-1-[0-9]+(-[0-9]+)+$' }).Count) {
        throw 'Cannot verify token groups'
    }
    if (!$identity.User -or $identity.IsSystem -or $groups.Sid -contains 'S-1-5-32-544') {
        throw 'Standard account required'
    }
    $expected=(Get-Content -LiteralPath (Join-Path $folder 'justice/worker.sid') -Raw).Trim()
    if ($expected -cne $identity.User.Value) { throw 'Unexpected worker account' }
    foreach ($file in 'owner.thumbprint','demiglace-owner-lightsail.dpapi') {
        if (Test-Path -LiteralPath (Join-Path $folder $file)) { throw 'Owner profile refused' }
    }
    if (!(Test-Path -LiteralPath (Join-Path $folder 'justice/worker.thumbprint') -PathType Leaf)) {
        throw 'Dedicated certificate configuration required'
    }
} finally { $identity.Dispose() }
