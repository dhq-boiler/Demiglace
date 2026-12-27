global using System.IO;
global using System.Net.Http;
using System.Diagnostics;
using System.Net;
using System.Net.Http.Headers;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;
using DesktopHelper.Services;
using Microsoft.AspNetCore.TestHost;
using SandboxAgent.Controllers;
using SandboxAgent.Middleware;

static class Agent
{
    const string Title = "Demiglace  /  Replay";
    static readonly string Root = Path.GetFullPath("subject");
    static readonly string Exe = Path.Combine(Root, "Fixture.exe");
    static readonly string Session = Guid.Parse(File.ReadLines(Path.Combine(Root,"trial.txt")).First()).ToString();

    static WebApplicationBuilder Builder()
    {
        var builder = WebApplication.CreateBuilder(Array.Empty<string>());
        builder.Configuration.Sources.Clear();
        builder.Configuration.AddInMemoryCollection();
        builder.Logging.ClearProviders();
        return builder;
    }

    static WebApplication Helper(string pipe, string secret)
    {
        var builder = Builder();
        builder.WebHost.UseNamedPipes(options => options.CurrentUserOnly=true);
        builder.WebHost.ConfigureKestrel(options => options.ListenNamedPipe(pipe));
        builder.Configuration["Auth:SharedSecret"] = secret;
        builder.Configuration["Session:AllowedExecutableRoots:0"] = Root;
        builder.Services.AddSingleton<DesktopSessionService>();
        var app = builder.Build();
        app.UseMiddleware<SharedSecretAuthMiddleware>();
        app.Use(async (context, next) => {
            if (context.Request.Path!="/health" && context.Request.Query["sessionId"].ToString()!=Session)
            {
                context.Response.StatusCode = 403;
                return;
            }
            await next();
        });
        app.MapGet("/health", () => Results.Ok());
        app.MapPost("/session/init", (string sessionId, string executablePath, DesktopSessionService svc) =>
            executablePath == Exe ? Results.Ok(svc.InitSession(sessionId, executablePath, null)) : Results.BadRequest());
        app.MapGet("/ui-tree", (string sessionId, string windowTitle, DesktopSessionService svc) =>
            Results.Ok(svc.GetUiTree(sessionId, 5, 20, windowTitle)));
        app.MapPost("/input/invoke", (string sessionId, string automationId, string controlType,
            string windowTitle, DesktopSessionService svc) =>
            Results.Ok(svc.InvokeElement(sessionId, automationId, null, controlType, windowTitle)));
        app.MapPost("/session/close", (string sessionId, DesktopSessionService svc) => {
            svc.CloseSession(sessionId);
            return Results.Ok(new { status="closed" });
        });
        return app;
    }

    static WebApplication Proxy(HelperProcess helper, string token)
    {
        var builder = Builder();
        builder.Configuration["Auth:SharedSecret"] = token;
        builder.Configuration["DesktopHelper:BaseUrl"] = "http://localhost";
        builder.WebHost.UseTestServer();
        helper.Configure(builder.Services);
        builder.Services.AddControllers().AddApplicationPart(typeof(DesktopController).Assembly);
        var app = builder.Build();
        app.UseMiddleware<SharedSecretAuthMiddleware>();
        app.MapControllers();
        return app;
    }

    static IEnumerable<JsonElement> Nodes(JsonElement node)
    {
        yield return node;
        if (node.TryGetProperty("children",out var children))
            foreach (var child in children.EnumerateArray())
                foreach (var descendant in Nodes(child)) yield return descendant;
    }

    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool GetExitCodeProcess(IntPtr process, out uint code);

    [STAThread]
    static int Main(string[] args)
    {
        if (args is ["--desktop-helper"])
        {
            string? pipe = Console.ReadLine(), secret = Console.ReadLine();
            if (pipe is not { Length:35 } || !pipe.StartsWith("dg-") ||
                !Guid.TryParseExact(pipe[3..],"N",out _) || secret is not { Length:64 }) return 2;
            var app = Helper(pipe,secret);
            app.StartAsync().GetAwaiter().GetResult();
            Console.WriteLine("ready");
            Console.ReadLine();
            app.StopAsync().GetAwaiter().GetResult();
            app.DisposeAsync().AsTask().GetAwaiter().GetResult();
            return 0;
        }
        if (args is [var mode,var id] && Guid.TryParseExact(id,"N",out var trial) && trial!=Guid.Empty)
        {
            try
            {
                if (mode=="--session-zero") return SessionBridge.Control(trial);
                if (mode=="--interactive" && Session==trial.ToString()) return SessionBridge.Desktop(trial,Replay);
            }
            catch (Exception e)
            {
                Console.Error.WriteLine(e.GetType().Name);
                return 16;
            }
        }
        return args.Length==0 ? Replay() : 2;
    }

