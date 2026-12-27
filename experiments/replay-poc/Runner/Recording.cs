using System.Diagnostics;
using System.Globalization;
using System.Text.Json;

sealed class Recording(string path)
{
    private readonly List<long> times = [];
    public int Frames => times.Count;
    public async Task Capture(VsClient vs, Stopwatch clock, CancellationToken ct)
    {
        var time = clock.ElapsedMilliseconds;
        var frame = await vs.Tool("ui_capture_window", ct);
        await File.WriteAllBytesAsync(Path.Combine(path, $"{Frames}.png"),
            frame.GetProperty("data").GetBytesFromBase64(), ct);
        times.Add(time);
    }

    private async Task<string> Exec(string name, params string[] args)
    {
        var start = new ProcessStartInfo(name)
        {
            WorkingDirectory = path,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true
        };
        foreach (var arg in args) start.ArgumentList.Add(arg);
        using var process = Process.Start(start)!;
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(20));
        var output = process.StandardOutput.ReadToEndAsync();
        try { await process.WaitForExitAsync(limit.Token); }
        finally { if (!process.HasExited) process.Kill(true); }
        if (process.ExitCode != 0) throw new InvalidOperationException(name);
        return await output;
    }

    public async Task<double> Finish(long endMs)
    {
        if (Frames < 2) throw new InvalidOperationException("Insufficient frames.");
        using (var list = File.CreateText(Path.Combine(path, "times.ffconcat")))
        {
            for (int i = 0; i < Frames; ++i)
            {
                double duration = Math.Max(1, (i + 1 < Frames ? times[i + 1] : endMs) - times[i]) / 1000d;
                list.WriteLine($"file '{i}.png'");
                list.WriteLine("duration " + duration.ToString(CultureInfo.InvariantCulture));
            }
            list.WriteLine($"file '{Frames - 1}.png'");
        }
        await Exec("ffmpeg", "-v", "error", "-f", "concat", "-i", "times.ffconcat", "-an", "-vf",
            "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-fps_mode", "vfr",
            "-movflags", "+faststart", "capture.mp4");
        var info = await Exec("ffprobe", "-v", "error", "-show_streams", "-of", "json", "capture.mp4");
        using var document = JsonDocument.Parse(info);
        var streams = document.RootElement.GetProperty("streams");
        if (streams.GetArrayLength() != 1 || streams[0].GetProperty("codec_name").GetString() != "h264")
            throw new InvalidOperationException("Invalid stream.");
        await Exec("ffmpeg", "-v", "error", "-xerror", "-i", "capture.mp4", "-f", "null", "-");
        return double.Parse(streams[0].GetProperty("duration").GetString()!, CultureInfo.InvariantCulture);
    }
}
