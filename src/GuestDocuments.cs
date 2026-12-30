using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

record GuestDocument(string Kind,int Revision,string[] Chapters);
record GuestDocumentPin(string Kind,int Revision,int Source,bool Git,string Digest);
record GuestDocumentPreview(Guid Token,int Revision,int Membership,DateTimeOffset Until,GuestDocumentPin Pin);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record GuestDocumentEdit(int Revision,Guid? Preview=null);
record GuestPayload(string Name,bool Posting,object Flow,IEnumerable<GuestTicket> Items,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] GuestDocument[]? Documents,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] Dictionary<string,Dictionary<string,string[]>>? Translations);

sealed partial class Store
{
    static string[] GuestKinds=>["charter",..DocumentKinds];

    Project DocumentPublisher(Guid id,Human actor)
    {
        if(!IsGuestProject(id))throw new Denied(404);
        var p=Require(id,actor.Id,"manage");
        if(!DocumentReviewer(p,actor.Id,"read"))throw new Denied(403);
        return p;
    }

    DocumentVersion GuestSource(Guid project,string kind)
    {
        if(!GuestKinds.Contains(kind))throw new Denied(404);
        if(kind=="charter")
        {
            var version=Count(CharterKey(project));
            return new(kind,version,version);
        }
        return DocumentIndex(project).Current.Single(v=>v.Kind==kind);
    }

    static readonly Regex InlineExample=new(@"`([^`\r\n]+)`",RegexOptions.NonBacktracking);
    static readonly Regex ExampleMethods=new(
        @"\A(?:GET|POST|PUT|DELETE|PATCH)(?: ?/ ?(?:GET|POST|PUT|DELETE|PATCH))* ",RegexOptions.NonBacktracking);
    static readonly Regex LocalExample=new(
        @"\A(?:https?://)?(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?/(?:health|api/(?:status|projects/dispatch))\z",
        RegexOptions.NonBacktracking);

    static bool IsDocumentExample(string code)
    {
        if(code is "http://" or "https://" or "www." or "/issue-images/" or "/api/" or "/projects/" or
            "t3-thread:" or "file:" or "![" or "<img" or "\"https://\" + Host == DG_PUBLIC_POSTING_ORIGIN")return true;
        var route=ExampleMethods.Replace(code,"");
        const string project="/api/projects/{id}/", integration="/api/integration/";
        // Published revisions must not depend on the set of live endpoints or accept concrete routing values.
        if(route.StartsWith(project,StringComparison.Ordinal))
            return route[project.Length..] is "accept?revision={n}" or "members" or "members/{name}" or
                "permissions/{action}" or "views/{view}" or "issues" or "issues/{issue}" or "issues/{issue}/tags" or
                "attachments" or "attachments/{file}" or "tags" or "issue-flow" or "dashboard" or
                "pmo/catalog" or "pmo/completions" or "pmo/intake" or "review-runner" or "cloud/quotes" or
                "cloud/quotes/{quote}" or "cloud/quotes/{quote}/billing" or "cloud/rates" or "cloud/reference-quotes" or
                "cloud/rehearsals" or "automation" or "clients" or "clients/{client}" or "pulls" or "moderation" or
                "audit/{revision}" or "guest/documents" or "documents" or "constitution";
        if(route.StartsWith(integration,StringComparison.Ordinal))
            return route[integration.Length..] is "*" or "constitution" or "document-impact" or "explanation" or
                "governance" or "work" or "judiciary" or "rechecks/(get|answer)" or "observation" or "replays" or
                "replays/{batch}/cancel" or "evidence" or "moderation/*" or "moderation/status" or "moderation/ban" or
                "moderation/unban" or "moderation/(status|ban|unban)";
        return route is "/projects/*" or "/api/status" or "/api/projects" or "/api/projects/*" or
            "/api/projects/catalog" or "/api/projects/session" or "/api/projects/dispatch" or
            "/api/projects/recovery-alerts" || LocalExample.IsMatch(route);
    }

    static void CheckDevelopmentText(string text)
    {
        // Never exempt a code span from secret scanning. Match examples before NFKC folds Japanese
        // punctuation into URL delimiters, then inspect all remaining text with the normal link policy.
        CheckPostText(text);
        static bool Adjacent(char c)
        {
            if(c=='：')return false;
            if(!char.IsAscii(c) && !char.IsSurrogate(c))c=c.ToString().Normalize(System.Text.NormalizationForm.FormKC)[0];
            return char.IsAsciiLetterOrDigit(c)||"`_./:@?=&%#-\\".Contains(c);
        }
        var checkedText=InlineExample.Replace(text,m=>{
            int end=m.Index+m.Length;
            if(m.Index>0&&Adjacent(text[m.Index-1]) || end<text.Length&&Adjacent(text[end]))return m.Value;
            return IsDocumentExample(m.Groups[1].Value) ? " " : m.Value;
        });
        if(PrivateReference.IsMatch(checkedText.Normalize(System.Text.NormalizationForm.FormKC)))throw new Denied(422);
    }