    static int Replay()
    {
        Job.Contain();
        string token = Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
        using var helper = new HelperProcess();
        var proxy = Proxy(helper,token);
        proxy.StartAsync().GetAwaiter().GetResult();
        using var client = proxy.GetTestClient();
        client.Timeout = TimeSpan.FromSeconds(5);
        Process? subject = null;
        var actions = new List<string>();
        var latencyMs = new Dictionary<string,long>();
        async Task<JsonElement> Send(string path, string extra="", bool get=false)
        {
            var timer = Stopwatch.StartNew();
            var url = "/api/desktop/"+path+"?sessionId="+Session+extra;
            using var response = get ? await client.GetAsync(url) : await client.PostAsync(url,null);
            response.EnsureSuccessStatusCode();
            var body = await response.Content.ReadFromJsonAsync<JsonElement>();
            latencyMs.Add($"{actions.Count}:{path}", timer.ElapsedMilliseconds);
            if (timer.ElapsedMilliseconds>1000) Console.Error.WriteLine($"{path} took {timer.ElapsedMilliseconds}ms");
            return body;
        }

        async Task<int> Launch()
        {
            using var denied = await client.PostAsync("/api/desktop/session/init",null);
            if (denied.StatusCode!=HttpStatusCode.Unauthorized) throw new InvalidDataException("Auth missing");
            client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer","invalid");
            using var wrong = await client.PostAsync("/api/desktop/session/init",null);
            if (wrong.StatusCode!=HttpStatusCode.Unauthorized) throw new InvalidDataException("Bad token accepted");
            client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer",token);
            using var foreign = await client.GetAsync("/api/desktop/ui-tree?sessionId="+Guid.NewGuid());
            if (foreign.StatusCode!=HttpStatusCode.Forbidden) throw new InvalidDataException("Foreign session accepted");
            var app = await Send("session/init","&executablePath="+Uri.EscapeDataString(Exe));
            if (app.GetProperty("status").GetString()!="initialized" ||
                app.GetProperty("sessionId").GetString()!=Session ||
                app.GetProperty("executablePath").GetString()!=Exe) throw new InvalidDataException("Not a new session");
            subject = Process.GetProcessById(app.GetProperty("processId").GetInt32());
            if (subject.MainModule?.FileName!=Exe || !Job.Owns(subject.Handle))
                throw new InvalidDataException("Foreign process");
            File.WriteAllText("launch.tmp",subject.Id.ToString());
            File.Move("launch.tmp","launch.pid");
            return subject.Id;
        }

        async Task Invoke(string id, Func<bool> recordingReady)
        {
            if (id!=(actions.Count switch {0=>"ResetFixture",1=>"SaveFixture",_=>null}))
                throw new InvalidOperationException("Duplicate operation");
            var query = "&windowTitle="+Uri.EscapeDataString(Title);
            var tree = await Send("ui-tree",query,true);
            if (tree.GetProperty("name").GetString()!=Title ||
                tree.GetProperty("controlType").GetString()!="Window")
                throw new InvalidDataException("Unexpected UI tree");
            var target = Nodes(tree).Single(n=>n.GetProperty("automationId").GetString()==id);
            if (!target.GetProperty("isEnabled").GetBoolean() || target.GetProperty("isOffscreen").GetBoolean() ||
                !target.GetProperty("invoke").GetBoolean() || target.GetProperty("controlType").GetString()!="Button" ||
                subject!.HasExited) throw new InvalidDataException("Button unavailable");
            // The tree read can outlive the window or the capture budget.
            if (!recordingReady()) throw new TimeoutException("Capture no longer ready");
            actions.Add(id);
            var response = await Send("input/invoke",query+"&controlType=Button&automationId="+id);
            if (!response.GetProperty("success").GetBoolean() || response.GetProperty("method").GetString()!="Invoke" ||
                response.GetProperty("element").GetProperty("automationId").GetString()!=id)
                throw new InvalidDataException("Operation unconfirmed");
        }

        try
        {
            int result = Recorder.Run(Launch,Invoke);
            if (result!=0 || subject==null || !subject.HasExited || actions.Count!=2 ||
                !GetExitCodeProcess(subject.Handle,out var code)) return 1;
            var closed = Send("session/close").GetAwaiter().GetResult();
            if (closed.GetProperty("status").GetString()!="closed") return 1;
            File.WriteAllText("agent.json",JsonSerializer.Serialize(new { attempt=Session,actions,latencyMs,exitCode=code,transport="named-pipe" }));
            return 0;
        }
        finally
        {
            subject?.Dispose();
            proxy.DisposeAsync().AsTask().GetAwaiter().GetResult();
        }
    }
}
