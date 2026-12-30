#requires -Version 7.5
param(
    [ValidateSet('Status','Install','Start','Disable')]
    [string]$Action='Status',
    [switch]$AllowOptedInDecisions
)
. "$PSScriptRoot/self-api.ps1"
$binding=Invoke-SelfProject 'decision-followups'
if (!$binding.PSObject.Properties['canEnroll']) { throw '後続作業の配布版を確認してください。' }
$folder=[IO.Path]::GetFullPath((Join-Path $dgFolder "followup/$dgProject"))
$entry=Join-Path $folder 'followup_runner.py'
$shortcut=Join-Path ([Environment]::GetFolderPath('Startup')) "Demiglace Followup $dgProject.lnk"
$arguments='-B -E -s "'+$entry+'"'
$tokenPath=Join-Path $folder 'runner.dpapi'
$configPath=Join-Path $folder 'agent.json'
$files=@('followup_runner.py','followup_request.ps1','justice_env.py','triage_runner.py')
function Get-FollowupProcess {
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine.EndsWith($arguments,[StringComparison]::OrdinalIgnoreCase) }
}
function Disable-FollowupRegistration([int]$Revision) {
    Invoke-SelfProject 'decision-followups' @{action='disable';revision=$Revision} | Out-Null
}
function Get-FollowupStatus {
    $current=Invoke-SelfProject 'decision-followups'
    $local=$null
    if (Test-Path -LiteralPath "$folder/status.json") {
        $local=Get-Content -Raw -LiteralPath "$folder/status.json" | ConvertFrom-Json
    }
    [pscustomobject]@{registered=$current.registered;enabled=$current.enabled;agent=$current.agent
        revision=$current.revision;stopped=$current.stopped;online=$current.online;pending=$current.pending
        processes=@(Get-FollowupProcess).Count;startup=(Test-Path -LiteralPath $shortcut)
        local=$(if ($local) { $local.state });last=$(if ($local -and $local.last) { $local.last.state })}
}
if ($Action -eq 'Status') { Get-FollowupStatus; return }
$launcher=(New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
$exists=Test-Path -LiteralPath $shortcut
if ($Action -eq 'Disable') {
    if ($binding.registered) { Disable-FollowupRegistration $binding.revision }
    if ($exists -and $launcher.Arguments -eq $arguments) { Remove-Item -LiteralPath $shortcut }
    Get-FollowupStatus
    return
}
$exe=(Get-Command pythonw.exe -CommandType Application | Select-Object -First 1).Source
if ($exists -and ($launcher.TargetPath -ne $exe -or $launcher.Arguments -ne $arguments -or
                  $launcher.WorkingDirectory -ne $folder)) { throw 'スタートアップに別の設定があります。' }
if (Get-FollowupProcess) { throw '既に実行中です。' }
$installed=$false
try {
    if ($Action -eq 'Install') {
        if (!$AllowOptedInDecisions -or !$binding.canEnroll -or $binding.registered -or
            $binding.stopped) { throw '登録の許可または設定を確認してください。' }
        $target='demiglace-builder'
        & (Join-Path (Split-Path $exe) 'python.exe') -I -B -c "import sys;sys.path.insert(0,sys.argv[1]);import followup_runner as t;sys.exit(0 if t.signed_in(t.executable()) else 1)" $PSScriptRoot
        if ($LASTEXITCODE -ne 0) { throw 'Codex の ChatGPT ログインを確認してください。' }
        foreach ($path in @((Join-Path $dgFolder 'followup'),$folder)) {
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
        $enrollment=Invoke-SelfProject 'decision-followups' @{
            action='enroll';revision=$binding.revision;agent=$target;consent=$true
        }
        $installed=$true
        if ($enrollment.token -cnotmatch '^df1\.[0-9A-F]{64}$') { throw '専用キーの形式が一致しません。' }
        ConvertTo-SecureString $enrollment.token -AsPlainText -Force | ConvertFrom-SecureString |
            Set-Content -Encoding ascii -LiteralPath $tokenPath
        @{project=$dgProject;revision=$enrollment.revision} |
            ConvertTo-Json -Compress | Set-Content -LiteralPath $configPath -Encoding utf8NoBOM
        $enrollment.token=$null
    }
    $active=Invoke-SelfProject 'decision-followups'
    $config=Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    if (!$active.enabled -or $config.project -ne $dgProject -or $config.revision -ne $active.revision -or
        !(Test-Path -LiteralPath $tokenPath -PathType Leaf)) { throw '専用キーと登録の対応を確認してください。' }
    foreach ($file in $files) {
        if ((Get-FileHash -LiteralPath (Join-Path $folder $file)).Hash -ne (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot $file)).Hash) {
            throw '常駐処理の配布内容が一致しません。'
        }
    }
    if ($Action -eq 'Install' -and (Test-Path -LiteralPath "$folder/pending.json")) { Remove-Item -LiteralPath "$folder/pending.json" }
    if (!$exists) {
        $launcher.TargetPath=$exe
        $launcher.Arguments=$arguments
        $launcher.WorkingDirectory=$folder
        $launcher.Description='Demiglace individual decision follow-ups'
        $launcher.Save()
    }
    $process=Start-Process -FilePath $exe -ArgumentList $arguments -WorkingDirectory $folder -WindowStyle Hidden -PassThru
    if ($process.WaitForExit(2500)) { throw '常駐処理の起動に失敗しました。' }
} catch {
    if ($installed) {
        Disable-FollowupRegistration $enrollment.revision
        if (!$exists -and (Test-Path -LiteralPath $shortcut)) { Remove-Item -LiteralPath $shortcut }
    }
    throw
}
Get-FollowupStatus