    // Resolve immutable approved sources locally. A newer Git head must never change a public revision.
    GuestDocument GuestDocumentAt(Guid id,DocumentVersion version)
    {
        var (kind,revision,source,git)=version;
        if(revision<1 || source<1 || !GuestKinds.Contains(kind))throw new Denied(409);
        string[] chapters;
        if(kind=="charter")
        {
            var charter=Charter(id,source);
            if(git || charter.Revision!=revision)throw new Denied(409);
            chapters=[charter.Principles];
        }
        else
        {
            var change=ChangeAt(id,source);
            if(change.Status!="approved" || !change.Changed.Contains(kind) ||
                change.Before.Single(x=>x.Kind==kind).Revision+1!=revision ||
                git!=(change.Git!=null) || git && string.IsNullOrEmpty(change.Git?.IntegratedCommit))throw new Denied(409);
            chapters=git?ChaptersAt(id,source,kind).Select(ch=>ch.Body).ToArray():[SourceAt(id,source,kind)];
        }
        if(chapters.Length==0 || chapters.All(string.IsNullOrWhiteSpace))throw new Denied(422);
        foreach(var text in chapters)
            if(kind=="charter")CheckGuestText(text);
            else CheckDevelopmentText(text);
        return new(kind,revision,chapters);
    }

    static string GuestDocumentDigest(GuestDocument doc)=>Hash(JsonSerializer.SerializeToUtf8Bytes(doc));
    GuestDocument[]? PublishedDocuments(Guid project,GuestBook book)
    {
        if(book.Documents is not {Length:>0} pins)return null;
        return pins.Select(pin=>{
            var result=GuestDocumentAt(project,new(pin.Kind,pin.Revision,pin.Source,pin.Git));
            if(GuestDocumentDigest(result)!=pin.Digest)throw new Denied(409);
            return result;
        }).ToArray();
    }

    public object GuestDocumentSettings(Guid id,Human actor)
    {
        var p=DocumentPublisher(id,actor);
        var book=GuestAt(id);
        bool live=GuestLive(p,book);
        return new {live,revision=book?.Revision??0,items=GuestKinds.Select(kind=>new {
            kind,current=GuestSource(id,kind).Revision,
            published=live?book!.Documents?.SingleOrDefault(v=>v.Kind==kind)?.Revision:null
        }).ToArray()};
    }

    static string DocumentPreviewKey(Guid id,Guid actor)=>$"{GuestRoot(id)}/document-preview/{actor}";

    public (Guid Token,string Json) PreviewGuestDocument(Guid id,Human actor,string kind,GuestDocumentEdit request)
    {
        var p=DocumentPublisher(id,actor);
        var book=ActiveGuestBook(id)??throw new Denied(409);
        if(request.Revision!=book.Revision || request.Preview!=null)throw new Denied(409);
        var version=GuestSource(id,kind);
        var doc=GuestDocumentAt(id,version);
        var pin=new GuestDocumentPin(kind,doc.Revision,version.Source,version.Git,GuestDocumentDigest(doc));
        var copy=new GuestDocumentPreview(Guid.NewGuid(),book.Revision,p.Revision,DateTimeOffset.UtcNow.AddMinutes(15),pin);
        var json=GuestJson(id,Flow(id),book with {Documents=[pin],Items=[]});
        Save(DocumentPreviewKey(id,actor.Id),copy);
        return (copy.Token,json);
    }

    public object ChangeGuestDocument(Guid id,Human actor,string kind,GuestDocumentEdit request,bool publish)
    {
        var p=DocumentPublisher(id,actor);
        var book=ActiveGuestBook(id)??throw new Denied(409);
        if(book.Revision!=request.Revision)throw new Denied(409);
        var source=GuestSource(id,kind);
        var pins=(book.Documents??[]).ToDictionary(d=>d.Kind);
        if(publish)
        {
            var preview=Load<GuestDocumentPreview>(DocumentPreviewKey(id,actor.Id))??throw new Denied(409);
            var pin=preview.Pin;
            if(preview.Token!=request.Preview || preview.Until<=DateTimeOffset.UtcNow ||
               preview.Revision!=book.Revision || preview.Membership!=p.Revision || pin.Kind!=kind ||
               source!=new DocumentVersion(kind,pin.Revision,pin.Source,pin.Git) ||
               GuestDocumentDigest(GuestDocumentAt(id,source))!=pin.Digest)throw new Denied(409);
            pins[kind]=pin;
        }
        else if(request.Preview!=null || !pins.ContainsKey(kind))throw new Denied(409);
        int revision=pins[kind].Revision;
        if(!publish)pins.Remove(kind);
        var next=book with {Documents=GuestKinds.Where(pins.ContainsKey).Select(k=>pins[k]).ToArray()};
        SaveGuestChange(p,next,actor.Id,id,$"guest.document.{(publish?"publish":"hide")}.{kind}.v{revision}");
        return GuestDocumentSettings(id,actor);
    }
}

static partial class AccessApi
{
    static void MapGuestDocuments(RouteGroupBuilder settings)
    {
        var group=settings.MapGroup("/documents");
        group.MapGet("/",(HttpContext c,Guid id)=>Results.Ok(Db(c).GuestDocumentSettings(id,Actor(c))));
        group.MapPost("/{kind}/preview",(HttpContext c,Guid id,string kind,GuestDocumentEdit input)=>{
            var (token,json)=Db(c).PreviewGuestDocument(id,Actor(c),kind,input);
            var html=GuestHtml(json,Convert.ToBase64String(RandomNumberGenerator.GetBytes(24)))
                .Replace("<body>",$"<body data-document=\"{kind}\">",StringComparison.Ordinal);
            return GuestPreviewResponse("token",token,html);
        });
        group.MapPost("/{kind}/publish",(HttpContext c,Guid id,string kind,GuestDocumentEdit input)=>
            Results.Ok(Db(c).ChangeGuestDocument(id,Actor(c),kind,input,true)));
        group.MapPost("/{kind}/hide",(HttpContext c,Guid id,string kind,GuestDocumentEdit input)=>
            Results.Ok(Db(c).ChangeGuestDocument(id,Actor(c),kind,input,false)));
    }
}
