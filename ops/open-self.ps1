#requires -Version 7.0
param([switch]$CheckOnly)
$ErrorActionPreference='Stop'
$folder=Join-Path $env:LOCALAPPDATA 'Demiglace'
$thumb=(Get-Content (Join-Path $folder 'owner.thumbprint') -Raw).Trim()
$cert=Get-Item "Cert:\CurrentUser\My\$thumb"
$key=Get-Content (Join-Path $folder 'demiglace-owner-lightsail.dpapi') -Raw | ConvertTo-SecureString
$url='https://demiglace.dhq-boiler.dev'
try {
    $projects=Invoke-RestMethod "$url/api/projects" -Certificate $cert -Authentication Bearer -Token $key -MaximumRedirection 0 -TimeoutSec 15
    if (($projects | ConvertTo-Json -Depth 8) -notmatch '54b779ea-27e8-411b-bd8a-d13e743e1b62') { throw '自己開発プロジェクトにアクセスできません。' }
    if ($CheckOnly) { 'Lightsail / Demiglace 自己開発 OK'; return }
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.Application]::EnableVisualStyles()
    $form=[System.Windows.Forms.Form]::new()
    $form.Text='Demiglace  |  demiglace-owner'
    $form.StartPosition='CenterScreen'
    $form.ClientSize=[Drawing.Size]::new(480,155)
    $form.Font=[Drawing.Font]::new('Yu Gothic UI',11)
    $form.FormBorderStyle='FixedDialog'
    $form.MaximizeBox=$false
    $label=[System.Windows.Forms.Label]::new()
    $label.SetBounds(20,15,445,70)
    $label.Text="demiglace.dhq-boiler.dev 専用の個人用キーです。`nコピー後、60秒以内にログイン画面に貼り付けてください。"
    $form.Controls.Add($label)
    $button=[System.Windows.Forms.Button]::new()
    $button.SetBounds(20,90,440,44)
    $button.Text='個人用キーをコピー'
    $form.Controls.Add($button)
    $timer=[System.Windows.Forms.Timer]::new()
    $timer.Interval=1000
    $state=@{seconds=0; marker=[guid]::NewGuid().ToString()}
    function Clear-DemiglaceClipboard {
        if ([Windows.Forms.Clipboard]::ContainsData($state.marker)) { [Windows.Forms.Clipboard]::Clear() }
    }
    $button.Add_Click({
        try {
            $data=[Windows.Forms.DataObject]::new()
            $data.SetText(([Net.NetworkCredential]::new('', $key)).Password)
            $data.SetData($state.marker, 'Demiglace')
            foreach ($flag in 'CanIncludeInClipboardHistory','CanUploadToCloudClipboard','ExcludeClipboardContentFromMonitorProcessing') {
                $data.SetData($flag,[IO.MemoryStream]::new([byte[]](0,0,0,0)))
            }
            [Windows.Forms.Clipboard]::SetDataObject($data,$true)
            $state.seconds=60
            $timer.Start()
            $button.Text='コピーしました。60秒後または画面を閉じると消去'
        } catch { $button.Text='コピーできませんでした。もう一度お試しください' }
    })
    $timer.Add_Tick({
        $state.seconds--
        if ($state.seconds -le 0) {
            try { Clear-DemiglaceClipboard; $timer.Stop(); $button.Text='個人用キーをコピー' }
            catch { $button.Text='クリップボードの消去を再試行中' }
        } else { $button.Text="コピー済み　あと $($state.seconds) 秒　閉じると消去" }
    })
    $form.Add_FormClosing({ param($sender,$eventArgs)
        if ($timer.Enabled) { try { Clear-DemiglaceClipboard } catch { $eventArgs.Cancel=$true } }
    })
    $form.Add_Shown({ $form.Activate() })
    [void]$form.ShowDialog()
    $timer.Dispose()
    $form.Dispose()
} finally { $key.Dispose() }
