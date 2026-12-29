using System.Text.Json;
using System.Text.Json.Serialization;

record PublicCopy(string Source,string[] Parts);
record LocaleSource(string Key,string Stamp,string[] Parts,bool Allowed,int? Revision=null,bool NeedsConsent=false);
record LocaleRow(Guid Id,string Key,string Stamp,string Status="queued",string[]? Answer=null,Guid? Client=null,
    bool TranslationOnly=false);
record LocaleQueue(Guid Version,Guid Author,IssueAgent Agent,int Directory,int Membership,int Control,
    DateTimeOffset Until,LocaleRow[] Rows);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record LocaleCommand(string Action,int Revision,Guid Version,bool Confirmed,string[] Keys,
    IssueAgent? Agent=null,string[]? TranslationOnlyKeys=null);

sealed partial class Store
{
    static readonly string[] PublicLanguages=["en"];
    static string LocalePath(Guid project,string language)
    {
        if(!PublicLanguages.Contains(language))throw new Denied(404);
        return $"{GuestRoot(project)}/locale/{language}";
    }

    static string TicketKey(int number)=>"issue-"+number;
    static string DocumentKey(string kind)=>"doc-"+kind;
    static string TicketStamp(GuestTicket row)=>Hash(JsonSerializer.SerializeToUtf8Bytes(new {row.Title,row.Body}));

    static Dictionary<string,Dictionary<string,PublicCopy>>? CurrentCopies(GuestBook book)
    {
        if(book.Locales==null)return null;
        var stamps=book.Items.Values.Where(x=>x.Ticket!=null).ToDictionary(x=>TicketKey(x.Number),x=>TicketStamp(x.Ticket!));
        foreach(var pin in book.Documents??[])stamps[DocumentKey(pin.Kind)]=pin.Digest;
        var valid=new Dictionary<string,Dictionary<string,PublicCopy>>();
        foreach(var (lang,entries) in book.Locales)
        {
            var current=entries.Where(x=>stamps.GetValueOrDefault(x.Key)==x.Value.Source).ToDictionary();
            if(current.Count>0 && PublicLanguages.Contains(lang))valid.Add(lang,current);
        }
        return valid.Count==0?null:valid;
    }

    static Dictionary<string,Dictionary<string,string[]>>? VisibleTranslations(GuestBook book)=>
        CurrentCopies(book)?.ToDictionary(x=>x.Key,x=>x.Value.ToDictionary(y=>y.Key,y=>y.Value.Parts));

    Dictionary<string,LocaleSource> LocaleSources(Guid project,GuestBook book)
    {
        var all=new Dictionary<string,LocaleSource>();
        foreach(var doc in PublishedDocuments(project,book)??[])
        {
            var key=DocumentKey(doc.Kind);
            all[key]=new(key,GuestDocumentDigest(doc),doc.Chapters,!UntrustedText.Unsafe(doc.Chapters),doc.Revision);
        }
        foreach(var row in book.Items.Values.OrderByDescending(x=>x.Number))
        {
            if(row.Ticket is not {} item)continue;
            var key=TicketKey(item.Number);
            string[] parts=string.IsNullOrWhiteSpace(item.Body)?[item.Title]:[item.Title,item.Body];
            var safe=!UntrustedText.Unsafe(parts);
            all[key]=new(key,TicketStamp(item),parts,row.Ai!=null && safe,NeedsConsent:row.Ai==null && safe);
        }
        return all;
    }

    // A one-request grant never goes into GuestRecord.Ai, which authorizes other agents and private fields.
    static bool MatchesTranslation(LocaleRow row,LocaleSource? source)=>
        source!=null && row.Stamp==source.Stamp && (row.TranslationOnly?source.NeedsConsent:source.Allowed);

