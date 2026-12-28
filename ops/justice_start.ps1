param([switch]$Dedicated,[guid]$Project)
# Run only after the isolated suite, dedicated key and project binding have been provisioned.
$ErrorActionPreference = 'Stop'
$base = Join-Path $env:LOCALAPPDATA 'Demiglace\justice'
$folder = $base
$label = 'Demiglace Justice'
$files = @('suite\ops\verify.py','pull_combination.py')
if ($PSBoundParameters.ContainsKey('Project')) {
    if ($Project -eq [guid]::Empty -or $Project -eq '54b779ea-27e8-411b-bd8a-d13e743e1b62') { throw 'Invalid product project' }
    $folder = Join-Path $base "projects/$Project"
    $label += " $Project"
    $files = @('postwp_media.py','suite\source.zip')
    if ((Get-Content -LiteralPath "$folder/suite.json" -Raw | ConvertFrom-Json).project -cne "$Project") { throw 'Wrong suite' }
}
$entry = Join-Path $folder 'justice_runner.py'
foreach ($name in $files + @('justice_runner.py','justice_request.ps1','justice_ai.py','justice_env.py','justice_identity.ps1','runner.dpapi','suite.json')) {
    if (!(Test-Path -LiteralPath (Join-Path $folder $name) -PathType Leaf)) { throw "Missing $name" }
}
$exe = (Get-Command pythonw.exe -CommandType Application | Select-Object -First 1).Source
$shortcut = Join-Path ([Environment]::GetFolderPath('Startup')) "$label.lnk"
$launcher = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
$argsText = '-B -E -s "' + $entry + '"'
if ($Project) { $argsText += " --project $Project" }
if ($Dedicated -or (Test-Path -LiteralPath (Join-Path $base 'worker.sid')) -or
    (Test-Path -LiteralPath (Join-Path $base 'worker.thumbprint'))) {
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

