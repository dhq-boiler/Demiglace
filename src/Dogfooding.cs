using System.Net;
using System.Security.Cryptography;
using System.Text;

sealed partial class Store
{
    internal static readonly Guid DogfoodingProject=
        Guid.TryParseExact(Environment.GetEnvironmentVariable("DG_PUBLIC_DOGFOODING_PROJECT"),"D",out var id)
            ?id:Guid.Empty;

    public List<PublicItem> DogfoodingItems(Guid project)
    {
        if(Load<Project>("project/"+project)?.Id!=project)throw new Denied(404);
        var flow=Flow(project);
        var count=Count($"count/{project}");
        List<PublicItem> items=[];
        for(int page=0;items.Count<count;page++)
        {
            var rows=Load<List<IssueRef>>($"refs/{project}/{page}")??throw new Denied(503);
            if(rows.Count!=Math.Min(PageSize,count-items.Count))throw new Denied(503);
            foreach(var row in rows)
            {
                var summary=row.Revision==0?Summary(GetIssue(project,row.Id)):row;
                items.Add(new(summary.Title,flow.Node(summary.State).Label));
            }
        }
        items.Reverse();
        return items;
    }
}

static partial class AccessApi
{
    static string DogfoodingAsset(string name)
    {
        using var stream=typeof(AccessApi).Assembly.GetManifestResourceStream(name)!;
        using var reader=new StreamReader(stream);
        return reader.ReadToEnd();
    }

    static void MapDogfooding(WebApplication app,SemaphoreSlim slots)
    {
        const string path="/public/dogfooding";
        var project=Store.DogfoodingProject;
        if(project==Guid.Empty)return;
        var template=DogfoodingAsset("Dogfooding.html")
            .Replace("/*preferences.css*/",DogfoodingAsset("preferences.css"))
            .Replace("/*preferences.js*/",DogfoodingAsset("preferences.js"));
        var visitor=new SemaphoreSlim(1);
        app.MapMethods(path,["GET","HEAD"],async Task<IResult>(HttpContext c)=>{
            var headers=c.Response.Headers;
            headers.CacheControl="private, no-store";
            headers.XContentTypeOptions="nosniff";
            headers["Referrer-Policy"]="no-referrer";
            if(c.Request.Path.Value!=path || c.Request.QueryString.HasValue)return Results.NotFound();
            List<PublicItem> items;
            // Anonymous requests must not queue ahead of member writes.
            if(!visitor.Wait(0))return Results.StatusCode(503);
            try
            {
                if(!await Gate.WaitAsync(500,c.RequestAborted))return Results.StatusCode(503);
                try
                {
                    if(!await slots.WaitAsync(100,c.RequestAborted))return Results.StatusCode(503);
                    try
                    {
                        using var store=new Store();
                        store.BeginAccess();
                        items=store.DogfoodingItems(project);
                        store.FinishAccess();
                    }
                    finally{slots.Release();}
                }
                finally{Gate.Release();}
            }
            catch(Denied error){return Results.StatusCode(error.Status==404?404:503);}
            finally{visitor.Release();}

            var nonce=Convert.ToBase64String(RandomNumberGenerator.GetBytes(24));
            headers["Content-Security-Policy"]=$"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
            var rows=new StringBuilder();
            foreach(var item in items)
            {
                rows.Append("<li><bdi>").Append(WebUtility.HtmlEncode(item.Title))
                    .Append("</bdi><span>").Append(WebUtility.HtmlEncode(item.State)).Append("</span></li>");
            }
            // Insert escaped user content last so it never participates in template substitution.
            return Results.Content(template.Replace("{{nonce}}",nonce).Replace("<!--rows-->",rows.ToString()),
                "text/html; charset=utf-8");
        });
    }
}