    void ReconcileTranslations(Guid project,GuestBook book)
    {
        // Removing a source or a grant must invalidate pending work even if the same text is later republished.
        foreach(var language in PublicLanguages)
        {
            var path=LocalePath(project,language);
            if(ReadGuest<LocaleQueue>(path) is not {Rows.Length:>0} batch)continue;
            var sources=LocaleSources(project,book);
            var retained=batch.Rows.Where(r=>MatchesTranslation(r,sources.GetValueOrDefault(r.Key))).ToArray();
            if(retained.Length!=batch.Rows.Length)
                WriteGuest(path,batch with {Rows=retained,Version=Guid.NewGuid()});
        }
    }

    bool ActiveTranslation(Project p,LocaleQueue batch)=>
        batch.Until>DateTimeOffset.UtcNow && batch.Membership==p.Revision &&
        batch.Directory==Agents(p.Id).Revision && batch.Agent==Translator(p) &&
        DocumentReviewer(p,batch.Author,"manage") && DocumentReviewer(p,batch.Author,"read") &&
        (!batch.Rows.Any(r=>r.TranslationOnly)||IsGuestOwner(p,batch.Author)) &&
        DocumentReviewer(p,batch.Agent.Owner,"read") &&
        !Control(p.Id).Stopped && Control(p.Id).Revision==batch.Control;

    public object LocaleSettings(Guid id,Human actor,string language,string? key=null,LocaleCommand? input=null)
    {
        var path=LocalePath(id,language);
        var p=DocumentPublisher(id,actor);
        var canConsent=IsGuestOwner(p,actor.Id);
        var book=ActiveGuestBook(id)??throw new Denied(409);
        var sources=LocaleSources(id,book);
        var agent=Translator(p);
        var control=Control(id);
        var batch=ReadGuest<LocaleQueue>(path);
        var version=batch?.Version??Guid.Empty;
        var rows=batch?.Rows.ToDictionary(r=>r.Key)??[];
        var active=batch!=null&&ActiveTranslation(p,batch);
        var copies=CurrentCopies(book)??[];
        var published=copies.GetValueOrDefault(language)??[];
        if(input==null)
        {
            if(key!=null)
            {
                if(!sources.TryGetValue(key,out var source))throw new Denied(404);
                return new {version,book.Revision,source.Parts,answer=active?rows.GetValueOrDefault(key)?.Answer:null,
                    published=published.GetValueOrDefault(key)?.Parts};
            }
            return new {version,book.Revision,agent,control.Stopped,languages=PublicLanguages,until=batch?.Until,
                items=sources.Values.Select(s=>new {s.Key,s.Revision,title=s.Revision==null?s.Parts[0]:null,
                    s.Allowed,canConsent=canConsent&&s.NeedsConsent,published=published.ContainsKey(s.Key),
                    status=rows.TryGetValue(s.Key,out var r)?active?r.Status:"stale":"none"})};
        }
        if(!input.Confirmed||input.Keys is not {Length:>0} keys||keys.Length>500||
            keys.Any(k=>k==null||!sources.ContainsKey(k))||keys.Distinct().Count()!=keys.Length)throw new Denied(400);
        if(input.Revision!=book.Revision || input.Version!=version)throw new Denied(409);
        var limited=input.TranslationOnlyKeys??[];
        if(limited.Length>0)
        {
            if(!canConsent)throw new Denied(403);
            if(input.Action!="request" || limited.Length>keys.Length || limited.Distinct().Count()!=limited.Length ||
                limited.Any(k=>!keys.Contains(k)||!sources[k].NeedsConsent))throw new Denied(400);
        }
        switch(input.Action)
        {
            case "request":
                if(agent==null||input.Agent!=agent||control.Stopped||rows.Count!=0||
                    !DocumentReviewer(p,agent.Owner,"read")||keys.Any(k=>!sources[k].Allowed&&!limited.Contains(k)))throw new Denied(409);
                batch=new(Guid.NewGuid(),actor.Id,agent,Agents(id).Revision,p.Revision,control.Revision,
                    DateTimeOffset.UtcNow.AddHours(24),keys.Select(k=>new LocaleRow(Guid.NewGuid(),k,sources[k].Stamp,
                        TranslationOnly:limited.Contains(k))).ToArray());
                WriteGuest(path,batch);
                if(limited.Length>0)Log(id,actor.Id,"locale.translationOnly",id,
                    $"{language} {batch.Version} {agent.Name} {string.Join(',',limited)}");
                break;
            case "cancel":
            case "publish":
                if(batch==null || keys.Any(k=>!rows.ContainsKey(k)))throw new Denied(409);
                if(input.Action=="publish")
                {
                    if(!active)throw new Denied(409);
                    foreach(var k in keys)
                    {
                        var row=rows[k];
                        if(row.Status!="review"||row.Answer==null||!MatchesTranslation(row,sources[k]))
                            throw new Denied(409);
                        published[k]=new(row.Stamp,row.Answer);
                    }
                    copies[language]=published;
                }
                WriteGuest(path,batch with {Version=Guid.NewGuid(),Rows=batch.Rows.Where(r=>!keys.Contains(r.Key)).ToArray()});
                break;
            case "hide":
                foreach(var k in keys)if(!published.Remove(k))throw new Denied(409);
                break;
            default: throw new Denied(400);
        }
        if(input.Action is "publish" or "hide")
            SaveGuestChange(p,book with {Locales=copies},actor.Id,id,"guest.locale."+input.Action);
        var targets=input.Action=="publish"?string.Join(',',keys):keys[0];
        Log(id,actor.Id,"locale."+input.Action,id,$"{language} {keys.Length} {targets} {batch?.Version}");
        return LocaleSettings(id,actor,language);
    }

