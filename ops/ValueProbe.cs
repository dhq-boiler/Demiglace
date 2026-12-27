using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Markup;
using System.Windows.Media;
using vara.Services.AiAgent;
using vara.Services.Ipc;

class Probe
{
    [STAThread]
    static void Main()
    {
        var app = new Application();
        var handler = new IpcRequestHandler();
        var executor = new AiToolExecutor(handler, new MemoryToolHandler());
        var name = executor.GetToolDefinitions().Single(t => t.Name.StartsWith("connections")).Name;
        var response = executor.ExecuteToolAsync("connections_createByName", "{}").GetAwaiter().GetResult();
        Console.WriteLine(JsonSerializer.Serialize(new {
            scroll = LoadStyles(),
            theme = new[] { Render("FileIn"), Render("FileOut") },
            output = new[] { Run(new DeviceAudioSource(), true), Run(new ProcessAudioSource(), false) },
            tools = new { name, routed = response == "true" && handler.Action == "connections.createByName" }
        }));
    }

    static string LoadStyles()
    {
        try
        {
            var styles = (ResourceDictionary)XamlReader.Parse(File.ReadAllText("styles.txt"));
            var style = (Style)styles[typeof(ScrollBar)];
            var bar = new ScrollBar { Style = style };
            bar.Measure(new Size(32, 100));
            return style.TargetType == typeof(ScrollBar) ? "loaded" : "unexpected";
        }
        catch (XamlParseException ex) when (ex.GetBaseException() is ArgumentException cause &&
                                           cause.Message.Contains("ScrollBar"))
        {
            return "duplicate";
        }
    }

    static bool Render(string key)
    {
        var label = (Label)XamlReader.Parse(File.ReadAllText(key + ".txt"));
        label.DataContext = new { FileName = new { Value = "probe.wav" }, FilePath = new { Value = "probe.wav" } };
        bool matches = true;
        foreach (var brush in new[] { Brushes.Cyan, Brushes.Orange })
        {
            label.Resources["ControlDefaultForeground"] = brush;
            label.Measure(new Size(250, 48));
            label.Arrange(new Rect(0, 0, 250, 48));
            label.UpdateLayout();
            if (!Equals(label.Content, "probe.wav")) throw new Exception("Unbound label");
            matches &= label.Foreground == brush;
        }
        return matches;
    }

    static bool Run(AudioSource source, bool host)
    {
        var sink = new DeviceAudioDestination();
        var audioPipeline = new { Source = source, Destination = (object)sink, IsHost = host };
        // HISTORICAL_BRANCH
        if (!source.Captured) throw new Exception("No capture");
        return sink.Host == host;
    }
}

class AudioSource
{
    public bool Captured;
    public void StartCapture(bool reset) => Captured = !reset;
}
class ProcessAudioSource : AudioSource {}
class DeviceAudioSource : AudioSource {}
class DeviceAudioDestination
{
    public bool? Host;
    public void StartOutput(bool reset, bool host) { if (!reset) Host = host; }
}

namespace vara.Shared.Ipc
{
    record IpcRequest { public string Action { get; init; } public JsonElement? Params { get; init; } }
}

namespace vara.Services.Ipc
{
    class IpcRequestHandler
    {
        public string Action;
        public ToolDefinition[] GetActionMetadata() => [new() { Name = "connections.createByName" }];
        public Task<(JsonElement? Data, string Error)> HandleAsync(vara.Shared.Ipc.IpcRequest request)
        {
            Action = request.Action;
            return Task.FromResult<(JsonElement?, string)>((JsonSerializer.SerializeToElement(true), null));
        }
    }
    class ToolDefinition
    {
        public string Name, Description, ParametersJsonSchema;
    }
    class MemoryToolHandler
    {
        public string RememberDevicePurpose(params string[] args) => throw new NotSupportedException();
        public string RememberAppContext(params string[] args) => throw new NotSupportedException();
        public string RememberPreference(params string[] args) => throw new NotSupportedException();
        public string RecallMemories(params string[] args) => throw new NotSupportedException();
    }
}
