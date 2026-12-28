param([switch]$PassThru)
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
    foreach ($file in 'owner.thumbprint','demiglace-owner-lightsail.dpapi','demiglace-owner.dpapi') {
        if (Test-Path -LiteralPath (Join-Path $folder $file)) { throw 'Owner profile refused' }
    }
    $thumb=(Get-Content -LiteralPath (Join-Path $folder 'justice/worker.thumbprint') -Raw).Trim()
    if ($thumb -cnotmatch '^[0-9A-Fa-f]{40}$') { throw 'Invalid certificate thumbprint' }
    $cert=Get-Item -LiteralPath "Cert:\CurrentUser\My\$thumb"
    $now=[DateTime]::UtcNow
    if ($cert -isnot [Security.Cryptography.X509Certificates.X509Certificate2] -or
        $cert.Thumbprint -ne $thumb -or !$cert.HasPrivateKey -or
        $now -lt $cert.NotBefore.ToUniversalTime() -or $now -ge $cert.NotAfter.ToUniversalTime()) {
        throw 'Dedicated certificate unavailable or outside validity period'
    }
    $eku=@($cert.Extensions | Where-Object { $_ -is [Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension] })
    $ca=@($cert.Extensions | Where-Object { $_ -is [Security.Cryptography.X509Certificates.X509BasicConstraintsExtension] -and $_.CertificateAuthority })
    if ($ca.Count -or $eku.Count -ne 1 -or $eku[0].EnhancedKeyUsages.Value -notcontains '1.3.6.1.5.5.7.3.2') {
        throw 'Dedicated client authentication certificate required'
    }
    if ($PassThru) { $cert }
} finally { $identity.Dispose() }
