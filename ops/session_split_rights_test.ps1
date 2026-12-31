$ErrorActionPreference='Stop'
$cs=Get-Content -Raw -LiteralPath "$PSScriptRoot/session_split_rights.cs"
# Replace the Windows entry points before compilation so the tests never change local policy.
$lab=@'
        static readonly Dictionary<string, string[]> fixture = new Dictionary<string, string[]>();
        public static int Revokes;
        public static string[] Removed;
        public static void Put(string key,string[] values) { fixture[key] = values; }
        static uint LsaOpenPolicy(IntPtr system, ref Attributes attr, uint access, out IntPtr handle) {
            if (access != 0x800 && access != 0x810) throw new Exception("Excess policy access");
            handle=new IntPtr(1); return 0;
        }
        static uint LsaClose(IntPtr handle) { return 0; }
        static uint LsaEnumerateAccountRights(IntPtr handle,byte[] sid,out IntPtr buffer,out uint count) {
            var key = new SecurityIdentifier(sid,0).Value;
            string[] rights;
            buffer=IntPtr.Zero; count=0;
            if (!fixture.TryGetValue(key,out rights) || rights.Length==0) return 0xc0000034;
            if (rights[0]=="error") return 0xc0000022;
            int size=Marshal.SizeOf(typeof(Text));
            count=(uint)rights.Length;
            var storage=Marshal.AllocHGlobal(4+rights.Length*size);
            Marshal.WriteInt32(storage,rights.Length);
            buffer=IntPtr.Add(storage,4);
            for (int i=0;i<rights.Length;i++) {
                string item=rights[i];
                var entry=new Text { length=(ushort)(item.Length*2),maximum=(ushort)(item.Length*2+2),data=Marshal.StringToHGlobalUni(item) };
                Marshal.StructureToPtr(entry,IntPtr.Add(buffer,i*size),false);
            }
            return 0;
        }
        static uint LsaFreeMemory(IntPtr buffer) {
            var storage=IntPtr.Subtract(buffer,4);
            int n=Marshal.ReadInt32(storage);
            for(int i=0;i<n;i++) {
                var row=(Text)Marshal.PtrToStructure(IntPtr.Add(buffer,i*Marshal.SizeOf(typeof(Text))),typeof(Text));
                Marshal.FreeHGlobal(row.data);
            }
            Marshal.FreeHGlobal(storage);
            return 0;
        }
        public static int Adds;
        static uint LsaAddAccountRights(IntPtr handle, byte[] sid, ref Text right,uint count) {
            string key=new SecurityIdentifier(sid,0).Value;
            string name=Marshal.PtrToStringUni(right.data,right.length/2);
            if(key!="S-1-5-21-123-234-345-1002" || name!="SeBatchLogonRight" || count!=1 || right.maximum!=right.length+2)
                throw new Exception("Invalid grant");
            var next=new List<string>(fixture[key]);
            if(next.Contains(name)) throw new Exception("Not a new grant");
            next.Add(name);
            fixture[key]=next.ToArray();
            ++Adds;
            return 0;
        }
        static uint LsaRemoveAccountRights(IntPtr handle, byte[] sid,byte all,ref Text right,uint count) {
            string key=new SecurityIdentifier(sid,0).Value;
            string name=Marshal.PtrToStringUni(right.data,right.length/2);
            if(key!="S-1-5-21-123-234-345-1002" || name!="SeBatchLogonRight" || count!=1 || all!=0 || right.maximum!=right.length+2)
                throw new Exception("Overbroad revoke");
            var next=new List<string>(fixture[key]);
            if(!next.Remove(name)) throw new Exception("Revoke absent");
            fixture[key]=next.ToArray();
            ++Revokes;
            return 0;
        }
'@
$pattern='(?m)^ +\[DllImport[^\r\n]+(?:\r?\n)'
$cs=[regex]::Replace($cs,$pattern,'')
$cs=$cs.Replace('const string Allow',$lab+[Environment]::NewLine+'        const string Allow')
if ($cs -match 'DllImport|advapi32' -or !$cs.Contains('static readonly Dictionary')){throw 'Native access forbidden'}
Add-Type -TypeDefinition $cs
$api=[Demiglace.SessionBatchRights]
$user='S-1-5-21-123-234-345-1002'
$a='S-1-5-32-545'
$b='S-1-1-0'
$allow='SeBatchLogonRight'
$deny='SeDenyBatchLogonRight'
$other='SeChangeNotifyPrivilege'
foreach($mode in 'direct','group','both','old','swapped','deny','deny-group','other','missing','error') {
    $api::Put($user,@($other));$api::Put($a,@());$api::Put($b,@())
    if ($mode -in 'group','both','swapped') { $api::Put($a,@($allow)) }
    if ($mode -in 'old','both') { $api::Put($user,@($other,$allow)) }
    $n=$api::Revokes
    $policy=$api::new($user,@($a,$b))
    try {
        $base=$policy.State()
        if ($mode -ne 'missing') { $api::Put($user,@($other,$allow)) }
        switch ($mode){
            'swapped' { $api::Put($a,@());$api::Put($b,@($allow)) }
            'deny' { $api::Put($user,@($allow,$deny,$other)) }
            'deny-group' { $api::Put($b,@($deny)) }
            'other' { $api::Put($user,@($allow,'SeDifferentRight')) }
            'error' { $api::Put($b,@('error')) }
        }
        $removed=$false
        try { $policy.RestoreNewGrant();$removed=$true } catch {}
        $expect=($mode -in 'direct','group')
        if($removed -ne $expect -or $api::Revokes -ne ($n+[int]$expect)){throw "Result $mode"}
        if($expect -and $policy.State() -ne $base){throw "Original rights lost $mode"}
    } finally { $policy.Dispose() }
}
'PASS ten offline LSA cases, one named direct right on the original SID only, no Windows policy calls'

foreach($mode in 'absent','other','granted','denied','denied-group','denied-batch','inherited','check-only','drift','unknown') {
    $api::Put($user,@());$api::Put($a,@());$api::Put($b,@());$api::Put('S-1-5-3',@())
    switch($mode) {
        'other' { $api::Put($user,@($other)) }
        'granted' { $api::Put($user,@($allow)) }
        'denied' { $api::Put($user,@($deny)) }
        'denied-group' { $api::Put($a,@($deny)) }
        'denied-batch' { $api::Put('S-1-5-3',@($deny)) }
        'inherited' { $api::Put($b,@($allow)) }
    }
    $policy=$api::new($user,@($a,$b),($mode -ne 'check-only'))
    $n=$api::Adds
    try {
        $base=$policy.State()
        if ($mode -eq 'drift') { $api::Put($user,@($other)) }
        if ($mode -eq 'unknown') { $api::Put($b,@('error')) }
        $granted=$false
        try { $policy.GrantForTrial(); $granted=$true } catch {}
        $expect=$mode -in 'absent','other'
        if($granted -ne $expect -or $policy.GrantAdded -ne $expect -or $api::Adds -ne $n+[int]$expect){throw "Unexpected grant $mode"}
        if($granted){
            if($policy.State() -ne 'direct'){throw 'Wrong rights'}
            $policy.RestoreNewGrant()
            if($policy.State() -ne $base){throw 'Initial state lost'}
            $rejected=$false
            try { $policy.GrantForTrial() } catch { $rejected=$true }
            if(!$rejected){throw 'Repeat grant'}
        }
    } finally { $policy.Dispose() }
}
'PASS ten offline grant cases, implicit batch group, unknown, pre-existing and changed policy, single grant'
