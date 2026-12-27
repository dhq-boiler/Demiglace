using System.Diagnostics;
using System.IO.Pipes;
using System.Net.Http.Headers;
using System.Security.Cryptography;

sealed class HelperProcess : IDisposable
{
    readonly string pipe = "dg-"+Guid.NewGuid().ToString("N");
    readonly string secret = Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
    readonly Process child;

    public HelperProcess()
    {
        child = Process.Start(new ProcessStartInfo(Environment.ProcessPath!, "--desktop-helper") {
            UseShellExecute=false, RedirectStandardInput=true, RedirectStandardOutput=true,
            CreateNoWindow=true
        })!;
        if (!Job.Owns(child.Handle)) throw new InvalidOperationException("Helper outside job");
        child.StandardInput.WriteLine(pipe);
        child.StandardInput.WriteLine(secret);
        if (child.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(5)).GetAwaiter().GetResult()!="ready")
            throw new InvalidOperationException("Helper did not start");
        File.WriteAllText("helper.pid",child.Id.ToString());
    }

    public void Configure(IServiceCollection services)
    {
        services.AddHttpClient("DesktopHelper", c => {
            c.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer",secret);
            c.Timeout=TimeSpan.FromSeconds(5);
        }).ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler {
            AllowAutoRedirect=false, UseCookies=false, UseProxy=false,
            ConnectCallback=async (_,ct) => {
                var connection = new NamedPipeClientStream(".",pipe,PipeDirection.InOut,
                    PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
                try
                {
                    await connection.ConnectAsync(2000,ct);
                    return connection;
                }
                catch { connection.Dispose(); throw; }
            }
        });
    }

    public void Dispose()
    {
        child.StandardInput.Close();
        if (!child.WaitForExit(2000))
        {
            child.Kill();
            child.WaitForExit();
        }
        child.Dispose();
    }
}
