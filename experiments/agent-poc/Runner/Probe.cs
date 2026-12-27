using System.Text.Json;
using System.Text.RegularExpressions;
using ModelContextProtocol.Server;

record Observation(string ExceptionType, string Message, string Method, string Location, string[] Frames);

sealed class Probe(HttpClient client, string solution, string output, CancellationToken stopping)
{
    private int started;
    private int rpcId;
    public Observation? Result { get; private set; }

    private async Task<JsonElement> Rpc(string method, object parameters, CancellationToken ct)
    {
        using var response = await client.PostAsJsonAsync("", new
        {
            jsonrpc = "2.0", id = ++rpcId, method, @params = parameters
        }, ct);
        response.EnsureSuccessStatusCode();
        using var json = JsonDocument.Parse(await response.Content.ReadAsStreamAsync(ct));
        if (json.RootElement.TryGetProperty("error", out var error))
            throw new InvalidOperationException(error.ToString());
        return json.RootElement.GetProperty("result").Clone();
    }

    private async Task<JsonElement> Tool(string name, CancellationToken ct, object? args = null)
    {
        var result = await Rpc("tools/call", new { name, arguments = args ?? new {} }, ct);
        var item = result.GetProperty("content")[0];
        if (result.TryGetProperty("isError", out var error) && error.GetBoolean())
            throw new InvalidOperationException($"{name}: {item.GetProperty("text")}");
        if (item.GetProperty("type").GetString() == "image") return item;
        var text = item.GetProperty("text").GetString()!;
        if (!text.TrimStart().StartsWith('{')) return JsonSerializer.SerializeToElement(text);
        return JsonSerializer.Deserialize<JsonElement>(text);
    }

    private async Task WaitFor(string mode, CancellationToken ct)
    {
        while ((await Tool("debug_get_mode", ct)).GetProperty("mode").GetString() != mode)
            await Task.Delay(300, ct);
    }

    public bool ReadByAgent { get; private set; }

    [McpServerTool(Name = "read_save_evidence", ReadOnly = true, Destructive = false)]
    public Observation ReadEvidence()
    {
        var snapshot = Result ?? throw new InvalidOperationException("No completed run.");
        ReadByAgent = true;
        return snapshot;
    }

    public async Task<Observation> Reproduce(CancellationToken cancellationToken)
    {
        if (Interlocked.Exchange(ref started, 1) != 0)
            throw new InvalidOperationException("Already requested.");
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(stopping, cancellationToken);
        limit.CancelAfter(TimeSpan.FromSeconds(80));
        var ct = limit.Token;
        try
        {
            await Rpc("initialize", new { protocolVersion = "2025-06-18", capabilities = new {},
                clientInfo = new { name = "Demiglace", version = "0.1" } }, ct);
            using var initialized = await client.PostAsJsonAsync("", new
                { jsonrpc = "2.0", method = "notifications/initialized", @params = new {} }, ct);
            initialized.EnsureSuccessStatusCode();
            var status = await Tool("get_status", ct);
            if (!string.Equals(status.GetProperty("solution").GetProperty("path").GetString(),
                    solution, StringComparison.OrdinalIgnoreCase) ||
                status.GetProperty("debuggerMode").GetString() != "Design")
                throw new InvalidOperationException("Expected an idle Fixture solution.");

            try
            {
                await Tool("debug_start", ct);
                await WaitFor("Running", ct);
                var target = new { automationId = "SaveFixture" };
                JsonElement buttons;
                do
                {
                    await Task.Delay(500, ct);
                    buttons = await Tool("ui_find_elements", ct, target);
                } while (buttons.GetProperty("count").GetInt32() == 0);
                if (buttons.GetProperty("count").GetInt32() != 1 ||
                    buttons.GetProperty("timedOut").GetBoolean() ||
                    !buttons.GetProperty("elements")[0].GetProperty("isEnabled").GetBoolean())
                    throw new InvalidOperationException("Save target is ambiguous or unavailable.");

                var image = await Tool("ui_capture_window", ct);
                await File.WriteAllBytesAsync(Path.Combine(output, "before.png"),
                    image.GetProperty("data").GetBytesFromBase64(), ct);
                await Tool("ui_click", ct, target);
                await WaitFor("Break", ct);
                var stack = await Tool("debug_get_callstack", ct);
                var frames = stack.GetProperty("frames").EnumerateArray()
                    .Select(f => f.GetProperty("functionName").GetString()!)
                    .Where(f => f.StartsWith("Demiglace.Fixture.")).Take(3).ToArray();
                // This VS extension can return line 0 even with symbols loaded.
                var exception = await Tool("debug_evaluate", ct, new { expression = "$exception" });
                var trace = await Tool("debug_evaluate", ct, new { expression = "$exception.StackTrace" });
                var match = Regex.Match(trace.GetProperty("value").GetString()!, @"Program\.cs:line (\d+)");
                if (!match.Success || frames.Length == 0)
                    throw new InvalidOperationException("No source location or fixture frame.");
                var evidence = new Observation(exception.GetProperty("type").GetString()!,
                    exception.GetProperty("value").GetString()!, frames[0],
                    "Program.cs:" + match.Groups[1].Value, frames);
                await File.WriteAllTextAsync(Path.Combine(output, "evidence.json"),
                    JsonSerializer.Serialize(evidence), ct);
                return Result = evidence;
            }
            finally
            {
                using var cleanup = new CancellationTokenSource(TimeSpan.FromSeconds(15));
                await Tool("debug_stop", cleanup.Token);
                await WaitFor("Design", cleanup.Token);
            }
        }
        catch (Exception ex)
        {
            Result = null;
            Console.Error.WriteLine(ex.Message);
            throw;
        }
    }
}
