if (args.Length > 0)
{
    switch (args[0])
    {
        case "dispatch":
            using (var http = new HttpClient())
            {
                http.DefaultRequestHeaders.Add("X-Dispatch",File.ReadAllText("/keys/token").Trim());
                using var response=await http.PostAsync("http://127.0.0.1:8080/api/projects/dispatch",
                    new StringContent(await Console.In.ReadToEndAsync(),System.Text.Encoding.UTF8,"application/json"));
                Console.WriteLine((int)response.StatusCode);
                Console.WriteLine(await response.Content.ReadAsStringAsync());
                return 0;
            }
        case "user" when args.Length == 3:
            using (var account = new Store()) return account.AccountCommand(args[1], args[2]);
        case "verify-snapshot":
            if (!File.Exists("/vault/data.key")) throw new InvalidDataException("Missing backup key material");
            using (Vault.Initialize())
            using (var snapshot = new Store()) snapshot.VerifySnapshot();
            return 0;
        case "worker":
            File.Delete("/tmp/heartbeat");
            while (true)
            {
                try
                {
                    using var job = new Store();
                    job.Check();
                    File.WriteAllText("/tmp/heartbeat", "ok");
                }
                catch (Exception error)
                {
                    File.Delete("/tmp/heartbeat");
                    Console.Error.WriteLine(error.Message);
                }
                await Task.Delay(File.Exists("/tmp/heartbeat") ? 30000 : 3000);
            }
        case "check-worker":
            return File.GetLastWriteTimeUtc("/tmp/heartbeat") > DateTime.UtcNow.AddSeconds(-75) ? 0 : 1;
        case "check-web":
            using (var http = new HttpClient())
                return (await http.GetFromJsonAsync<System.Text.Json.JsonElement>("http://127.0.0.1:8080/health")).GetProperty("limitBytes").GetInt64() > 0 ? 0 : 1;
        case "bootstrap-v1":
            using (var store = new Store())
            {
                store.Migrate(1);
                store.VerifyEvidence();
            }
            return 0;
        default: return 2;
    }
}

_ = Store.ReviewBindings;
_ = ReviewCatalog.Bundled;
using var certificate = Vault.Initialize();
using (var store = new Store())
{
    store.Migrate();
    store.UpgradeAttachments();
    if (File.Exists("/vault/restore.pending"))
    {
        if (File.ReadAllText("/vault/restore.pending")!="verified")
            throw new InvalidDataException("Incomplete restore");
        store.VerifySnapshot();
        store.FreezeQueue();
        store.ResetDevices();
        store.ResetClients();
        File.Delete("/vault/restore.pending");
        File.Delete("/vault/dispatch.origin");
    }
}
var builder = WebApplication.CreateBuilder();
builder.WebHost.ConfigureKestrel(server =>
{
    server.ListenAnyIP(8443, endpoint => endpoint.UseHttps(certificate));
    server.Listen(System.Net.IPAddress.Loopback,8080);
});
builder.Services.AddHostedService<RetentionService>();
var slots = new SemaphoreSlim(2);
var integration=new IntegrationApi(slots);
integration.Configure(builder.Services);
AccessApi.ConfigurePosting(builder.Services);
var app = builder.Build();
app.Use(async (context,next) =>
{
    if (!context.Request.IsHttps && context.Request.Path != "/health" && context.Request.Path != "/api/projects/dispatch")
    {
        context.Response.StatusCode = 403;
        return;
    }
    await next();
});
integration.Map(app);
long busy = 0, requests = 0;
app.Use(async (context,next) =>
{
    var request=context.Request;
    if ((HttpMethods.IsGet(request.Method)||HttpMethods.IsHead(request.Method)) &&
        request.Path.StartsWithSegments("/projects") &&
        System.Text.RegularExpressions.Regex.IsMatch(request.Path.Value!,
            @"^/projects(?:/preferences|/[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}(?:/(?:issues(?:/(?:new|[1-9][0-9]{0,9})(?:/(?:playback|recipes|timeline))?)?|pulls(?:/[1-9][0-9]{0,9})?|operations(?:/(?:manuals|alerts|services(?:-[1-9][0-9]{0,9})?|changes(?:-[1-9][0-9]{0,9})?|[1-9][0-9]{0,9}))?|charter|requirements-spec|basic-design|detailed-design|decision-records(?:/[1-9][0-9]{0,9})?|judges(?:/[1-9][0-9]{0,39})?|requirements|audit|tags|notifications|settings|clients|devices|cloud|budget|protection|members(?:/invite)?))?)?/?$"))
        request.Path="/members.html";
    await next();
});
app.UseDefaultFiles(new DefaultFilesOptions { DefaultFileNames = new List<string> { "members.html" } });
app.MapAccess(slots);
app.UseStaticFiles();
app.MapGet("/health", (Delegate)Status);
app.MapGet("/api/status", (Delegate)Status);
await app.RunAsync();
return 0;

async Task<IResult> Status(HttpContext context)
{
    context.Response.Headers.CacheControl = "no-store";
    Interlocked.Increment(ref requests);
    if (!await slots.WaitAsync(100, context.RequestAborted))
    {
        Interlocked.Increment(ref busy);
        return Results.StatusCode(503);
    }
    try
    {
        using var store = new Store();
        var (used, limit) = store.Usage();
        return Results.Ok(new { retainedBytes = used, limitBytes = limit, warning = used >= limit * .8,
            worker = store.Recent(), busy, requests });
    }
    catch (Exception error)
    {
        app.Logger.LogWarning("Storage unavailable {Message}", error.Message);
        return Results.StatusCode(503);
    }
    finally { slots.Release(); }
}


