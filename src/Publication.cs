using System.Net;
using System.Text;

[System.Text.Json.Serialization.JsonUnmappedMemberHandling(System.Text.Json.Serialization.JsonUnmappedMemberHandling.Disallow)]
record PublishedChoice(Guid Issue,int Revision,bool Title,bool State);
[System.Text.Json.Serialization.JsonUnmappedMemberHandling(System.Text.Json.Serialization.JsonUnmappedMemberHandling.Disallow)]
record PublicDraft(int Revision,string Heading,string Summary,DateTimeOffset Until,PublishedChoice[] Items);
[System.Text.Json.Serialization.JsonUnmappedMemberHandling(System.Text.Json.Serialization.JsonUnmappedMemberHandling.Disallow)]
record PublicConfirmation(int Revision,Guid Preview);
record PublicItem(string? Title,string? State);
record GalleryPreview(Guid Id,Guid Owner,Guid Term,DateTimeOffset Created,PublicDraft Draft,PublicItem[] Items);
record PublishedPage(int Revision,DateTimeOffset? Changed=null,Guid? Link=null,GalleryPreview? Content=null);

sealed partial class Store
{
    static string PagePath(Guid project)=>"publication/"+project;
    static string PreviewPath(Guid project,Guid user)=>$"publication-preview/{project}/{user}";
    PublishedPage PageAt(Guid project)=>Load<PublishedPage>(PagePath(project))??new(0);

    bool LiveEdition(Project p,GalleryPreview copy)=>
        p.Id!=DogfoodingProject &&
        copy.Draft.Until>DateTimeOffset.UtcNow && DocumentReviewer(p,copy.Owner,"po") &&
        TermFor(p.Id,copy.Owner,"access-owner")==copy.Term &&
        (copy.Draft.Items.Length==0 || p.Members[copy.Owner].Allows("read"));

    public object Publication(Guid id,Human actor)
    {
        var p=Require(id,actor.Id,"po");
        if(id==DogfoodingProject)return new {workspace=true,live=GuestLive(p,GuestAt(id)),canRead=p.Members[actor.Id].Allows("read")};
        var page=PageAt(id);
        var live=page.Content!=null && LiveEdition(p,page.Content);
        return new {page.Revision,page.Changed,live,canStop=page.Link!=null,
            link=live?"/public/"+page.Link:null,until=page.Content?.Draft.Until,
            canRead=p.Members[actor.Id].Allows("read"),limit=p.Members[actor.Id].Until};
    }

    PublicItem[] ProjectFields(Project p,Guid actor,PublicDraft input)
    {
        if(input.Revision!=PageAt(p.Id).Revision)throw new Denied(409);
        if(string.IsNullOrWhiteSpace(input.Heading) || input.Heading.Length>80 ||
            string.IsNullOrWhiteSpace(input.Summary) || input.Summary.Length>1600 ||
            input.Until<=DateTimeOffset.UtcNow || input.Until>p.Members[actor].Until ||
            input.Items is not {Length:<=20} || input.Items.Any(x=>x==null || !x.Title && !x.State) ||
            input.Items.Select(x=>x.Issue).Distinct().Count()!=input.Items.Length)throw new Denied(400);
        if(input.Items.Length!=0 && !p.Members[actor].Allows("read"))throw new Denied(403);
        var flow=Flow(p.Id);
        return input.Items.Select(x=>{
            var issue=GetIssue(p.Id,x.Issue);
            if(x.Revision!=issue.Revision)throw new Denied(409);
            return new PublicItem(x.Title?issue.Fields.Title:null,x.State?flow.Node(issue.State).Label:null);
        }).ToArray();
    }

    public object PreviewPublication(Guid id,Human actor,PublicDraft input)
    {
        var p=Require(id,actor.Id,"po");
        if(id==DogfoodingProject)throw new Denied(409);
        var items=ProjectFields(p,actor.Id,input);
        var preview=new GalleryPreview(Guid.NewGuid(),actor.Id,TermFor(id,actor.Id,"access-owner"),DateTimeOffset.UtcNow,input,items);
        Save(PreviewPath(id,actor.Id),preview);
        return new {preview.Id,html=PublicHtml(preview)};
    }

    public object ChangePublication(Guid id,Human actor,int revision,Guid? preview)
    {
        var p=Require(id,actor.Id,"po");
        var page=PageAt(id);
        if(revision!=page.Revision)throw new Denied(409);
        var next=new PublishedPage(checked(revision+1),DateTimeOffset.UtcNow);
        if(preview!=null)
        {
            var copy=Load<GalleryPreview>(PreviewPath(id,actor.Id))??throw new Denied(409);
            if(copy.Id!=preview || copy.Owner!=actor.Id || copy.Created.AddMinutes(15)<=DateTimeOffset.UtcNow ||
                !LiveEdition(p,copy) || !ProjectFields(p,actor.Id,copy.Draft).SequenceEqual(copy.Items))
                throw new Denied(409);
            var link=Guid.NewGuid();
            next=next with {Link=link,Content=copy};
            Save("publication-link/"+link,new GuidRef(id));
        }
        else if(page.Link==null)throw new Denied(409);
        Save(PagePath(id),next);
        Log(id,actor.Id,preview==null?"publication.stop":page.Link==null?"publication.publish":"publication.update",
            id,"v"+next.Revision+" / "+(next.Content?.Items.Length??0));
        return Publication(id,actor);
    }

