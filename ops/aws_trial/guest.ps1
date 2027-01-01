#requires -Version 5.1
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$attempt = '@ATTEMPT@'
$deadline = [long]'@DEADLINE@'
$base = 'https://@BUCKET@.s3.ap-northeast-1.amazonaws.com/'
$digest = '@DIGEST@'
if ($attempt -cnotmatch '^[0-9a-f]{32}$' -or $digest -cnotmatch '^[0-9a-f]{64}$' -or
    $base -cnotmatch '^https://dg50-[a-f0-9]{32}\.s3\.ap-northeast-1\.amazonaws\.com/$' -or
    ![Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) { exit 1 }
$root = Join-Path $env:ProgramFiles "DG50-$attempt"
$out = Join-Path $root 'result'
$task = "DG50-$attempt"
$name = 'DG50' + $attempt.Substring(0,10)
$login = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
$stage = 'identity'
$report = @{attempt=$attempt;ok=$false}
$diagnostic = $null
$wc = [Net.WebClient]::new()
$wc.Proxy = $null

function Find-GuestProcess($observation, $image, $session, $started) {
    $found = $null
    try {
        foreach ($p in [Diagnostics.Process]::GetProcessesByName('Guest')) {
            try {
                if ($p.SessionId -ne $session) { continue }
                # Pin the process before comparing its path and start time. A PID can be reused.
                $null = $p.SafeHandle
                if ($p.StartTime -lt $started -or $p.MainModule.FileName -ine $image) { continue }
                if ($found) {
                    $found.Dispose()
                    $found = $null
                    $observation.process = 'ambiguous'
                } elseif ($observation.process -ne 'ambiguous') { $found = $p }
            } catch {
                if ($observation.process -ne 'ambiguous') { $observation.process = 'unavailable' }
            } finally {
                if ($p -ne $found) { $p.Dispose() }
            }
        }
    } catch { $observation.process = 'unavailable' }
    if ($found) { $observation.process = 'seen' }
    return $found
}

function Read-GuestSession($owner, $session) {
    try {
        $shell = @(Get-Process -Name explorer -IncludeUserName -ErrorAction Stop |
            Where-Object { $_.SessionId -gt 0 -and $_.UserName -ieq $owner })
        if (!$shell.Count) { return 'absent' }
        if ($shell.Count -ne 1) { return 'unknown' }
        if ($shell[0].SessionId -eq $session) { return 'same' }
        return 'different'
    } catch {
        if ($_.FullyQualifiedErrorId -like 'NoProcessFoundForGivenName,*') { return 'absent' }
        return 'unknown'
    }
}

function Read-StopReason($task, $started, $image) {
    $log = 'Microsoft-Windows-TaskScheduler/Operational'
    $reason = @{103='start-failed';203='action-failed';327='battery';328='idle';329='limit';330='request'}
    try {
        if (!(Get-WinEvent -ListLog $log).IsEnabled) { return 'unavailable' }
        $time = $started.ToUniversalTime().ToString('o')
        $query = "*[System[TimeCreated[@SystemTime>='$time']] and EventData[Data[@Name='TaskName']='\$task']]"
        $events = @(Get-WinEvent -LogName $log -FilterXPath $query -MaxEvents 33 -ErrorAction Stop)
        if ($events.Count -gt 32) { return 'unmatched' }
        $instance = $null
        $startSeen = $false
        $result = 'none'
        foreach ($event in $events) {
            $n = $event.Id
            if ($n -notin 100,110,111 -and !$reason.ContainsKey($n)) { continue }
            $data = @{}
            foreach ($d in ([xml]$event.ToXml()).Event.EventData.Data) {
                $data[$d.GetAttribute('Name')] = $d.InnerText
            }
            $key = if ($n -in 100,103,110,111) { 'InstanceId' } else { 'TaskInstanceId' }
            $id = [guid]$data[$key]
            if ($id -eq [guid]::Empty -or ($instance -and $id -ne $instance) -or
                $data.TaskName -ine "\$task" -or ($n -eq 203 -and $data.ActionName -ine $image)) { return 'unmatched' }
            $instance = $id
            if ($n -in 100,110) { $startSeen = $true }
            elseif ($n -eq 111) {
                # Event 111 alone does not identify a time limit or the party requesting a stop.
                if ($result -eq 'none') { $result = 'terminated' }
            } elseif ($result -in 'none','terminated',$reason[$n]) { $result = $reason[$n] }
            else { return 'unmatched' }
        }
        if (!$startSeen -and $result -ne 'none') { return 'unmatched' }
        return $result
    } catch {
        if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound,*') { return 'none' }
        return 'unavailable'
    }
}

function Get-ReadyBucket($milliseconds) {
    if ($milliseconds -le 5000) { return 'early' }
    if ($milliseconds -lt 55000) { return 'middle' }
    if ($milliseconds -lt 66000) { return 'near' }
    return 'late'
}

function Check-Time {
    if ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -ge $deadline-330) { throw 'cutoff' }
}
function Clear-TrialLogin {
    if ((Get-ItemProperty -LiteralPath $login -Name DefaultUserName -ErrorAction SilentlyContinue).DefaultUserName -ceq $name) {
        Set-ItemProperty -LiteralPath $login -Name AutoAdminLogon -Value '0'
        foreach ($key in 'DefaultPassword','AutoLogonCount','DefaultUserName','DefaultDomainName') {
            Remove-ItemProperty -LiteralPath $login -Name $key -ErrorAction SilentlyContinue
        }
        if ((Get-Item -LiteralPath $login).GetValueNames() -contains 'DefaultPassword') { throw 'cleanup' }
    }
}
function Read-Result([string]$leaf, [int]$max) {
    $file = Get-Item -LiteralPath (Join-Path $out $leaf) -Force
    if ($file.Length -lt 1 -or $file.Length -gt $max -or
        ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'shape' }
    # The checkpoint writer may still be open at timeout. Read only its flushed prefix.
    $share = if ($leaf -ceq 'progress.bin') { 'ReadWrite' } else { 'Read' }
    $stream = [IO.File]::Open($file.FullName,'Open','Read',$share)
    try {
        $bytes = [IO.BinaryReader]::new($stream).ReadBytes($file.Length+1)
        if ($bytes.Length -ne $file.Length) { throw 'changed' }
        return ,$bytes
    } finally { $stream.Dispose() }
}
function Read-Checkpoint {
    try {
        if ((Get-Item -LiteralPath $out).Attributes -band [IO.FileAttributes]::ReparsePoint) { return 'invalid' }
        if (!(Test-Path -LiteralPath "$out\progress.bin")) { return 'unknown' }
        $s = [Text.Encoding]::ASCII.GetString((Read-Result 'progress.bin' 37))
        if ($s.Length -le 32 -or !$s.StartsWith($attempt,[StringComparison]::Ordinal) -or
            !($attempt+'ERSVF').StartsWith($s,[StringComparison]::Ordinal)) { return 'invalid' }
        return @('entry','rendered','save-requested','exception','receipt')[$s.Length-33]
    } catch { return 'invalid' }
}

