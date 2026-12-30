#requires -Version 7.5
param(
    [ValidateSet('Status','Install','Start','Disable')]
    [string]$Action='Status',
    [switch]$AllowNewPublicIssueTranslation
)
. "$PSScriptRoot/self-api.ps1"
$route='guest/locales/en/automatic'
$binding=Invoke-SelfProject $route
$folder=[IO.Path]::GetFullPath((Join-Path $dgFolder "translation/$dgProject"))
$entry=Join-Path $folder 'public_translation_runner.py'
$shortcut=Join-Path ([Environment]::GetFolderPath('Startup')) "Demiglace Translation $dgProject.lnk"
$arguments='-B -E -s "'+$entry+'"'
$tokenPath=Join-Path $folder 'runner.dpapi'
$configPath=Join-Path $folder 'agent.json'
$files=@('public_translation_runner.py','public_translation_request.ps1','translation_agent.py','justice_env.py')
function Get-TranslationProcess {
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine.EndsWith($arguments,[StringComparison]::OrdinalIgnoreCase) }
}
function Disable-TranslationRegistration([int]$Revision) {
    Invoke-SelfProject $route @{action='disable';revision=$Revision} | Out-Null
}
function Get-TranslationStatus($Current) {
    $local=$null
    if (Test-Path -LiteralPath "$folder/status.json") {
        $local=Get-Content -Raw -LiteralPath "$folder/status.json" | ConvertFrom-Json
    }
    [pscustomobject]@{registered=$Current.registered;enabled=$Current.enabled;agent=$Current.agent
        revision=$Current.revision;after=$Current.after;stopped=$Current.stopped;online=$Current.online
        pending=$Current.pending;overflow=$Current.overflow;recent=@($Current.jobs).Count
        processes=@(Get-TranslationProcess).Count;startup=(Test-Path -LiteralPath $shortcut)
        local=$(if ($local) { $local.state });last=$(if ($local -and $local.last) { $local.last.state })}
}
if ($Action -eq 'Status') { Get-TranslationStatus $binding; return }
$launcher=(New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
$exists=Test-Path -LiteralPath $shortcut
if ($Action -eq 'Disable') {
    if ($binding.registered) { Disable-TranslationRegistration $binding.revision }
    if ($exists -and $launcher.Arguments -eq $arguments -and $launcher.WorkingDirectory -eq $folder) {
        Remove-Item -LiteralPath $shortcut
    }
    Get-TranslationStatus (Invoke-SelfProject $route)
    return
}
$exe=(Get-Command pythonw.exe -CommandType Application | Select-Object -First 1).Source
if ($exists -and ($launcher.TargetPath -ne $exe -or $launcher.Arguments -ne $arguments -or
                  $launcher.WorkingDirectory -ne $folder)) { throw 'スタートアップに別の設定があります。' }
if (Get-TranslationProcess) { throw '既に実行中です。' }
$installed=$false
$created=$false
try {
    if ($Action -eq 'Install') {
        if (!$AllowNewPublicIssueTranslation -or !$binding.canEnroll -or $binding.registered -or $binding.stopped) {
            throw '登録の許可とプロジェクトの公開設定を確認してください。'
        }
        $locale=Invoke-SelfProject 'guest/locales/en'
        $viewer=(Invoke-SelfProject 'issues?page=0').viewer
        if ($locale.agent.owner -ne $viewer -or $locale.agent.name -cne 'demiglace-translator' -or
            $locale.automatic.revision -ne $binding.revision) { throw '翻訳担当の指定が一致しません。' }
        & (Join-Path (Split-Path $exe) 'python.exe') -I -B -c "import sys;sys.path.insert(0,sys.argv[1]);import public_translation_runner as t;sys.exit(0 if t.signed_in(t.executable()) else 1)" $PSScriptRoot
        if ($LASTEXITCODE -ne 0) { throw 'Codex の ChatGPT ログインを確認してください。' }
        foreach ($path in @((Join-Path $dgFolder 'translation'),$folder)) {
            $dir=[IO.Directory]::CreateDirectory($path)
            if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw '作業フォルダーがリンクです。' }
        }
        if ((Get-ChildItem -Force -LiteralPath $folder | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }) -or
            ((Test-Path -LiteralPath $configPath) -and (Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json).project -ne $dgProject)) {
            throw '作業フォルダーの構成を確認してください。'
        }
        $acl=Get-Acl -LiteralPath $folder
        $acl.SetAccessRuleProtection($true,$false)
        $identity=[Security.Principal.WindowsIdentity]::GetCurrent().User
        $acl.SetAccessRule([Security.AccessControl.FileSystemAccessRule]::new($identity,'FullControl','ContainerInherit,ObjectInherit','None','Allow'))
        Set-Acl -LiteralPath $folder -AclObject $acl
        foreach ($file in $files) {
            Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination (Join-Path $folder $file) -Force
        }
        $enrollment=Invoke-SelfProject $route @{
            action='enroll';revision=$binding.revision;book=$locale.revision;agent=$locale.agent;consent=$true
        }
        $installed=$true
        if ($enrollment.token -cnotmatch '^dl1\.[0-9A-F]{64}$') { throw '専用キーの形式が一致しません。' }
        ConvertTo-SecureString $enrollment.token -AsPlainText -Force | ConvertFrom-SecureString |
            Set-Content -Encoding ascii -LiteralPath $tokenPath
        @{project=$dgProject;language='en';revision=$enrollment.revision;after=$enrollment.after} |
            ConvertTo-Json -Compress | Set-Content -LiteralPath $configPath -Encoding utf8NoBOM
        $enrollment.token=$null
    }
    $active=Invoke-SelfProject $route
    $config=Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    if (!$active.enabled -or $config.project -ne $dgProject -or $config.language -cne 'en' -or
        $config.revision -ne $active.revision -or $config.after -ne $active.after -or
        !(Test-Path -LiteralPath $tokenPath -PathType Leaf)) { throw '専用キーと登録の対応を確認してください。' }
    foreach ($file in $files) {
        if ((Get-FileHash -LiteralPath (Join-Path $folder $file)).Hash -ne (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot $file)).Hash) {
            throw '常駐処理の配布内容が一致しません。'
        }
    }
    if (!$exists) {
        $launcher.TargetPath=$exe
        $launcher.Arguments=$arguments
        $launcher.WorkingDirectory=$folder
        $launcher.Description='Demiglace translation of newly public issues'
        $launcher.Save()
        $created=$true
    }
    $process=Start-Process -FilePath $exe -ArgumentList $arguments -WorkingDirectory $folder -WindowStyle Hidden -PassThru
    if ($process.WaitForExit(2500)) { throw '常駐処理の起動に失敗しました。' }
} catch {
    if ($installed) { Disable-TranslationRegistration $enrollment.revision }
    if ($created) { Remove-Item -LiteralPath $shortcut }
    throw
}
Get-TranslationStatus (Invoke-SelfProject $route)
