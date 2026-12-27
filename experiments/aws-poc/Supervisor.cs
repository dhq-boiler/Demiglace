using System.Diagnostics;

namespace Demiglace.AwsPoc;

internal static class Supervisor
{
    static async Task<bool> WaitForReceipt(string directory)
    {
        var expected=File.ReadAllBytes(Path.Combine(directory,"pulse.json"));
        var receipt=Path.Combine(directory,"pulse.ack");
        var elapsed=Stopwatch.StartNew();
        while (elapsed.Elapsed<Recovery.Poll*2)
        {
            if (File.Exists(receipt) && new FileInfo(receipt).Length==expected.Length &&
                File.ReadAllBytes(receipt).AsSpan().SequenceEqual(expected)) return true;
            await Task.Delay(250);
        }
        return false;
    }

    public static async Task<int> Run(string directory,bool requireReceipt=false)
    {
        string FileAt(string name) => Path.Combine(directory,name);
        using var gate = new FileStream(FileAt("supervisor.lock"),FileMode.OpenOrCreate,
            FileAccess.ReadWrite,FileShare.None);
        var pulse = Watcher.Publisher(directory);
        var running = FileAt("supervisor.active");
        var fault = FileAt("monitor.failed");
        if (File.Exists(running)) File.WriteAllText(fault,"interrupted");
        File.WriteAllText(running,"active");

        for (int n=0;n<2;n++)
        {
            var start = new ProcessStartInfo(Environment.ProcessPath!) {
                UseShellExecute=false, RedirectStandardOutput=true, RedirectStandardInput=true,
                CreateNoWindow=true
            };
            if (Path.GetFileNameWithoutExtension(start.FileName).Equals("dotnet",StringComparison.OrdinalIgnoreCase))
                start.ArgumentList.Add(typeof(Supervisor).Assembly.Location);
            start.ArgumentList.Add("watch-child");
            start.ArgumentList.Add(directory);
            using var worker = Process.Start(start) ?? throw new InvalidOperationException();
            Console.WriteLine($"worker {worker.Id}");
            try
            {
                while (await worker.StandardOutput.ReadLineAsync().WaitAsync(Recovery.Poll*2) is "tick")
                {
                    pulse(false);
                    Console.WriteLine("tick");
                }
                await worker.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(5));
                if (worker.ExitCode==0)
                {
                    pulse(true);
                    // The container's tmpfs disappears on exit. Never restart cleanup merely to retry delivery.
                    if (requireReceipt && !await WaitForReceipt(directory))
                    {
                        File.WriteAllText(fault,"receipt-missing");
                        return 3;
                    }
                    File.Delete(running);
                    return 0;
                }
            }
            catch (TimeoutException) { Console.Error.WriteLine("Monitor timeout"); }
            finally
            {
                if (!worker.HasExited)
                {
                    worker.Kill();
                    await worker.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(5));
                }
            }
            File.WriteAllText(fault,"stopped");
            Console.Error.WriteLine("Monitor stopped");
        }
        return 2;
    }
}
