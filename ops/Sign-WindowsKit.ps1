#requires -Version 7.4
using namespace System.Security.Cryptography
[CmdletBinding(DefaultParameterSetName='Sign')]
param(
    [Parameter(Mandatory,ParameterSetName='Initialize')][switch]$Initialize,
    [Parameter(Mandatory,ParameterSetName='Initialize')][string]$PublicKeyFile,
    [Parameter(Mandatory,ParameterSetName='Sign')][guid]$KeyId,
    [Parameter(Mandatory,ParameterSetName='Sign')][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$SignerHash,
    [Parameter(Mandatory,ParameterSetName='Sign')][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$StarterHash,
    [Parameter(Mandatory,ParameterSetName='Sign')][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$ArchiveHash,
    [Parameter(Mandatory,ParameterSetName='Sign')][string]$Distribution,
    [Parameter(Mandatory,ParameterSetName='Sign')][string]$ReleaseFile
)
$ErrorActionPreference='Stop'
function Write-NewKitFile([string]$Path,[byte[]]$Content) {
    $absolute=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
    $stream=[IO.File]::Open($absolute,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try { $stream.Write($Content,0,$Content.Length); $stream.Flush($true) }
    finally { $stream.Dispose() }
}

$provider=[CngProvider]::MicrosoftSoftwareKeyStorageProvider
if ($Initialize) {
    $KeyId=[guid]::NewGuid()
    $options=[CngKeyCreationParameters]::new()
    $options.Provider=$provider
    $options.KeyUsage=[CngKeyUsages]::Signing
    $options.ExportPolicy=[CngExportPolicies]::None
    $key=[CngKey]::Create([CngAlgorithm]::ECDsaP256,"Demiglace-Kit-$KeyId",$options)
} else {
    $key=[CngKey]::Open("Demiglace-Kit-$KeyId",$provider)
}
$keep=$false
try {
    if ($key.ExportPolicy -ne [CngExportPolicies]::None -or $key.Algorithm -ne [CngAlgorithm]::ECDsaP256 -or
        $key.KeyUsage -ne [CngKeyUsages]::Signing) { throw 'Unexpected signing key policy' }
    $signer=[ECDsaCng]::new($key)
    try {
        $public=$signer.ExportSubjectPublicKeyInfo()
        $pin=[Convert]::ToHexString([SHA256]::HashData($public))
        if ($Initialize) {
            Write-NewKitFile $PublicKeyFile $public
            $keep=$true
            return [pscustomobject]@{KeyId=$KeyId; SignerHash=$pin}
        }
        if ($pin -ne $SignerHash) { throw 'Signer mismatch' }
        $starter=(Get-FileHash -LiteralPath (Join-Path $Distribution 'Start-Demiglace.exe') -Algorithm SHA256).Hash
        if ($starter -ne $StarterHash) { throw 'Starter mismatch' }
        $archive=(Get-FileHash -LiteralPath (Join-Path $Distribution 'windows-kit.zip') -Algorithm SHA256).Hash
        if ($archive -ne $ArchiveHash) { throw 'Archive mismatch' }
        [byte[]]$record=[Text.Encoding]::ASCII.GetBytes('Demiglace.WindowsKit.x64.v1') + 0 +
            [Convert]::FromHexString($starter) + [Convert]::FromHexString($archive)
        $signature=$signer.SignData($record,[HashAlgorithmName]::SHA256,[DSASignatureFormat]::IeeeP1363FixedFieldConcatenation)
        Write-NewKitFile $ReleaseFile ($record + $signature)
    } finally { $signer.Dispose() }
} finally {
    if ($Initialize -and !$keep) { $key.Delete() }
    $key.Dispose()
}
