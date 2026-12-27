using System.Diagnostics;
using System.Security.Cryptography;
using ModelContextProtocol.AspNetCore;
using ModelContextProtocol.Server;

if (args.Length is < 2 or > 3 || args.Length == 3 && args[2] is not ("cancel" or "evidence"))
    throw new ArgumentException("Expected VS MCP URL, new output directory and optional cancel or evidence mode.");
var url = new Uri(args[0]);
if (!url.IsLoopback || url.AbsolutePath != "/mcp") throw new ArgumentException("Expected local VS.");
var solution = Path.GetFullPath("Fixture.slnx");
var output = Path.GetFullPath(args[1]);
if (Directory.Exists(output)) throw new IOException("Use a fresh output directory for each run.");
Directory.CreateDirectory(output);
using var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false })
    { BaseAddress = url, Timeout = TimeSpan.FromSeconds(25) };
using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(3));
var builder = WebApplication.CreateBuilder();
builder.Logging.ClearProviders();
builder.WebHost.UseUrls("http://127.0.0.1:0");
var probe = new Probe(client, solution, output, timeout.Token);
builder.Services.AddMcpServer().WithHttpTransport(o => o.SessionMode = HttpServerSessionMode.Stateless)
    .WithTools([McpServerTool.Create(probe.ReadEvidence)]);
await using var app = builder.Build();
app.Lifetime.ApplicationStopping.Register(timeout.Cancel);
var route = "/mcp/" + Convert.ToHexString(RandomNumberGenerator.GetBytes(24));
app.MapMcp(route);
await app.StartAsync(timeout.Token);
try
{
    using var denied = await client.GetAsync(app.Urls.Single() + "/mcp/invalid", timeout.Token);
    if (denied.StatusCode != System.Net.HttpStatusCode.NotFound) throw new InvalidOperationException();
    if (args.Length == 3 && args[2] == "cancel") timeout.CancelAfter(1500);
    await probe.Reproduce(timeout.Token);
    if (args.Length == 2)
    {
        var report = Path.Combine(output, "report.md");
        var start = new ProcessStartInfo("node")
            { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = output };
        string[] parameters = [
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                "npm/node_modules/@openai/codex/bin/codex.js"),
            "exec", "--ignore-user-config", "--skip-git-repo-check", "--ephemeral",
            "--sandbox", "read-only", "-m", "gpt-6.2-sol", "-c", "model_reasoning_effort=\"low\"",
            "-c", "features.shell_tool=false", "-c", $"mcp_servers.fixture.url=\"{app.Urls.Single()}{route}\"",
            "-c", "mcp_servers.fixture.required=true", "-o", report,
            "隔離済みWPFの保存不具合を調査。fixtureのread_save_evidenceを一度だけ呼び、他の操作はしない。" +
            "ツールの結果だけから例外型、Program.cs:行番号、メソッド、根拠と仮説を区別して日本語で短く報告。失敗時は不明と報告。"
        ];
        foreach (var parameter in parameters) start.ArgumentList.Add(parameter);
        using var agent = Process.Start(start)!;
        try { await agent.WaitForExitAsync(timeout.Token); }
        finally { if (!agent.HasExited) agent.Kill(entireProcessTree: true); }
        if (agent.ExitCode != 0 || !probe.ReadByAgent || probe.Result is not {} observed || !File.Exists(report))
            throw new InvalidOperationException("Agent did not return a verified observation.");
        var text = await File.ReadAllTextAsync(report);
        if (!text.Contains(observed.Location) || !text.Contains(observed.ExceptionType.Split('.').Last())
            || !text.Contains(observed.Method.Split('.').Last()))
            throw new InvalidOperationException("Report does not match the VS evidence.");
    }
}
catch (OperationCanceledException) when (timeout.IsCancellationRequested)
{
    Console.Error.WriteLine("Cancelled.");
    Environment.ExitCode = 2;
}
catch (Exception ex)
{
    Console.Error.WriteLine(ex.Message);
    Environment.ExitCode = 1;
}
finally { await app.StopAsync(); }
