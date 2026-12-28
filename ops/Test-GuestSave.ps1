#requires -Version 7.5
param([Parameter(Mandatory)][string] $Directory, [Parameter(Mandatory)][guid] $Attempt,
      [Parameter(Mandatory)][ValidateSet('Original','Fixed')][string] $Variant)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$path = Join-Path $Directory 'Fixture.dll'
if ((Get-FileHash -LiteralPath $path).Hash -ne '1d19cf760819c3c9ef29b4d0191f9469f4524b37c81affa64ed4887871b2308d' -or
    (Get-FileHash -LiteralPath (Join-Path $Directory 'Fixture.pdb')).Hash -ne 'f93660b6e5c394553946bf17725f39a1220b263d679a6925f75d29a36ea9c9e5') {
    throw 'Unapproved synthetic fixture'
}
$assembly = [Reflection.Assembly]::LoadFrom($path)
$save = $assembly.GetType("$Variant.Draft").GetMethod('Save')
if ($Variant -ceq 'Fixed') {
    if ($save.Invoke($null,@('')) -cne '無題') { throw 'Unexpected saved title' }
    return
}
$failure = $null
try {
    $null = $save.Invoke($null,@(''))
} catch {
    $failure = $_.Exception.GetBaseException()
}
if ($failure -isnot [InvalidOperationException]) { throw 'Expected an empty-title exception' }
$assembly.GetType('Demiglace.Replay.SaveObservation').GetMethod('Record').Invoke($null,@($Attempt,$failure))
