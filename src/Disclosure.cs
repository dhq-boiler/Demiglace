using System.Text;


record Disclosure(string Destination, bool Approved, int Revision);

sealed partial class Store
{
    // Only fixed diagnostic vocabulary may leave the inspection step. Free text is never forwarded.
    static readonly HashSet<string> AllowedLines = ["status=ok","status=error","status=timeout",
        "status=failed","status=passed","level=info","level=warning","level=error"];

    public object Inspect(Guid id,Guid actor,Guid file,Disclosure request)
    {
        Require(id,actor,"environment");
        var bytes=Download(id,actor,file);
        var meta=Meta(id,file);
        var policy=Rules(id);
        string? hold = request.Revision!=policy.Revision ? "policyChanged" :
            policy.Destination==null || request.Destination!=policy.Destination ? "destination" :
            !request.Approved ? "approval" :
            policy.Categories?.Contains(meta.Category)!=true ? "category" :
            meta.Category is "image" or "video" or "audio" ? "scopeUnverified" : null;
        var output=new List<string>();
        if (hold==null)
        {
            try
            {
                var text = new UTF8Encoding(false,true).GetString(bytes);
                using var reader = new StringReader(text);
                while (reader.ReadLine() is string line)
                {
                    if (string.IsNullOrWhiteSpace(line)) continue;
                    if (line.Length>256 || output.Count>=1000 || !AllowedLines.Contains(line))
                    {
                        hold="unverified";
                        break;
                    }
                    output.Add(line);
                }
                if (output.Count==0) hold="unverified";
            }
            catch (DecoderFallbackException) { hold="unverified"; }
        }
        var check=Guid.NewGuid();
        Save($"inspection/{id}/{file}/{check}",new {actor,at=DateTimeOffset.UtcNow,policy.Revision,hold});
        Log(id,actor,"file.inspect",file,hold??"allowed");
        return new { check, hold, sent=false, preview=hold==null ? output.Distinct().Order().ToArray() : [] };
    }
}

static partial class AccessApi
{
    static void MapProtection(RouteGroupBuilder group)
    {
        var routes=group.MapGroup("/{id:guid}/protection");
        routes.MapGet("/",(HttpContext c,Guid id)=> Results.Ok(Db(c).Inventory(id,Actor(c).Id)));
        routes.MapPut("/",(HttpContext c,Guid id,Policy policy)=>
            Results.Ok(Db(c).Configure(id,Actor(c).Id,policy)));
        routes.MapPost("/{file:guid}",(HttpContext c,Guid id,Guid file,Lifecycle input)=>{
            Db(c).Manage(id,Actor(c).Id,file,input);
            return Results.NoContent();
        });
        routes.MapPost("/{file:guid}/inspect",(HttpContext c,Guid id,Guid file,Disclosure request)=>
            Results.Ok(Db(c).Inspect(id,Actor(c).Id,file,request)));
    }
}

