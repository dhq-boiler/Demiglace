using System;
using System.Runtime.InteropServices;
namespace Demiglace {
    public static class DesktopProbe {
        [DllImport("wtsapi32.dll")]
        static extern bool WTSQuerySessionInformationW(IntPtr server,int session,int field,out IntPtr data,out int size);
        [DllImport("wtsapi32.dll")]
        static extern void WTSFreeMemory(IntPtr data);
        [DllImport("kernel32.dll")]
        static extern uint GetCurrentThreadId();
        [DllImport("user32.dll")]
        static extern IntPtr GetThreadDesktop(uint thread);
        [DllImport("user32.dll")]
        static extern bool GetUserObjectInformationW(IntPtr desktop,int field,out int value,int size,out int needed);

        public static int State(int session) {
            IntPtr data;
            int size;
            const int WTSConnectState=8;
            if (!WTSQuerySessionInformationW(IntPtr.Zero,session,WTSConnectState,out data,out size)) return -1;
            try { return size==4 && data!=IntPtr.Zero ? Marshal.ReadInt32(data) : -1; }
            finally { WTSFreeMemory(data); }
        }
        public static bool ReceivingInput() {
            // OpenInputDesktop can return a future desktop in a disconnected session.
            IntPtr desktop=GetThreadDesktop(GetCurrentThreadId());
            int input,needed;
            const int UOI_IO=6;
            return desktop!=IntPtr.Zero && GetUserObjectInformationW(desktop,UOI_IO,out input,4,out needed)
                && needed==4 && input!=0;
        }
    }

    public sealed class ReplayDesktop {
        readonly int session;
        volatile bool lost;

        public ReplayDesktop() {
            using (var process=System.Diagnostics.Process.GetCurrentProcess()) session=process.SessionId;
        }

        public void Check() {
            Observe(DesktopProbe.State(session), DesktopProbe.ReceivingInput());
        }

        public void Observe(int state, bool input) {
            // Reconnection cannot restore evidence for the missing interval.
            if (session<=0 || state!=0 || !input) lost=true;
            if (lost) throw new InvalidOperationException("Replay desktop interrupted");
        }
    }
}
