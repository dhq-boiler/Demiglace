$ErrorActionPreference='Stop'
# Reading Dictionary.Item through PowerShell would convert the VARIANT to a managed value.
if (!('Demiglace.VariantProbe' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using Args=System.Runtime.InteropServices.ComTypes.DISPPARAMS;
namespace Demiglace {
    [ComImport, Guid("00020400-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Dispatch {
        void GetTypeInfoCount(out uint count);
        void GetTypeInfo(uint index, uint lcid, out IntPtr info);
        void GetIDsOfNames(ref Guid iid, IntPtr names, uint count, uint lcid, IntPtr ids);
        void Invoke(int id, ref Guid iid, uint lcid, ushort flags, ref Args args,
                    IntPtr result, IntPtr exception, IntPtr argumentError);
    }
    public static class VariantProbe {
        [DllImport("oleaut32.dll")] static extern int VariantClear(IntPtr variant);
        public static string Read(object dictionary, int key) {
            var dispatch=(Dispatch)dictionary;
            var iid=Guid.Empty;
            var arg=Marshal.AllocCoTaskMem(48);
            var result=IntPtr.Add(arg,24);
            try {
                Marshal.Copy(new byte[48],0,arg,48);
                Marshal.WriteInt16(arg,(short)VarEnum.VT_I4);
                Marshal.WriteInt32(arg,8,key);
                var args=new Args { rgvarg=arg, cArgs=1 };
                dispatch.Invoke(0,ref iid,0,2,ref args,result,IntPtr.Zero,IntPtr.Zero);
                return ((VarEnum)Marshal.ReadInt16(result)).ToString();
            } finally {
                VariantClear(result);
                Marshal.FreeCoTaskMem(arg);
            }
        }
    }
}
'@
}
$dictionary=New-Object -ComObject Scripting.Dictionary
$dictionary.Add(1,$null)
$dictionary.Add(2,'')
$dictionary.Add(3,[DBNull]::Value)
$dictionary.Add(4,[Type]::Missing)
$dictionary.Add(5,2)
$dictionary.Add(6,'TEST')
$expected='VT_EMPTY','VT_BSTR','VT_NULL','VT_ERROR','VT_I4','VT_BSTR'
if ($dictionary.Count -ne 6) { throw 'Missing control values' }
foreach ($key in 1..6) {
    if (!$dictionary.Exists($key)) { throw 'Missing control key' }
    $type=[Demiglace.VariantProbe]::Read($dictionary,$key)
    if ($type -ne $expected[$key-1]) { throw "Unexpected variant at $key ($type)" }
}
Write-Output "PASS PowerShell $($PSVersionTable.PSVersion) dictionary controls $expected"

$scheduler=New-Object -ComObject Schedule.Service
$scheduler.Connect()
$folder=$scheduler.GetFolder('\')
$account=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$def=$scheduler.NewTask(0)
$def.Principal.UserId=$account
$def.Principal.LogonType=2
$def.Principal.RunLevel=0
$def.Settings.Enabled=$false
$def.Settings.AllowDemandStart=$false
$def.Actions.Create(0).Path=Join-Path $env:SystemRoot 'System32\whoami.exe'
$name='Demiglace-Validate-'+[guid]::NewGuid().ToString('N')
function Assert-NoRegistration {
    try { $task=$folder.GetTask($name) }
    catch {
        if ($_.Exception.GetBaseException().HResult -eq -2147024894) { return }
        throw
    }
    if ($null -ne $task) { throw "Unexpected task $name" }
}
Assert-NoRegistration
foreach ($case in 'null','empty-string','db-null','missing','explicit-sddl-null') {
    $status='accepted'
    try {
        # TASK_VALIDATE_ONLY must never be combined with a creation flag.
        $null=switch ($case) {
            'null' { $folder.RegisterTaskDefinition($name,$def,1,$account,$null,2) }
            'empty-string' { $folder.RegisterTaskDefinition($name,$def,1,$account,'',2) }
            'db-null' { $folder.RegisterTaskDefinition($name,$def,1,$account,[DBNull]::Value,2) }
            'missing' { $folder.RegisterTaskDefinition($name,$def,1,$account,[Type]::Missing,2) }
            'explicit-sddl-null' { $folder.RegisterTaskDefinition($name,$def,1,$account,$null,2,$null) }
        }
    } catch { $status='0x{0:X8}' -f $_.Exception.GetBaseException().HResult }
    finally { Assert-NoRegistration }
    Write-Output "VALIDATE $case $status absent"
    if ($case -eq 'null' -and $status -ne 'accepted') { throw 'Current definition failed validation' }
}
