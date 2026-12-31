using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Security.Principal;

namespace Demiglace {
    // Do not export or re-import the machine security policy for a single test user.
    public sealed class SessionBatchRights : IDisposable {
        [StructLayout(LayoutKind.Sequential)]
        struct Text { public ushort length, maximum; public IntPtr data; }
        [StructLayout(LayoutKind.Sequential)]
        struct Attributes { public int size; public IntPtr root, name; public int flags; public IntPtr sd, qos; }
        [DllImport("advapi32.dll")] static extern uint LsaOpenPolicy(IntPtr system, ref Attributes attr, uint access, out IntPtr handle);
        [DllImport("advapi32.dll")] static extern uint LsaEnumerateAccountRights(IntPtr handle, byte[] sid, out IntPtr buffer, out uint count);
        [DllImport("advapi32.dll")] static extern uint LsaAddAccountRights(IntPtr handle, byte[] sid, ref Text right, uint count);
        [DllImport("advapi32.dll")] static extern uint LsaRemoveAccountRights(IntPtr handle, byte[] sid, byte all, ref Text right, uint count);
        [DllImport("advapi32.dll")] static extern uint LsaFreeMemory(IntPtr buffer);
        [DllImport("advapi32.dll")] static extern uint LsaClose(IntPtr handle);

        const string Allow = "SeBatchLogonRight", Deny = "SeDenyBatchLogonRight";
        readonly byte[] user;
        readonly List<byte[]> groups = new List<byte[]>();
        readonly HashSet<string> original;
        readonly HashSet<int> originalGrants;
        readonly bool allowTrial;
        bool attempted;
        IntPtr policy;
        public bool GrantAdded { get; private set; }

        public SessionBatchRights(string accountSid, string[] groupSids) : this(accountSid, groupSids, false) {}

        public SessionBatchRights(string accountSid, string[] groupSids, bool runTrial) {
            user = Bytes(accountSid);
            foreach (string sid in groupSids) groups.Add(Bytes(sid));
            // The interactive token alone does not include the batch logon SID.
            if (runTrial) groups.Add(Bytes("S-1-5-3"));
            allowTrial = runTrial;
            Attributes attr = new Attributes();
            Check(LsaOpenPolicy(IntPtr.Zero, ref attr, 0x800, out policy));
            try {
                original = Read(user);
                originalGrants = GroupGrants();
            }
            catch { Dispose(); throw; }
        }

        static byte[] Bytes(string value) {
            var sid = new SecurityIdentifier(value);
            var bytes = new byte[sid.BinaryLength];
            sid.GetBinaryForm(bytes, 0);
            return bytes;
        }

        static void Check(uint status) {
            if (status != 0) throw new InvalidOperationException("LSA status " + status.ToString("X8"));
        }

        HashSet<string> Read(byte[] sid) {
            if (policy == IntPtr.Zero) throw new ObjectDisposedException("SessionBatchRights");
            IntPtr buffer;
            uint count;
            var rights = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            uint status = LsaEnumerateAccountRights(policy, sid, out buffer, out count);
            if (status == 0xc0000034) return rights; // No policy entry for this SID.
            Check(status);
            try {
                int size = Marshal.SizeOf(typeof(Text));
                for (int i = 0; i < count; ++i) {
                    var name = (Text)Marshal.PtrToStructure(IntPtr.Add(buffer, i * size), typeof(Text));
                    rights.Add(Marshal.PtrToStringUni(name.data, name.length / 2));
                }
                return rights;
            } finally { if (buffer != IntPtr.Zero) LsaFreeMemory(buffer); }
        }

        HashSet<int> GroupGrants() {
            var grants = new HashSet<int>();
            for (int i = 0; i < groups.Count; ++i) {
                var groupRights = Read(groups[i]);
                if (groupRights.Contains(Deny)) return null;
                if (groupRights.Contains(Allow)) grants.Add(i);
            }
            return grants;
        }

        public string State() {
            var rights = Read(user);
            var inherited = GroupGrants();
            if (rights.Contains(Deny) || original.Contains(Deny) || originalGrants == null || inherited == null)
                return "denied";
            bool grant = rights.Remove(Allow);
            var expected = new HashSet<string>(original, StringComparer.OrdinalIgnoreCase);
            expected.Remove(Allow);
            if (!rights.SetEquals(expected) || !inherited.SetEquals(originalGrants)) return "drift";
            if (inherited.Count > 0) return grant ? "both" : "group";
            return grant ? "direct" : "none";
        }

        public void GrantForTrial() {
            if (!allowTrial || attempted || original.Contains(Allow) || State() != "none")
                throw new InvalidOperationException("Unexpected batch policy");
            attempted = true;
            Change(true);
        }

        public void RestoreNewGrant() {
            string state = State();
            if (original.Contains(Allow) || (state != "direct" && state != "both"))
                throw new InvalidOperationException("Not an isolated new direct grant");
            Change(false);
        }

        void Change(bool add) {
            var name = new Text {
                data = Marshal.StringToHGlobalUni(Allow),
                length = (ushort)(2 * Allow.Length),
                maximum = (ushort)(2 * (Allow.Length + 1))
            };
            try {
                if (add) {
                    IntPtr writer;
                    Attributes attr = new Attributes();
                    // Only a first-ever account policy entry requires POLICY_CREATE_ACCOUNT.
                    Check(LsaOpenPolicy(IntPtr.Zero, ref attr, original.Count == 0 ? 0x810u : 0x800u, out writer));
                    try {
                        Check(LsaAddAccountRights(writer, user, ref name, 1));
                        GrantAdded = true;
                    }
                    finally { LsaClose(writer); }
                } else {
                    Check(LsaRemoveAccountRights(policy, user, 0, ref name, 1));
                }
            }
            finally { Marshal.FreeHGlobal(name.data); }
        }

        public void Dispose() {
            if (policy != IntPtr.Zero) LsaClose(policy);
            policy = IntPtr.Zero;
        }
    }
}
