#requires -Version 5.1
[CmdletBinding()]
param([switch]$HostOnly)
$ErrorActionPreference='Stop'
$expected='@DIGEST@'
if (![Environment]::Is64BitProcess) { throw 'Use x64 PowerShell' }
$identity=[Security.Principal.WindowsIdentity]::GetCurrent()
$principal=[Security.Principal.WindowsPrincipal]::new($identity)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run preflight without elevation'
}
$session=[Diagnostics.Process]::GetCurrentProcess().SessionId
if ($session -le 0) { throw 'Run preflight on the interactive desktop' }
if (!('Demiglace.DesktopProbe' -as [type])) {
    Add-Type -TypeDefinition @'
@DESKTOP@
'@
}
$guard=[Demiglace.ReplayDesktop]::new()
$guard.Check()
@READ_RIGHTS@
@HOST_CHECK@
$guard.Check()
$check=Get-DemiglaceHostCheck $standard $folder $allow $deny
# Desktop session numbers can be reused after sign-out. Do not export raw SIDs.
$rawLogon=& "$env:SystemRoot\System32\whoami.exe" /logonid
$logons=[regex]::Matches(($rawLogon -join ' '),'\bS-1-5-5-[0-9]+-[0-9]+\b')
if ($LASTEXITCODE -ne 0 -or $logons.Count -ne 1) { throw 'Cannot identify logon session' }
$sha=[Security.Cryptography.SHA256]::Create()
try {
    $binding=$expected+'|'+$identity.User.Value+'|'+$logons[0].Value
    $bytes=$sha.ComputeHash([Text.Encoding]::ASCII.GetBytes($binding))
    $logonBinding=[BitConverter]::ToString($bytes).Replace('-','').ToLowerInvariant()
} finally { $sha.Dispose() }
$space='unknown'
$replay='unknown'
$archiveBytes=@ARCHIVE_BYTES@
$expandedBytes=@EXPANDED_BYTES@
try {
    $dest=[IO.DriveInfo]::new([IO.Path]::GetPathRoot($PSScriptRoot))
    $tempDrive=[IO.DriveInfo]::new([IO.Path]::GetPathRoot([IO.Path]::GetTempPath()))
    $space=Get-DemiglaceKitSpace $archiveBytes $expandedBytes $dest.AvailableFreeSpace $tempDrive.AvailableFreeSpace ($dest.Name -eq $tempDrive.Name) $HostOnly.IsPresent
    if ($space -eq 'sufficient') {
        $scratch=[IO.Path]::GetTempPath()
        foreach ($path in @($env:TMPDIR,$env:TEMP,$env:TMP)) {
            if ($path) {
                if ($path -notmatch '^[A-Za-z]:\\' -or ![IO.Directory]::Exists($path)) { throw 'Unknown scratch path' }
                $scratch=$path
                break
            }
        }
        $volumes=@($dest,[IO.DriveInfo]::new([IO.Path]::GetPathRoot($scratch)),
            [IO.DriveInfo]::new('C:\'),[IO.DriveInfo]::new([IO.Path]::GetPathRoot($env:LOCALAPPDATA)))
        $replay=Get-DemiglaceReplaySpace $archiveBytes $expandedBytes $volumes.Name $volumes.AvailableFreeSpace $HostOnly.IsPresent
    }
} catch { $space='unknown' }
$report=[ordered]@{
    KitSpace=$space
    ReplaySpace=$replay
    LogonBinding=$logonBinding
    WindowsUser=$identity.Name.Split('\')[-1]
    Session=$session
    Kit=$expected.Substring(0,12)
    DesktopOwner=$true
    StandardUser=$standard
    HostCheck=$check
    RootAddFile=$folder
    BatchAllow=$allow
    BatchDeny=$deny
    KitChecked=$false
    Ready=$false
    Missing=$null
    RegistrationAttempted=$false
}
if ($HostOnly -or $space -ne 'sufficient' -or $replay -ne 'sufficient') {
    return [pscustomobject]$report
}
$file=Join-Path $PSScriptRoot ('session-lab-'+$expected.Substring(0,12)+'.zip')
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.IO.Compression
$stream=[IO.File]::OpenRead($file)
$root=$null
try {
    $actual=(Get-FileHash -InputStream $stream -Algorithm SHA256).Hash
    if ($actual -ine $expected) { throw 'Archive digest mismatch' }
    $stream.Position=0
    $root=(New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ('dg-probe-'+[guid]::NewGuid().ToString('N')))).FullName
    # Extract the verified handle even if the source directory changes.
    $zip=[IO.Compression.ZipArchive]::new($stream,[IO.Compression.ZipArchiveMode]::Read,$true)
    try { [IO.Compression.ZipFileExtensions]::ExtractToDirectory($zip,$root) }
    finally { $zip.Dispose() }
    $result=& (Join-Path $root 'ops\aws_session_portable.ps1') | ConvertFrom-Json
    $guard.Check()
    if (!$result.DesktopOwner -or $result.RegistrationAttempted -ne $false -or
        $result.StandardUser -ne $standard) {
        throw 'Invalid preflight result'
    }
    $report.KitChecked=$true
    $report.Ready=$result.Ready
    $report.Missing=$result.Missing
    [pscustomobject]$report
} finally {
    $stream.Dispose()
    if ($root) { [IO.Directory]::Delete($root,$true) }
}
