param([switch]$Dedicated)
# Run only after the isolated suite, dedicated key and project binding have been provisioned.
$ErrorActionPreference = 'Stop'
$folder = Join-Path $env:LOCALAPPDATA 'Demiglace\justice'
$entry = Join-Path $folder 'justice_runner.py'
foreach ($name in 'justice_runner.py','pull_combination.py','justice_request.ps1','justice_ai.py','justice_env.py','justice_identity.ps1','runner.dpapi','suite.json','suite\ops\verify.py') {
    if (!(Test-Path -LiteralPath (Join-Path $folder $name) -PathType Leaf)) { throw "Missing $name" }
}
$exe = (Get-Command pythonw.exe -CommandType Application | Select-Object -First 1).Source
$shortcut = Join-Path ([Environment]::GetFolderPath('Startup')) 'Demiglace Justice.lnk'
$launcher = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
$argsText = '-B -E -s "' + $entry + '"'
if ($Dedicated -or (Test-Path -LiteralPath (Join-Path $folder 'worker.sid')) -or
    (Test-Path -LiteralPath (Join-Path $folder 'worker.thumbprint'))) {
    & (Join-Path $folder 'justice_identity.ps1')
    $argsText += ' --dedicated'
}
if (Test-Path -LiteralPath $shortcut) {
    if ($launcher.TargetPath -ne $exe -or $launcher.Arguments -ne $argsText) { throw 'Unexpected startup entry' }
} else {
    $launcher.TargetPath=$exe
    $launcher.Arguments=$argsText
    $launcher.WorkingDirectory=$folder
    $launcher.Description='Demiglace independent review runner'
    $launcher.Save()
}
$process=Start-Process -FilePath $exe -ArgumentList $argsText -WorkingDirectory $folder -WindowStyle Hidden -PassThru
"Started PID $($process.Id)"

