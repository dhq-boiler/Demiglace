#requires -Version 7.5
param(
    [ValidateSet('Status','Install','Start','Disable')]
    [string]$Action='Status',
    [switch]$AllowNewIssueClassification
)
. "$PSScriptRoot/self-api.ps1"
$rule=Invoke-SelfProject 'tags/triage'
if (!$rule.PSObject.Properties['automatic']) { throw '自動トリアージの配布版を確認してください。' }
$binding=$rule.automatic
$folder=[IO.Path]::GetFullPath((Join-Path $dgFolder "triage/$dgProject"))
$entry=Join-Path $folder 'triage_runner.py'
$shortcut=Join-Path ([Environment]::GetFolderPath('Startup')) "Demiglace Triage $dgProject.lnk"
$arguments='-B -E -s "'+$entry+'"'
$tokenPath=Join-Path $folder 'runner.dpapi'
$configPath=Join-Path $folder 'agent.json'
$files=@('triage_runner.py','triage_request.ps1','justice_env.py')
function Get-TriageProcess {
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine.EndsWith($arguments,[StringComparison]::OrdinalIgnoreCase) }
}
function Disable-TriageRegistration([int]$Revision) {
    Invoke-SelfProject 'tags/triage/automatic' @{action='disable';revision=$Revision;policy=$rule.current.revision} | Out-Null
}
function Get-TriageStatus {
    $current=(Invoke-SelfProject 'tags/triage').automatic
    $local=$null
    if (Test-Path -LiteralPath "$folder/status.json") {
        $local=Get-Content -Raw -LiteralPath "$folder/status.json" | ConvertFrom-Json
    }
    [pscustomobject]@{registered=$current.registered;enabled=$current.enabled;agent=$current.agent
        revision=$current.revision;stopped=$current.stopped;online=$current.online;pending=$current.pending
        processes=@(Get-TriageProcess).Count;startup=(Test-Path -LiteralPath $shortcut)
        local=$(if ($local) { $local.state });last=$(if ($local -and $local.last) { $local.last.state })}
}
if ($Action -eq 'Status') { Get-TriageStatus; return }
$launcher=(New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
$exists=Test-Path -LiteralPath $shortcut
if ($Action -eq 'Disable') {
    if ($binding.registered) { Disable-TriageRegistration $binding.revision }
    if ($exists -and $launcher.Arguments -eq $arguments) { Remove-Item -LiteralPath $shortcut }
    Get-TriageStatus
    return
}
$exe=(Get-Command pythonw.exe -CommandType Application | Select-Object -First 1).Source
if ($exists -and ($launcher.TargetPath -ne $exe -or $launcher.Arguments -ne $arguments -or
                  $launcher.WorkingDirectory -ne $folder)) { throw 'スタートアップに別の設定があります。' }
if (Get-TriageProcess) { throw '既に実行中です。' }
$installed=$false
try {
    if ($Action -eq 'Install') {
        if (!$AllowNewIssueClassification -or !$binding.canEnroll -or $binding.registered -or
            $binding.stopped -or !$rule.current.enabled) { throw '登録の許可または設定を確認してください。' }
        $viewer=(Invoke-SelfProject 'issues?page=0').viewer
        $target="ai:$($viewer):demiglace-triage"
        if ($target -cnotin $rule.current.targets -or $target -cnotin $rule.candidates.key) {
            throw 'トリアージ担当の指定が一致しません。'
        }
        & (Join-Path (Split-Path $exe) 'python.exe') -I -B -c "import sys;sys.path.insert(0,sys.argv[1]);import triage_runner as t;sys.exit(0 if t.signed_in(t.executable()) else 1)" $PSScriptRoot
        if ($LASTEXITCODE -ne 0) { throw 'Codex の ChatGPT ログインを確認してください。' }
        foreach ($path in @((Join-Path $dgFolder 'triage'),$folder)) {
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
        $enrollment=Invoke-SelfProject 'tags/triage/automatic' @{
            action='enroll';revision=$binding.revision;policy=$rule.current.revision;target=$target;consent=$true
        }
        $installed=$true
        if ($enrollment.token -cnotmatch '^dt1\.[0-9A-F]{64}$') { throw '専用キーの形式が一致しません。' }
        ConvertTo-SecureString $enrollment.token -AsPlainText -Force | ConvertFrom-SecureString |
            Set-Content -Encoding ascii -LiteralPath $tokenPath
        @{project=$dgProject;revision=$enrollment.revision;after=$enrollment.after} |
            ConvertTo-Json -Compress | Set-Content -LiteralPath $configPath -Encoding utf8NoBOM
        $enrollment.token=$null
    }
    $active=(Invoke-SelfProject 'tags/triage').automatic
    $config=Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    if (!$active.enabled -or $config.project -ne $dgProject -or $config.revision -ne $active.revision -or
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
        $launcher.Description='Demiglace initial tag classification'
        $launcher.Save()
    }
    $process=Start-Process -FilePath $exe -ArgumentList $arguments -WorkingDirectory $folder -WindowStyle Hidden -PassThru
    if ($process.WaitForExit(2500)) { throw '常駐処理の起動に失敗しました。' }
} catch {
    if ($installed) { Disable-TriageRegistration $enrollment.revision }
    throw
}
Get-TriageStatus
