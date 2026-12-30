using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.RegularExpressions;

static partial class AccessApi
{
    // Anonymous workspaces cannot request member assets. Sandboxed previews cannot fetch anything.
    static readonly Lazy<(string Code,string Hash)> GuestEngine = new(() =>
    {
        var resources = typeof(AccessApi).Assembly;
        using var bytes = new MemoryStream();
        using (var gzip = new GZipStream(bytes, CompressionLevel.SmallestSize, leaveOpen:true))
        {
            using var adapter = GuestStream(resources, "GuestDiagramFrame.js");
            using var engine = GuestStream(resources, "ponkotsu_mermaid.min.js");
            using var renderer = GuestStream(resources, "ponkotsu_diagram_frame.js");
            adapter.CopyTo(gzip);
            gzip.Write("\n;\n"u8);
            engine.CopyTo(gzip);
            gzip.Write("\n;\n"u8);
            renderer.CopyTo(gzip);
        }
        var packed = bytes.ToArray();
        return (Convert.ToBase64String(packed), Convert.ToBase64String(SHA256.HashData(packed)));
    });

    static readonly Lazy<string> GuestTemplate = new(() =>
    {
        var resources = typeof(AccessApi).Assembly;
        var css = GuestResource(resources, "workspace.css").Replace("wordmarks/parisienne.ttf",
            GuestDataUrl(resources, "parisienne.ttf", "font/ttf"), StringComparison.Ordinal);
        return Regex.Replace(GuestResource(resources, "GuestWorkspace.html"),
            @"\{\{(styles|preferences|script|logo)\}\}", token => token.Groups[1].Value switch
            {
                "styles" => string.Join('\n', GuestResource(resources, "members.css"), css,
                    GuestResource(resources, "dark.css"), GuestResource(resources, "preferences.css"),
                    GuestResource(resources, "GuestWorkspace.css"), GuestResource(resources, "GuestPosting.css"),
                    GuestResource(resources, "document-outline.css")),
                "preferences" => GuestResource(resources, "preferences.js"),
                "script" => string.Join('\n', GuestResource(resources, "marked.umd.js"),
                    GuestResource(resources, "GuestDiagrams.js"), GuestResource(resources, "GuestMarkdown.js"), GuestResource(resources, "GuestPosting.js"), GuestResource(resources, "timeline-tags.js"),
                    GuestResource(resources, "document-outline.js"), GuestResource(resources, "GuestWorkspace.js")),
                "logo" => GuestDataUrl(resources, "demiglace-128.png", "image/png"),
                _ => throw new InvalidOperationException()
            });
    });

    internal static string PublicStamp(string json) =>
        Convert.ToHexString(SHA256.HashData(System.Runtime.InteropServices.MemoryMarshal.AsBytes(json.AsSpan())));

    static string GuestHtml(string json, string nonce) =>
        Regex.Replace(GuestTemplate.Value, @"\{\{(nonce|data|engine|hash|stamp)\}\}", token => token.Groups[1].Value switch
        {
            "stamp" => PublicStamp(json),
            "nonce" => nonce,
            "data" => json,
            "hash" => GuestEngine.Value.Hash,
            "engine" => json.Contains("mermaid", StringComparison.OrdinalIgnoreCase) ? GuestEngine.Value.Code : "",
            _ => throw new InvalidOperationException()
        });

    static Stream GuestStream(Assembly resources, string name) =>
        resources.GetManifestResourceStream(name) ?? throw new InvalidOperationException($"Missing guest asset {name}");

    static string GuestResource(Assembly resources, string name)
    {
        using var reader = new StreamReader(GuestStream(resources, name));
        return reader.ReadToEnd();
    }

    static string GuestDataUrl(Assembly resources, string name, string mediaType)
    {
        using var source = GuestStream(resources, name);
        using var buffer = new MemoryStream();
        source.CopyTo(buffer);
        return $"data:{mediaType};base64,{Convert.ToBase64String(buffer.ToArray())}";
    }
}
