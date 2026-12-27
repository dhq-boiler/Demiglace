using System.Net.Http.Json;
using System.Text.Json;

sealed class VsClient(HttpClient client)
{
    private int rpcId;


    private async Task<JsonElement> Rpc(string method, object parameters, CancellationToken ct)
    {
        using var response = await client.PostAsJsonAsync("", new
        {
            jsonrpc = "2.0",
            id = ++rpcId,
            method,
            @params = parameters
        }, ct);
        response.EnsureSuccessStatusCode();
        using var json = JsonDocument.Parse(await response.Content.ReadAsStreamAsync(ct));
        if (json.RootElement.TryGetProperty("error", out var error))
            throw new InvalidOperationException(error.ToString());
        return json.RootElement.GetProperty("result").Clone();
    }

    public async Task<JsonElement> Tool(string name, CancellationToken ct, object? args = null)
    {
        var result = await Rpc("tools/call", new { name, arguments = args ?? new { } }, ct);
        var item = result.GetProperty("content")[0];
        if (result.TryGetProperty("isError", out var error) && error.GetBoolean())
            throw new InvalidOperationException($"{name}: {item.GetProperty("text")}");
        if (item.GetProperty("type").GetString() == "image") return item;
        var text = item.GetProperty("text").GetString()!;
        if (!text.TrimStart().StartsWith('{')) return JsonSerializer.SerializeToElement(text);
        return JsonSerializer.Deserialize<JsonElement>(text);
    }

    public async Task WaitFor(string mode, CancellationToken ct)
    {
        while ((await Tool("debug_get_mode", ct)).GetProperty("mode").GetString() != mode)
            await Task.Delay(300, ct);
    }

    public async Task Connect(CancellationToken ct)
    {
        await Rpc("initialize", new
        {
            protocolVersion = "2025-06-18",
            capabilities = new { },
            clientInfo = new { name = "Demiglace", version = "0.2" }
        }, ct);
        using var initialized = await client.PostAsJsonAsync("", new
        { jsonrpc = "2.0", method = "notifications/initialized", @params = new { } }, ct);
        initialized.EnsureSuccessStatusCode();
        var status = await Tool("get_status", ct);
        if (status.GetProperty("solution").GetProperty("path").GetString() != Path.GetFullPath("Fixture.slnx")
            || status.GetProperty("debuggerMode").GetString() != "Design")
            throw new InvalidOperationException("Expected isolated replay fixture.");
    }

    public async Task<string> Inspect(string id, CancellationToken ct)
    {
        var result = await Tool("ui_find_elements", ct, new { automationId = id });
        if (result.GetProperty("count").GetInt32() != 1 || result.GetProperty("timedOut").GetBoolean())
            throw new InvalidOperationException($"Expected exactly one {id}: {result}");
        var element = result.GetProperty("elements")[0];
        if (!element.GetProperty("isEnabled").GetBoolean()) throw new InvalidOperationException(id);
        return element.GetProperty("name").GetString()!;
    }
}
