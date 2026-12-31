#requires -Version 7.5
param([Parameter(Mandatory)][string] $Directory, [Parameter(Mandatory)][guid] $Attempt,
      [Parameter(Mandatory)][ValidateSet('Original','Fixed')][string] $Variant)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$path = Join-Path $Directory 'Fixture.dll'
if ((Get-FileHash -LiteralPath $path).Hash -ne '7d5a210e34d40b948ee30e0921bf41e0761dafef0795b89bbc8a095e261b59a1' -or
    (Get-FileHash -LiteralPath (Join-Path $Directory 'Fixture.pdb')).Hash -ne 'ef28b38450b9920ae787adeef03096665e8f35820397578053f541ebbffdbf03') {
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
