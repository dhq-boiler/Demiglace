#requires -Version 7.4
using namespace System.Security.Cryptography
[CmdletBinding()]
param([switch]$Install)
$ErrorActionPreference='Stop'
$tool=Join-Path $PSScriptRoot 'Sign-WindowsKit.ps1'
$dist=Join-Path $PSScriptRoot '../artifacts/distribution'
$folder=[IO.Directory]::CreateTempSubdirectory('dg-kit-sign-').FullName
$trust=Join-Path $folder 'signer.der'
$release=Join-Path $folder 'kit.release'
$created=$null
try {
    $created=& $tool -Initialize -PublicKeyFile $trust
    $keyName="Demiglace-Kit-$($created.KeyId)"
    $parameters=@{
        Distribution=$dist
        ReleaseFile=$release
        KeyId=$created.KeyId
        SignerHash=(Get-FileHash -LiteralPath $trust).Hash
        StarterHash=(Get-FileHash -LiteralPath (Join-Path $dist 'Start-Demiglace.exe')).Hash
        ArchiveHash=(Get-FileHash -LiteralPath (Join-Path $dist 'windows-kit.zip')).Hash
    }
    if ($parameters.SignerHash -cne $created.SignerHash) { throw 'Bad public key receipt' }
    $key=[CngKey]::Open($keyName)
    try {
        try { $null=$key.Export([CngKeyBlobFormat]::EccPrivateBlob); throw 'Private export allowed' }
        catch [CryptographicException] { Write-Output 'PASS private export denied' }
    } finally { $key.Dispose() }
    foreach ($field in 'Signer','Starter','Archive') {
        $changed=$parameters.Clone()
        $changed[$field+'Hash']='0'*64
        try { & $tool @changed; throw 'Accepted changed hash' }
        catch { if ($_.Exception.Message -ne "$field mismatch") { throw } }
        if (Test-Path -LiteralPath $release) { throw 'Unexpected manifest' }
    }
    Write-Output 'PASS wrong key pin, starter and archive refused'
    & $tool @parameters
    $before=(Get-FileHash -LiteralPath $release).Hash
    try { & $tool @parameters; throw 'Overwrote signed manifest' }
    catch [IO.IOException] {}
    if ((Get-FileHash -LiteralPath $release).Hash -cne $before) { throw 'Manifest changed' }
    Write-Output 'PASS signed manifest protected from overwrite'
    if ($Install) {
        $process=[Diagnostics.ProcessStartInfo]::new('python')
        $process.UseShellExecute=$false
        $process.WorkingDirectory=Split-Path $PSScriptRoot
        foreach ($arg in '-X','utf8','ops/windows_kit_queue_test.py') { $process.ArgumentList.Add($arg) }
        $process.Environment['DG_KIT_BOOTSTRAP']='1'
        $process.Environment['DG_INSTALL_ONLY']='1'
        $process.Environment['DG_KIT_TRANSPORT']='native'
        $process.Environment['DG_KIT_TRUST']=$trust
        $process.Environment['DG_KIT_RELEASE']=$release
        $child=[Diagnostics.Process]::Start($process)
        try {
            $child.WaitForExit()
            if ($child.ExitCode) { throw 'Signed installation failed' }
        } finally { $child.Dispose() }
    }
} finally {
    if ($created) {
        $cleanup=[CngKey]::Open("Demiglace-Kit-$($created.KeyId)")
        try { $cleanup.Delete() } finally { $cleanup.Dispose() }
        if ([CngKey]::Exists($keyName)) { throw 'Trial key still present' }
        Write-Output 'PASS trial signing key removed'
    }
    foreach ($path in $trust,$release) {
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path }
    }
    [IO.Directory]::Delete($folder)
}
