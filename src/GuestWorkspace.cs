using System.Reflection;
using System.Text.RegularExpressions;

static partial class AccessApi
{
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
                    GuestResource(resources, "GuestWorkspace.css"), GuestResource(resources, "GuestPosting.css")),
                "preferences" => GuestResource(resources, "preferences.js"),
                "script" => string.Join('\n', GuestResource(resources, "marked.umd.js"),
                    GuestResource(resources, "GuestMarkdown.js"), GuestResource(resources, "GuestPosting.js"), GuestResource(resources, "timeline-tags.js"), GuestResource(resources, "GuestWorkspace.js")),
                "logo" => GuestDataUrl(resources, "demiglace-128.png", "image/png"),
                _ => throw new InvalidOperationException()
            });
    });

    static string GuestHtml(string json, string nonce) =>
        Regex.Replace(GuestTemplate.Value, @"\{\{(nonce|data)\}\}", token =>
            token.Groups[1].Value == "nonce" ? nonce : json);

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
