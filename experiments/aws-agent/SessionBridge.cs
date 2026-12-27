using System.Diagnostics;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using Microsoft.Win32.SafeHandles;

static class SessionBridge
{
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool GetNamedPipeClientSessionId(SafePipeHandle pipe,out uint session);

    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool GetNamedPipeServerSessionId(SafePipeHandle pipe,out uint session);

    const PipeOptions Options = PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly;
    static string Name(Guid trial) => "dg-replay-"+trial.ToString("N");

    static void Read(Stream pipe,byte[] data,CancellationToken ct) =>
        pipe.ReadExactlyAsync(data,ct).AsTask().GetAwaiter().GetResult();

    static void Write(Stream pipe,byte[] data,CancellationToken ct) =>
        pipe.WriteAsync(data,ct).AsTask().GetAwaiter().GetResult();

    public static int Control(Guid trial)
    {
        if (Process.GetCurrentProcess().SessionId!=0) return 10;
        if (new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator)) return 17;
        using var limit=new CancellationTokenSource(TimeSpan.FromSeconds(45));
        using var pipe=new NamedPipeServerStream(Name(trial),PipeDirection.InOut,1,
            PipeTransmissionMode.Byte,Options|PipeOptions.FirstPipeInstance);
        pipe.WaitForConnectionAsync(limit.Token).GetAwaiter().GetResult();
        if (!GetNamedPipeClientSessionId(pipe.SafePipeHandle,out uint session) || session==0) return 11;
        Write(pipe,trial.ToByteArray(),limit.Token);
        var digest=new byte[32];
        Read(pipe,digest,limit.Token);
        Write(pipe,digest,limit.Token);
        return 0;
    }

    public static int Desktop(Guid trial,Func<int> replay)
    {
        if (Process.GetCurrentProcess().SessionId==0) return 12;
        using var limit=new CancellationTokenSource(TimeSpan.FromSeconds(40));
        using var pipe=new NamedPipeClientStream(".",Name(trial),PipeDirection.InOut,Options,
            TokenImpersonationLevel.Identification);
        pipe.ConnectAsync(10000,limit.Token).GetAwaiter().GetResult();
        if (!GetNamedPipeServerSessionId(pipe.SafePipeHandle,out uint session) || session!=0) return 13;
        var command=new byte[16];
        Read(pipe,command,limit.Token);
        if (new Guid(command)!=trial) return 14;
        var status=replay();
        if (status!=0) return status;
        var digest=SHA256.HashData(File.ReadAllBytes("agent.json"));
        Write(pipe,digest,limit.Token);
        var ack=new byte[32];
        Read(pipe,ack,limit.Token);
        if (!digest.SequenceEqual(ack)) return 15;
        File.WriteAllText("session.json",System.Text.Json.JsonSerializer.Serialize(new {
            controller=session,desktop=Process.GetCurrentProcess().SessionId,
            attempt=trial,receipt=Convert.ToHexString(digest)
        }));
        return 0;
    }
}
