using System.Runtime.InteropServices;
using System.ComponentModel;

static class Job
{
    [StructLayout(LayoutKind.Sequential)]
    struct Limits
    {
        public long ProcessTime, JobTime;
        public uint Flags;
        public nuint MinWorkingSet, MaxWorkingSet;
        public uint ActiveLimit;
        public nuint Affinity;
        public uint Priority, Schedule;
        public ulong Reads, Writes, Other, ReadBytes, WrittenBytes, OtherBytes;
        public nuint ProcessMemory, JobMemory, PeakProcess, PeakJob;
    }

    [DllImport("kernel32.dll",SetLastError=true)]
    static extern IntPtr CreateJobObjectW(IntPtr attributes, IntPtr name);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool SetInformationJobObject(IntPtr job,int kind,ref Limits value,int length);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool AssignProcessToJobObject(IntPtr job,IntPtr process);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool IsProcessInJob(IntPtr process,IntPtr job,out bool member);

    // Closing the last handle also terminates this host. Keep it until process teardown.
    static readonly IntPtr Handle = CreateJobObjectW(0,0);

    public static void Contain()
    {
        var limits = new Limits { Flags=0x2000 };
        if (Handle==0 || !SetInformationJobObject(Handle,9,ref limits,Marshal.SizeOf<Limits>()) ||
            !AssignProcessToJobObject(Handle,-1))
            throw new Win32Exception(Marshal.GetLastWin32Error());
    }

    public static bool Owns(IntPtr process) => IsProcessInJob(process,Handle,out var member) && member;
}
