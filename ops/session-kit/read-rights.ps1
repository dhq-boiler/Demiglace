$ErrorActionPreference='Stop'
$id=[Security.Principal.WindowsIdentity]::GetCurrent()
$session=[Diagnostics.Process]::GetCurrentProcess().SessionId
if ($session -le 0) { throw 'Interactive session required' }
$shells=@(Get-CimInstance Win32_Process -Filter "Name='explorer.exe' AND SessionId=$session")
if (!$shells.Count) { throw 'No interactive shell' }
foreach ($shell in $shells) {
    $owner=Invoke-CimMethod -InputObject $shell -MethodName GetOwnerSid
    if ($owner.ReturnValue -ne 0 -or $owner.Sid -ne $id.User.Value) { throw 'Wrong desktop owner' }
}
$groups=& "$env:SystemRoot\System32\whoami.exe" /groups /fo csv /nh
if ($LASTEXITCODE -ne 0 -or !($groups -match '"S-1-5-32-545"')) {throw 'Unknown group membership'}
$standard=!($groups -match '"S-1-5-32-544"')
$source=@"
using System;
using System.Runtime.InteropServices;
using System.Security.Principal;
public static class DgTaskRead {
    [StructLayout(LayoutKind.Sequential)]
    struct Text { public ushort len,max; public IntPtr data; }
    [StructLayout(LayoutKind.Sequential)]
    struct Attr { public int len; public IntPtr root,name; public int flags; public IntPtr sd,qos; }
    [DllImport("advapi32")] static extern uint LsaOpenPolicy(IntPtr system,ref Attr attr,uint access,out IntPtr policy);
    [DllImport("advapi32")] static extern uint LsaEnumerateAccountRights(IntPtr policy,byte[] sid,out IntPtr data,out uint count);
    [DllImport("advapi32")] static extern uint LsaFreeMemory(IntPtr data);
    [DllImport("advapi32")] static extern uint LsaClose(IntPtr handle);
    [DllImport("advapi32")] static extern bool DuplicateToken(IntPtr token,int level,out IntPtr copy);
    [DllImport("kernel32")] static extern bool CloseHandle(IntPtr h);
    [DllImport("advapi32")] static extern bool AccessCheck(byte[] descriptor,IntPtr token,uint mask,uint[] mapping,byte[] privileges,ref uint size,out uint granted,out bool status);
    public static string Folder(byte[] sd,WindowsIdentity id) {
        IntPtr token;
        if(!DuplicateToken(id.Token,2,out token)) return "unknown";
        try {
            uint size=4096,granted;
            bool status;
            uint[] mapping={0x120089,0x120116,0x1200a0,0x1f01ff};
            if(!AccessCheck(sd,token,2,mapping,new byte[size],ref size,out granted,out status)) return "unknown";
            return status ? "allowed" : "denied";
        } finally { CloseHandle(token); }
    }
    public static string Match(bool deny,string[] subjects) {
        IntPtr policy;
        Attr attr=new Attr();
        uint rc=LsaOpenPolicy(IntPtr.Zero,ref attr,0x800,out policy);
        if(rc!=0) return "unknown-"+rc.ToString("X8");
        try {
            string name=deny ? "SeDenyBatchLogonRight" : "SeBatchLogonRight";
            string result="none";
            foreach(string value in subjects) {
                var sid=new SecurityIdentifier(value);
                byte[] data=new byte[sid.BinaryLength];
                sid.GetBinaryForm(data,0);
                IntPtr buffer;
                uint count;
                rc=LsaEnumerateAccountRights(policy,data,out buffer,out count);
                if(rc==0xc0000034) continue;
                if(rc!=0) { result="unknown-"+rc.ToString("X8"); continue; }
                try {
                    for(int i=0;i<count;i++) {
                        var entry=(Text)Marshal.PtrToStructure(IntPtr.Add(buffer,i*Marshal.SizeOf(typeof(Text))),typeof(Text));
                        if(Marshal.PtrToStringUni(entry.data,entry.len/2)==name) return "matched";
                    }
                } finally { if(buffer!=IntPtr.Zero) LsaFreeMemory(buffer); }
            }
            return result;
        } finally { LsaClose(policy); }
    }
}
"@
if (!('DgTaskRead' -as [type])) { Add-Type -TypeDefinition $source }
$folder='unknown'
try {
    $svc=New-Object -ComObject Schedule.Service
    $svc.Connect()
    $root=$svc.GetFolder('\')
    $sd=[Security.AccessControl.RawSecurityDescriptor]::new($root.GetSecurityDescriptor(7))
    $bytes=[byte[]]::new($sd.BinaryLength)
    $sd.GetBinaryForm($bytes,0)
    $folder=[DgTaskRead]::Folder($bytes,$id)
} catch { $folder='unknown-'+$_.Exception.GetBaseException().HResult.ToString('X8') }
# Match the current token only. A batch logon may have different group membership.
$sids=@($id.User.Value)+@($id.Groups | ForEach-Object {$_.Value})
$allow=[DgTaskRead]::Match($false,$sids)
$deny=[DgTaskRead]::Match($true,$sids)
