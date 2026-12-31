using System.Security.Cryptography;

static partial class AccessApi
{
    // Encoding the entire HTML string at once reserves up to six times its size in the JSON writer.
    static IResult GuestPreviewResponse(string key,Guid token,string html)=>Results.Stream(async stream=>{
        var prefix=System.Text.Encoding.UTF8.GetBytes($"{{\"{key}\":\"{token}\",\"html\":\"");
        await stream.WriteAsync(prefix);
        for(int start=0;start<html.Length;)
        {
            int length=Math.Min(8192,html.Length-start);
            if(start+length<html.Length && char.IsHighSurrogate(html[start+length-1]))length--;
            var chunk=System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(html.Substring(start,length));
            await stream.WriteAsync(chunk.AsMemory(1,chunk.Length-2));
            start+=length;
        }
        await stream.WriteAsync("\"}"u8.ToArray());
    },"application/json; charset=utf-8");

    static void MapGuestAdmin(RouteGroupBuilder group)
    {
        var settings=group.MapGroup("/{id:guid}/guest");
        MapAiTransfer(group);
        MapGuestDocuments(settings);
        MapAutoTranslation(group,settings);
        settings.MapPost("/locales/{language}/auto-review",(HttpContext c,Guid id,string language,PublicationReviewEdit edit)=>
            Results.Ok(Db(c).ConfigurePublicationReview(id,Actor(c),language,edit)));
        settings.MapGet("/locales/{language}",(HttpContext c,Guid id,string language,string? key)=>
            Results.Ok(Db(c).LocaleSettings(id,Actor(c),language,key)));
        settings.MapPost("/locales/{language}",(HttpContext c,Guid id,string language,LocaleCommand command)=>
            Results.Ok(Db(c).LocaleSettings(id,Actor(c),language,input:command)));
        settings.MapGet("/",(HttpContext c,Guid id)=>Results.Ok(Db(c).GuestSettings(id,Actor(c))));
        settings.MapGet("/candidates",(HttpContext c,Guid id)=>Results.Ok(Db(c).GuestSettings(id,Actor(c),true)));
        settings.MapPost("/restrict/{issue:guid}",(HttpContext c,Guid id,Guid issue,GuestConfirm input)=>
            Results.Ok(Db(c).RestrictGuestIssue(id,Actor(c),issue,input)));
        settings.MapPost("/preview",(HttpContext c,Guid id,GuestPlan input)=>{
            var preview=Db(c).PreviewGuest(id,Actor(c),input);
            return GuestPreviewResponse("id",preview.Id,GuestHtml(preview.Json,Convert.ToBase64String(RandomNumberGenerator.GetBytes(24))));
        });
        settings.MapPost("/publish",(HttpContext c,Guid id,GuestConfirm input)=>
            Results.Ok(Db(c).ConfirmGuest(id,Actor(c),input,false)));
        settings.MapPost("/stop",(HttpContext c,Guid id,GuestConfirm input)=>
            Results.Ok(Db(c).ConfirmGuest(id,Actor(c),input,true)));
    }

    static void MapDogfooding(WebApplication app,SemaphoreSlim slots)
    {
        var visitor=new SemaphoreSlim(1);
        MapPage("/public-projects",null);
        foreach(var entry in Store.GuestPaths)MapPage(entry.Value,entry.Key);

        void MapPage(string path,Guid? project)=>app.MapMethods(path,["GET","HEAD"],async Task<IResult>(HttpContext c)=>{
            var headers=c.Response.Headers;
            headers.CacheControl="private, no-store";
            headers.XContentTypeOptions="nosniff";
            headers["Referrer-Policy"]="no-referrer";
            if(c.Request.Path.Value!=path || c.Request.QueryString.HasValue)return Results.NotFound();
            var nonce=Convert.ToBase64String(RandomNumberGenerator.GetBytes(24));
            headers["Content-Security-Policy"]=$"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src data:; font-src data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
            if(project==null)
            {
                headers.Vary="Accept";
                if(c.Request.Headers.Accept.ToString()!="application/json")
                    return Results.Content(DirectoryHtml(nonce),"text/html; charset=utf-8");
                if(Store.GuestPaths.Count==0)return Results.Json(Array.Empty<PublicCard>());
            }
            string? workspace=null;
            PublicCard[]? cards=null;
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
                        if(project is Guid id && HttpMethods.IsHead(c.Request.Method))
                        {
                            headers["X-Demiglace-List"]=store.PublicListStamp(id);
                            store.FinishAccess();
                            return Results.Content("","text/html; charset=utf-8");
                        }
                        if(project is Guid workspaceId)workspace=store.PublicWorkspace(workspaceId);
                        else cards=store.PublicProjects();
                        store.FinishAccess();
                    }
                    finally{slots.Release();}
                }
                finally{Gate.Release();}
            }
            catch(Denied error){return Results.StatusCode(error.Status==404?404:503);}
            finally{visitor.Release();}
            return workspace==null?Results.Json(cards):Results.Content(GuestHtml(workspace,nonce),"text/html; charset=utf-8");
        });
    }
}