    object WorkOnTranslation(ClientKey client,string language,Guid? request,JsonElement body)
    {
        var id=client.Project;
        var path=LocalePath(id,language);
        var p=Require(id,client.Owner,"read");
        if(Translator(p)!=new IssueAgent(client.Owner,client.AgentName!))throw new Denied(403);
        var book=ActiveGuestBook(id)??throw new Denied(409);
        var batch=ReadGuest<LocaleQueue>(path);
        if(batch==null || batch.Rows.Length==0)return request==null?new {available=false}:throw new Denied(409);
        if(!ActiveTranslation(p,batch))throw new Denied(409);
        var row=batch.Rows.FirstOrDefault(r=>request==null?r.Status=="queued":r.Id==request);
        if(row==null)return request==null?new {available=false}:throw new Denied(409);
        var source=LocaleSources(id,book).GetValueOrDefault(row.Key);
        if(source==null||!MatchesTranslation(row,source))throw new Denied(409);
        void Update(LocaleRow next)
        {
            WriteGuest(path,batch with {Version=Guid.NewGuid(),Rows=batch.Rows.Select(x=>x.Id==row.Id?next:x).ToArray()});
            Log(id,client.Owner,"locale."+next.Status,id,$"{language} {next.Key} {next.Id}");
        }
        if(request==null)
        {
            Update(row with {Status="running",Client=client.Id});
            return new {available=true,requestId=row.Id,language,originals=source.Parts};
        }
        if(row.Status!="running"||row.Client!=client.Id)throw new Denied(409);
        var failed=body.TryGetProperty("failed",out var flag);
        if(failed==body.TryGetProperty("translations",out var parts))throw new Denied(400);
        if(failed)
        {
            if(flag.ValueKind!=JsonValueKind.True)throw new Denied(400);
            Update(row with {Status="failed"});
        }
        else
        {
            if(parts.ValueKind!=JsonValueKind.Array||parts.GetArrayLength()!=source.Parts.Length)throw new Denied(400);
            var values=new List<string>();
            foreach(var part in parts.EnumerateArray())
            {
                if(part.ValueKind!=JsonValueKind.String||part.GetString() is not {} text||
                    string.IsNullOrWhiteSpace(text))throw new Denied(400);
                UntrustedText.RequireSafe(text);
                if(source.Revision==null||row.Key=="doc-charter")CheckGuestText(text);
                else CheckDevelopmentText(text);
                values.Add(text);
            }
            Update(row with {Status="review",Answer=values.ToArray()});
        }
        return new {accepted=true};
    }
}
