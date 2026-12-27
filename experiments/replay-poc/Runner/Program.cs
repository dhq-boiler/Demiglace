using System.Diagnostics;
using System.Text.Json;
using System.Security.Cryptography;

var endpoint = new Uri(args[0]);
if (!endpoint.IsLoopback || endpoint.AbsolutePath != "/mcp") throw new ArgumentException();
if (args.Length is not 2 && !(args.Length == 3 && args[2] == "exit")) throw new ArgumentException();
var output = Path.GetFullPath(args[1]);
Directory.CreateDirectory(output);
var root = Path.GetFullPath("Fixture/bin/Debug/net10.0-windows");
using var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false })
{ BaseAddress = endpoint, Timeout = TimeSpan.FromSeconds(15) };
var vs = new VsClient(client);
using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(6));
Console.CancelKeyPress += (_, e) => { e.Cancel = true; timeout.Cancel(); };
var ct = timeout.Token;
var results = new List<Trial>();
var hashes = Directory.GetFiles(root, "*.dll").ToDictionary(f => Path.GetFileName(f),
    f => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(f))));
await File.WriteAllTextAsync(Path.Combine(output, "manifest.json"),
    JsonSerializer.Serialize(new { Recipe = "save-empty-v1", Title = "", hashes, OS = Environment.OSVersion.ToString() }));
await vs.Connect(ct);
try
{
    await vs.Tool("debug_start", ct);
    await vs.WaitFor("Running", ct);
    while ((await vs.Tool("ui_find_elements", ct, new { automationId = "ResetFixture" }))
        .GetProperty("count").GetInt32() == 0) await Task.Delay(250, ct);
    if (args.Length == 2)
        foreach (var version in new[] { "Original", "Fixed", "Regression", "Intermittent" })
            for (int i = 0; i < (version == "Intermittent" ? 6 : 1); i++)
                foreach (var record in new[] { i % 2 == 0, i % 2 != 0 })
                    await Run(version, i, record);
    await Run("Exit", 0, true);
}
finally
{
    using var cleanup = new CancellationTokenSource(TimeSpan.FromSeconds(20));
    if ((await vs.Tool("debug_get_mode", cleanup.Token)).GetProperty("mode").GetString() != "Design")
        await vs.Tool("debug_stop", cleanup.Token);
    await vs.WaitFor("Design", cleanup.Token);
}

if (results.Any(t => t.Record && (t.Duration < 0.4 || t.Frames < 3))) throw new Exception("Incomplete recording");
if (args.Length == 2)
    foreach (bool record in new[] { false, true })
    {
        var group = results.Where(r => r.Record == record).ToList();
        if (!group.Take(3).Select(t => t.Verdict).SequenceEqual(["reproduced", "normal", "reproduced"]))
            throw new Exception("Version mismatch");
        if (!group.Where(t => t.Version == "Intermittent").Select(t => t.Verdict).SequenceEqual(
            ["normal", "reproduced", "normal", "normal", "reproduced", "normal"]))
            throw new Exception("Intermittent mismatch");
    }
if (results.Last().Verdict != "unknown" || Classify(null, "保存完了  ·  無題") != "unknown"
    || Classify("保存完了  ·  無題", "保存待ち") != "unknown") throw new Exception("False positive");
Console.WriteLine("PASS");

static string Classify(string? log, string? screen) => log == screen ? log switch
{
    "保存完了  ·  無題" => "normal",
    "保存失敗  ·  Draft title is empty." => "reproduced",
    _ => "unknown"
} : "unknown";

async Task Run(string version, int index, bool record)
{
    using var limit = CancellationTokenSource.CreateLinkedTokenSource(ct);
    limit.CancelAfter(TimeSpan.FromSeconds(20));
    var token = limit.Token;
    var id = Guid.NewGuid().ToString("N");
    var folder = Path.Combine(output, $"{results.Count + 1:00}-{version}-{(record ? "on" : "off")}");
    Directory.CreateDirectory(folder);
    var video = new Recording(folder);
    await File.WriteAllLinesAsync(Path.Combine(root, "trial.txt"), [id, version, index.ToString()], token);
    var signal = Path.Combine(root, id + ".txt");
    await vs.Inspect("ResetFixture", token);
    await vs.Tool("ui_invoke", token, new { automationId = "ResetFixture" });
    await Task.Delay(200, token);
    if (await vs.Inspect("Outcome", token) != "保存待ち") throw new Exception("Initial state");
    await vs.Inspect("SaveFixture", token);
    var clock = Stopwatch.StartNew();
    string? log = null, screen = null;
    long? appMs = null;
    long click = 0, observed = 0;
    double duration = 0;
    long encode = 0;
    try
    {
        if (record) await video.Capture(vs, clock, token);
        await Task.Delay(350, token);
        click = clock.ElapsedMilliseconds;
        await vs.Tool("ui_invoke", token, new { automationId = "SaveFixture" });
        while (!File.Exists(signal))
        {
            if ((await vs.Tool("debug_get_mode", token)).GetProperty("mode").GetString() == "Design")
                break;
            if (record)
            {
                try { await video.Capture(vs, clock, token); }
                catch (InvalidOperationException error)
                {
                    // The window disappears before VS transitions back to Design.
                    Console.WriteLine(error.Message);
                    await vs.WaitFor("Design", token);
                    break;
                }
            }
            await Task.Delay(30, token);
        }
        observed = clock.ElapsedMilliseconds;
        if (File.Exists(signal))
        {
            var lines = await File.ReadAllLinesAsync(signal, token);
            log = lines[0];
            appMs = long.Parse(lines[1]);
            screen = await vs.Inspect("Outcome", token);
            if (record) await video.Capture(vs, clock, token);
            await Task.Delay(700, token);
        }
    }
    finally
    {
        var end = clock.ElapsedMilliseconds;
        if (record && video.Frames > 1)
        {
            duration = await video.Finish(end);
            encode = clock.ElapsedMilliseconds - end;
        }
    }
    var result = new Trial(id, version, index, record, Classify(log, screen), log, screen,
        appMs, click, observed, video.Frames, duration, encode, Path.GetFileName(folder));
    results.Add(result);
    Console.WriteLine($"{result.Folder} {result.Verdict} {appMs}ms {video.Frames} frames");
    await File.WriteAllTextAsync(Path.Combine(output, "results.json"), JsonSerializer.Serialize(results,
        new JsonSerializerOptions { WriteIndented = true }), ct);
}

record Trial(string Id, string Version, int Index, bool Record, string Verdict, string? Log, string? Screen,
    long? AppMs, long ClickMs, long ObservedMs, int Frames, double Duration, long EncodingMs, string Folder);