try {
    Check-Time
    if ([Diagnostics.Process]::GetCurrentProcess().SessionId -ne 0 -or
        ![Security.Principal.WindowsIdentity]::GetCurrent().IsSystem -or
        ![Environment]::Is64BitProcess) { throw 'context' }
    $wc.Headers.Add('X-aws-ec2-metadata-token-ttl-seconds','60')
    $token = $wc.UploadString('http://169.254.169.254/latest/api/token','PUT','')
    $wc.Headers.Clear()
    $wc.Headers.Add('X-aws-ec2-metadata-token',$token)
    $id = $wc.DownloadString('http://169.254.169.254/latest/dynamic/instance-identity/document') | ConvertFrom-Json
    $wc.Headers.Clear()
    if ($id.region -cne 'ap-northeast-1' -or $id.imageId -cne '@AMI@' -or
        $id.instanceType -cne 't3.medium' -or $id.privateIp -ne '@ADDRESS@') { throw 'identity' }
    $bound = $true
    $report.instance = $id.instanceId
    $report.kit = $digest
    $stamp = Join-Path $root 'reboot'
    if (!(Test-Path -LiteralPath $root)) {
        $stage = 'download'
        New-Item -ItemType Directory -Path $root | Out-Null
        $archive = Join-Path $root 'kit.zip'
        $wc.DownloadFile($base+'kit.zip',$archive)
        $stage = 'digest'
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ine $digest) { throw 'kit' }
        $stage = 'expand'
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($archive,(Join-Path $root 'app'))
        New-Item -ItemType Directory -Path $out | Out-Null
        $stage = 'account'
        if (Get-LocalUser -Name $name -ErrorAction SilentlyContinue) { throw 'reuse' }
        $old = Get-Item -LiteralPath $login
        if ($old.GetValue('AutoAdminLogon') -eq '1' -or $old.GetValueNames() -contains 'DefaultPassword') { throw 'configured' }
        $random = New-Object byte[] 36
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($random) } finally { $rng.Dispose() }
        $initial = 'Aa!1' + [Convert]::ToBase64String($random)
        $secure = ConvertTo-SecureString $initial -AsPlainText -Force
        $local = New-LocalUser -Name $name -Password $secure -AccountExpires (Get-Date).AddMinutes(45)
        $users = Get-LocalGroup -SID 'S-1-5-32-545'
        if (!((Get-LocalGroupMember -Group $users).SID -contains $local.SID)) {
            Add-LocalGroupMember -Group $users -Member $local
        }
        $acl = Get-Acl -LiteralPath $out
        $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($local.SID,'Modify','ContainerInherit,ObjectInherit','None','Allow'))
        Set-Acl -LiteralPath $out -AclObject $acl
        Check-Time
        $stage = 'reboot'
        [IO.File]::WriteAllText($stamp, $local.SID.Value)
        New-ItemProperty -Path $login -Name DefaultUserName -PropertyType String -Value $name -Force | Out-Null
        New-ItemProperty -Path $login -Name DefaultDomainName -PropertyType String -Value $env:COMPUTERNAME -Force | Out-Null
        New-ItemProperty -Path $login -Name DefaultPassword -PropertyType String -Value $initial -Force | Out-Null
        New-ItemProperty -Path $login -Name AutoLogonCount -PropertyType DWord -Value 1 -Force | Out-Null
        New-ItemProperty -Path $login -Name AutoAdminLogon -PropertyType String -Value '1' -Force | Out-Null
        # EC2Launch v2 resumes the same initialization after this one reboot.
        exit 3010
    }
    $stage = 'desktop'
    $local = Get-LocalUser -Name $name
    if (!(Test-Path -LiteralPath $stamp) -or [IO.File]::ReadAllText($stamp) -cne $local.SID.Value) { throw 'phase' }
    Remove-Item -LiteralPath $stamp
    $limit = (Get-Date).AddMinutes(4)
    do {
        Check-Time
        Start-Sleep -Seconds 3
        $desk = @(Get-Process -Name explorer -IncludeUserName -ErrorAction SilentlyContinue |
            Where-Object { $_.SessionId -gt 0 -and $_.UserName -ieq "$env:COMPUTERNAME\$name" })
    } until ($desk.Count -eq 1 -or (Get-Date) -ge $limit)
    Clear-TrialLogin
    if ($desk.Count -ne 1 -or ((Get-LocalGroupMember -SID 'S-1-5-32-544').SID -contains $local.SID)) { throw 'user' }
    $stage = 'task-setup'
    if (Test-Path -LiteralPath "$out\progress.bin") { throw 'reuse' }
    $act = New-ScheduledTaskAction -Execute (Join-Path $root 'app\Guest.exe') -WorkingDirectory $out -Argument $attempt
    $principal = New-ScheduledTaskPrincipal -UserId $local.SID.Value -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
    $stage = 'task-register'
    Register-ScheduledTask -TaskName $task -Action $act -Principal $principal -Settings $settings | Out-Null
    $stage = 'task-check'
    $confirmed = Get-ScheduledTask -TaskName $task
    if ($confirmed.Principal.RunLevel -ne 'Limited' -or $confirmed.Principal.LogonType -ne 'Interactive') { throw 'principal' }
    $user = $confirmed.Principal.UserId
    if ($user -ieq $name -or $user -ieq "$env:COMPUTERNAME\$name") {
        $user = [Security.Principal.NTAccount]::new($user).Translate([Security.Principal.SecurityIdentifier]).Value
    }
    if ($user -ine $local.SID.Value) { throw 'principal' }
    if (@($confirmed.Actions).Count -ne 1 -or $confirmed.Actions[0].Arguments -cne $attempt -or
        $confirmed.Actions[0].Execute -ine $act.Execute -or $confirmed.Actions[0].WorkingDirectory -ine $out) { throw 'action' }
    $stage = 'task-start'
    $started = Get-Date
    $since = $started.AddSeconds(-2)
    $timer = [Diagnostics.Stopwatch]::StartNew()
    Start-ScheduledTask -TaskName $task
    $stage = 'task-observe'
    $o = @{running=$false;recent=$false;firstReady='none';process='unseen';session='unknown';reason='unavailable'}
    $diagnostic = @{taskObserved=$false;checkpoint='unknown';observation=$o}
    $target = $null
    $session = $desk[0].SessionId
    try {
        while ($true) {
            if (!$target -and $o.process -ne 'ambiguous') {
                $target = Find-GuestProcess $o $act.Execute $session $started
                # A failed apphost can disappear before the first scheduler poll.
                if (!$target -and $timer.ElapsedMilliseconds -lt 2000) {
                    Start-Sleep -Milliseconds 50
                    continue
                }
            }
            $state = (Get-ScheduledTask -TaskName $task).State
            if ($state -eq 'Running') { $o.running = $true }
            $info = Get-ScheduledTaskInfo -TaskName $task
            if ($info.LastRunTime -is [datetime] -and $info.LastRunTime -ge $since -and
                $info.LastRunTime -le (Get-Date)) { $o.recent = $true }
            $rc = $info.LastTaskResult
            if ($rc -isnot [uint32] -and $rc -isnot [int]) { throw 'fixture' }
            $receipt = $false
            if ($state -eq 'Ready') {
                if ($o.firstReady -eq 'none' -and ($o.running -or $o.recent) -and $rc -notin 0x41301,0x41303) {
                    $o.firstReady = Get-ReadyBucket $timer.ElapsedMilliseconds
                }
                if ($rc -eq 0) {
                    try { $receipt = Test-Path -LiteralPath "$out\steps.json" -PathType Leaf }
                    catch { $diagnostic.exitCode = '00000000'; $stage = 'task-receipt'; throw }
                }
            }
            if ($receipt -or $timer.ElapsedMilliseconds -gt 70000) { break }
            Start-Sleep -Seconds 2
        }
    } finally {
        $diagnostic.taskObserved = $o.running -or $o.recent
        if ($target) {
            try { if ($target.HasExited) { $o.processExit = $target.ExitCode.ToString('X8') } }
            catch { } finally { $target.Dispose() }
        }
        $o.session = Read-GuestSession "$env:COMPUTERNAME\$name" $session
        $o.reason = Read-StopReason $task $started $act.Execute
    }
    if ($state -ne 'Ready') { $stage = 'task-timeout'; throw 'fixture' }
    $diagnostic.exitCode = ([long]$rc -band 4294967295).ToString('X8')
    if ($rc -ne 0) {
        # Ready can precede dispatch. Classify only the final observation, never an earlier poll.
        $stage = switch ([long]$rc -band 4294967295) {
            0x41303     { 'task-not-run' }
            0x41301     { 'task-timeout' }
            0x80070002L { 'task-path' }
            0x80070003L { 'task-path' }
            0x80070005L { 'task-access' }
            0x445001    { 'app-start' }
            0x445002    { 'app-target' }
            0x445003    { 'app-render' }
            0x445004    { 'app-overlay' }
            0x445005    { 'app-isolation' }
            0x445006    { 'app-save' }
            0x445007    { 'app-exception' }
            0x445008    { 'app-guard' }
            0x445009    { 'app-frame-write' }
            0x44500A    { 'app-receipt-write' }
            0x44500B    { 'app-output-exists' }
            0x44500C    { 'app-output-denied' }
            0x44500D    { 'app-shutdown' }
            0x44500E    { 'app-progress-write' }
            default     { 'task-exit' }
        }
        throw 'fixture'
    }
    if (!$receipt) { $stage = 'task-receipt'; throw 'fixture' }
    if ($o.process -eq 'ambiguous' -or ($o.ContainsKey('processExit') -and $o.processExit -cne '00000000') -or
        $o.reason -notin 'unavailable','none','unmatched') {
        $stage = 'task-conflict'
        throw 'fixture'
    }
    $stage = 'result'
    if ((Get-Item -LiteralPath $out).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'link' }
    $stage = 'result-steps'
    $steps = [Text.Encoding]::UTF8.GetString((Read-Result 'steps.json' 1024)) | ConvertFrom-Json
    $data = @{}
    $previous = 0
    foreach ($k in 'covered','before','invoked','observed','end') {
        if ($steps.$k -isnot [int] -and $steps.$k -isnot [long]) { throw 'timing' }
        if ($steps.$k -lt $previous -or $steps.$k -gt 60000) { throw 'timing' }
        $data[$k] = $steps.$k
        $previous = $steps.$k
    }
    $stage = 'result-frames'
    $frames = @(0..3 | ForEach-Object {
        $frame = Read-Result "$_.png" 65536
        if ([BitConverter]::ToString($frame,0,24) -cne '89-50-4E-47-0D-0A-1A-0A-00-00-00-0D-49-48-44-52-00-00-01-68-00-00-00-D8') { throw 'png' }
        [Convert]::ToBase64String($frame)
    })
    $report.steps = $data
    $report.frames = $frames
    $report.session = $desk[0].SessionId
    $report.ok = $true
    $stage = 'done'
} catch { $report.ok = $false }
if (!$bound) { exit 1 }
if ($null -ne $diagnostic) {
    $diagnostic.checkpoint = Read-Checkpoint
    if ($report.ok -and $diagnostic.checkpoint -cne 'receipt') { $report.ok = $false; $stage = 'task-progress' }
}
try {
    Clear-TrialLogin
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $task -Confirm:$false
    }
    if (Get-LocalUser -Name $name -ErrorAction SilentlyContinue) { Disable-LocalUser -Name $name }
} catch { $report.ok = $false; $stage = 'cleanup' }
if (!$report.ok) { $report = @{attempt=$attempt;instance=$id.instanceId;kit=$digest;ok=$false} }
if ($null -ne $diagnostic) { $report.diagnostic = $diagnostic }
$report.phase = $stage
$wc.Dispose()
try {
    # The one-use return address never goes into user data, the desktop, or a local file.
    $head = [Net.HttpWebRequest]::Create($base+'kit.zip')
    $head.Method='HEAD'
    $head.Proxy=$null
    $head.AllowAutoRedirect=$false
    $r=$head.GetResponse()
    try { $target=$r.Headers['x-amz-meta-return'] } finally { $r.Close() }
    if (!$target -or !$target.StartsWith($base+'result.json?',[StringComparison]::Ordinal)) { exit 1 }
    $body = [Text.Encoding]::UTF8.GetBytes(($report | ConvertTo-Json -Depth 5 -Compress))
    if ($body.Length -gt 360000) { exit 1 }
    $put=[Net.HttpWebRequest]::Create($target)
    $put.Method='PUT'
    $put.Proxy=$null
    $put.AllowAutoRedirect=$false
    $put.Headers.Add('If-None-Match','*')
    $put.ContentType='application/json'
    $put.ContentLength=$body.Length
    $stream=$put.GetRequestStream()
    try { $stream.Write($body,0,$body.Length) } finally { $stream.Close() }
    $r=$put.GetResponse()
    try { if ([int]$r.StatusCode -ne 200) { exit 1 } } finally { $r.Close() }
} catch { exit 1 }
