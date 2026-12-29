using System.Text.RegularExpressions;

record PublicCard(string Path,string Name,int Issues);

sealed partial class Store
{
    internal static readonly IReadOnlyDictionary<Guid,string> GuestPaths=ReadGuestPaths();
    static bool IsGuestProject(Guid project)=>GuestPaths.ContainsKey(project);

    static Dictionary<Guid,string> ReadGuestPaths()
    {
        var paths=new Dictionary<Guid,string>();
        if(Guid.TryParseExact(Environment.GetEnvironmentVariable("DG_PUBLIC_DOGFOODING_PROJECT"),"D",out var primary)
            && primary!=Guid.Empty)paths.Add(primary,"/public/dogfooding");

        var extra=Environment.GetEnvironmentVariable("DG_PUBLIC_WORKSPACES")??"";
        foreach(var pair in extra.Split(';',StringSplitOptions.RemoveEmptyEntries|StringSplitOptions.TrimEntries))
        {
            var parts=pair.Split('=',2);
            if(paths.Count>=16 || parts.Length!=2 || parts[0]=="dogfooding" ||
                !Regex.IsMatch(parts[0],@"\A[a-z][a-z0-9-]{0,39}\z") || Guid.TryParse(parts[0],out _) ||
                !Guid.TryParseExact(parts[1],"D",out var id) || id==Guid.Empty ||
                paths.ContainsValue("/public/"+parts[0]) || !paths.TryAdd(id,"/public/"+parts[0]))
                throw new InvalidOperationException("Invalid or duplicate DG_PUBLIC_WORKSPACES mapping.");
        }
        return paths;
    }

    public PublicCard[] PublicProjects()
    {
        // One-off publication links and the private project catalog are never directory entries.
        var cards=new List<PublicCard>();
        foreach(var (id,path) in GuestPaths)
        {
            if(ActiveGuestBook(id) is not {} book)continue;
            CheckGuestText(book.Name);
            cards.Add(new(path,book.Name,book.Items.Values.Count(row=>row.Ticket!=null)));
        }
        return cards.OrderBy(c=>c.Name,StringComparer.OrdinalIgnoreCase).ToArray();
    }
}

static partial class AccessApi
{
    static readonly Lazy<string> DirectoryTemplate=new(()=>
    {
        var assembly=typeof(AccessApi).Assembly;
        string Read(string name)=>GuestResource(assembly,name);
        return Read("PublicDirectory.html")
            .Replace("{{logo}}",GuestDataUrl(assembly,"demiglace-128.png","image/png"))
            .Replace("{{wordmark}}",GuestDataUrl(assembly,"parisienne.ttf","font/ttf"))
            .Replace("{{art}}",GuestDataUrl(assembly,"layers.svg","image/svg+xml"))
            .Replace("{{styles}}",Read("preferences.css")+"\n"+Read("public-directory.css"))
            .Replace("{{preferences}}",Read("preferences.js"))
            .Replace("{{script}}",Read("public-directory.js"));
    });

    static string DirectoryHtml(string nonce)=>DirectoryTemplate.Value.Replace("{{nonce}}",nonce);
}