    public string ReadPublishedPage(Guid link)
    {
        var id=Load<GuidRef>("publication-link/"+link)?.Id??throw new Denied(404);
        var page=PageAt(id);
        if(page.Link!=link || page.Content==null || Load<Project>("project/"+id) is not {} p ||
            !LiveEdition(p,page.Content))throw new Denied(404);
        // The live issue and project objects must never be passed to the anonymous renderer.
        return PublicHtml(page.Content);
    }

    static string PublicHtml(GalleryPreview copy)
    {
        var draft=copy.Draft;
        static string Escape(string text)=>WebUtility.HtmlEncode(text);
        var title=Escape(draft.Heading);
        var html=new StringBuilder($$"""
            <!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
            <meta name="robots" content="noindex,nofollow,noarchive"><title>{{title}} | Demiglace</title>
            <style>
            *{box-sizing:border-box}body{margin:0;background:#f4f8f6;color:#193d38;font:1rem/1.7 system-ui,sans-serif;overflow-wrap:anywhere}
            main{max-width:48rem;margin:auto;padding:clamp(1rem,5vw,3rem)}header{display:flex;justify-content:space-between;align-items:center;border-bottom:2px solid #166c5e;padding-bottom:.7rem;font-weight:700}
            h1{font-size:clamp(1.45rem,4vw,2.3rem);line-height:1.4;margin:1.4rem 0 .5rem}h2{font-size:1.1rem;margin-top:2rem}p{white-space:pre-wrap}
            ul{list-style:none;padding:0}li{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:.5rem;border:1px solid #cbded8;border-radius:.65rem;background:white;padding:.8rem 1rem;margin:.6rem 0}
            span{background:#d8eee8;color:#125046;font-weight:650;padding:.15rem .65rem;border-radius:.5rem}small,footer{color:#415d58;font-size:.88rem}footer{margin-top:2rem;border-top:1px solid #b5ccc5;padding-top:1rem}
            </style>
            <main><header>Demiglace<span>公開版・閲覧のみ</span></header><h1>{{title}}</h1>
            <small>版の作成 {{copy.Created.UtcDateTime:yyyy-MM-dd HH:mm}} UTC</small><p>{{Escape(draft.Summary)}}</p>
            """);
        if(copy.Items.Length!=0)
        {
            html.Append("<h2>公開された課題</h2><ul>");
            foreach(var item in copy.Items)
            {
                html.Append("<li>");
                if(item.Title!=null)html.Append("<strong>").Append(Escape(item.Title)).Append("</strong>");
                if(item.State!=null)html.Append("<span>").Append(Escape(item.State)).Append("</span>");
                html.Append("</li>");
            }
            html.Append("</ul>");
        }
        return html.Append("<footer>公開用に選んだ情報を掲載しています。参加にはログイン後の申請とプロダクトオーナーの承認が必要です。</footer></main></html>").ToString();
    }
}

static partial class AccessApi
{
    static void MapPublication(WebApplication app,RouteGroupBuilder group,SemaphoreSlim slots)
    {
        var routes=group.MapGroup("/{id:guid}/publication");
        routes.MapGet("/",(HttpContext c,Guid id)=>Results.Ok(Db(c).Publication(id,Actor(c))));
        routes.MapPost("/preview",(HttpContext c,Guid id,PublicDraft input)=>Results.Ok(Db(c).PreviewPublication(id,Actor(c),input)));
        routes.MapPost("/publish",(HttpContext c,Guid id,PublicConfirmation input)=>
            Results.Ok(Db(c).ChangePublication(id,Actor(c),input.Revision,input.Preview)));
        routes.MapPost("/stop",(HttpContext c,Guid id,JoinConfirmation input)=>
            Results.Ok(Db(c).ChangePublication(id,Actor(c),input.Revision,null)));
        app.MapGet("/public/{link:guid}",async Task<IResult>(HttpContext c,Guid link)=>{
            var headers=c.Response.Headers;
            headers.CacheControl="private, no-store";
            headers.XContentTypeOptions="nosniff";
            headers["Referrer-Policy"]="no-referrer";
            headers["Content-Security-Policy"]="default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
            if(!await Gate.WaitAsync(1000,c.RequestAborted))return Results.StatusCode(503);
            try
            {
                if(!await slots.WaitAsync(100,c.RequestAborted))return Results.StatusCode(503);
                try
                {
                    using var store=new Store();
                    store.BeginAccess();
                    var html=store.ReadPublishedPage(link);
                    store.FinishAccess();
                    return Results.Content(html,"text/html; charset=utf-8");
                }
                catch(Denied){return Results.Text("このページは公開されていません。",statusCode:404);}
                finally{slots.Release();}
            }
            finally{Gate.Release();}
        });
    }
}
