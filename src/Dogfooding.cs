using System.Security.Cryptography;

sealed partial class Store
{
    internal static readonly Guid DogfoodingProject=
        Guid.TryParseExact(Environment.GetEnvironmentVariable("DG_PUBLIC_DOGFOODING_PROJECT"),"D",out var id)
            ?id:Guid.Empty;
}

static partial class AccessApi
{
    static void MapGuestAdmin(RouteGroupBuilder group)
    {
        var settings=group.MapGroup("/{id:guid}/guest");
        settings.MapGet("/",(HttpContext c,Guid id)=>Results.Ok(Db(c).GuestSettings(id,Actor(c))));
        settings.MapGet("/candidates",(HttpContext c,Guid id)=>Results.Ok(Db(c).GuestSettings(id,Actor(c),true)));
        settings.MapPost("/restrict/{issue:guid}",(HttpContext c,Guid id,Guid issue,GuestConfirm input)=>
            Results.Ok(Db(c).RestrictGuestIssue(id,Actor(c),issue,input)));
        settings.MapPost("/preview",(HttpContext c,Guid id,GuestPlan input)=>{
            var preview=Db(c).PreviewGuest(id,Actor(c),input);
            return Results.Ok(new {preview.Id,html=GuestHtml(preview.Json,Convert.ToBase64String(RandomNumberGenerator.GetBytes(24)))});
        });
        settings.MapPost("/publish",(HttpContext c,Guid id,GuestConfirm input)=>
            Results.Ok(Db(c).ConfirmGuest(id,Actor(c),input,false)));
        settings.MapPost("/stop",(HttpContext c,Guid id,GuestConfirm input)=>
            Results.Ok(Db(c).ConfirmGuest(id,Actor(c),input,true)));
    }

    static void MapDogfooding(WebApplication app,SemaphoreSlim slots)
    {
        const string path="/public/dogfooding";
        var project=Store.DogfoodingProject;
        if(project==Guid.Empty)return;
        var visitor=new SemaphoreSlim(1);
        app.MapMethods(path,["GET","HEAD"],async Task<IResult>(HttpContext c)=>{
            var headers=c.Response.Headers;
            headers.CacheControl="private, no-store";
            headers.XContentTypeOptions="nosniff";
            headers["Referrer-Policy"]="no-referrer";
            if(c.Request.Path.Value!=path || c.Request.QueryString.HasValue)return Results.NotFound();
            string json;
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
                        json=store.PublicWorkspace(project);
                        store.FinishAccess();
                    }
                    finally{slots.Release();}
                }
                finally{Gate.Release();}
            }
            catch(Denied error){return Results.StatusCode(error.Status==404?404:503);}
            finally{visitor.Release();}
            var nonce=Convert.ToBase64String(RandomNumberGenerator.GetBytes(24));
            headers["Content-Security-Policy"]=$"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src data:; font-src data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
            return Results.Content(GuestHtml(json,nonce),"text/html; charset=utf-8");
        });
    }
}
