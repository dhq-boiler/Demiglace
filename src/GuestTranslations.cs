using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

record PublicCopy(string Source,string[] Parts,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingDefault)] bool Automatic=false,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingDefault)] bool Reviewed=false);
record LocaleSource(string Key,string Stamp,string[] Parts,bool Allowed,int? Revision=null,bool NeedsConsent=false,
    DateTimeOffset? CommentAt=null,bool Restricted=false)
{
    public bool LocalOnly=>!Allowed&&!NeedsConsent;
}
record LocaleRow(Guid Id,string Key,string Stamp,string Status="queued",string[]? Answer=null,Guid? Client=null,
    bool TranslationOnly=false,bool Local=false,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] string? AutoHold=null);
record LocaleQueue(Guid Version,Guid Author,IssueAgent? Agent,int Directory,int Membership,int Control,
    DateTimeOffset Until,LocaleRow[] Rows);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record LocaleCommand(string Action,int Revision,Guid Version,bool Confirmed,string[] Keys,
    IssueAgent? Agent=null,string[]? TranslationOnlyKeys=null,Dictionary<string,string[]>? Drafts=null,int? ReviewRevision=null);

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

    const string ProjectNameKey="project-name";
    static string NameStamp(GuestBook book)=>Hash(JsonSerializer.SerializeToUtf8Bytes(book.Name));

    static IEnumerable<LocaleSource> WorkspaceSources(GuestBook book,IssueFlow flow)
    {
        if(book.Owner==Guid.Empty)yield break;
        yield return new(ProjectNameKey,NameStamp(book),[book.Name],false,NeedsConsent:true);
        var labels=new HashSet<string>(StringComparer.Ordinal);
        foreach(var row in book.Items.Values.OrderByDescending(x=>x.Number))
        {
            if(row.Ticket is not {} item)continue;
            string[] parts=string.IsNullOrWhiteSpace(item.Body)?[item.Title]:[item.Title,item.Body];
            yield return new(TicketKey(item.Number),TicketStamp(item),parts,row.Ai!=null,NeedsConsent:row.Ai==null);
            // An ordinal in the full timeline would shift when a PO withdraws an earlier comment.
            var occurrences=new Dictionary<long,int>();
            foreach(var e in item.Events.OrderBy(e=>e.Time))
            {
                if(e.Kind=="step")
                {
                    if(e.Before!=null)labels.Add(e.Before);
                    if(e.After!=null)labels.Add(e.After);
                }
                if(e.Kind!="comment")continue;
                long ms=e.Time.ToUnixTimeMilliseconds();
                int n=occurrences.GetValueOrDefault(ms);
                occurrences[ms]=n+1;
                if(string.IsNullOrWhiteSpace(e.Text))continue;
                var key=$"comment-{item.Number}-{ms}"+(n==0?"":$"-{n}");
                var stamp=Hash(JsonSerializer.SerializeToUtf8Bytes(new {item.Number,e.Time,e.Text}));
                yield return new(key,stamp,[e.Text],false,NeedsConsent:true,CommentAt:e.Time);
            }
        }
        if(!book.Items.Values.Any(row=>row.Ticket!=null))yield break;
        foreach(var node in flow.Nodes)labels.Add(node.Label);
        foreach(var label in labels)
        {
            if(label is "未対応" or "対応中" or "確認待ち" or "レビュー待ち" or "レビュー中（AI）" or "レビュー中（人間）" or "完了")continue;
            // Historical events carry public labels only. Keying by internal node ID would also expose private IDs.
            var key="state-"+Convert.ToHexString(System.Text.Encoding.UTF8.GetBytes(label));
            yield return new(key,Hash(JsonSerializer.SerializeToUtf8Bytes(new {book.Flow,label})),[label],false,NeedsConsent:true);
        }
    }

    static Dictionary<string,Dictionary<string,PublicCopy>>? CurrentCopies(GuestBook book,IssueFlow flow)
    {
        if(book.Locales==null)return null;
        var stamps=WorkspaceSources(book,flow).ToDictionary(x=>x.Key,x=>x.Stamp);
        foreach(var pin in book.Documents??[])stamps[DocumentKey(pin.Kind)]=pin.Digest;
        var valid=new Dictionary<string,Dictionary<string,PublicCopy>>();
        foreach(var (lang,entries) in book.Locales)
        {
            var current=entries.Where(x=>stamps.GetValueOrDefault(x.Key)==x.Value.Source).ToDictionary();
            if(current.Count>0 && PublicLanguages.Contains(lang))valid.Add(lang,current);
        }
        return valid.Count==0?null:valid;
    }

    static Dictionary<string,Dictionary<string,string[]>>? VisibleTranslations(Dictionary<string,Dictionary<string,PublicCopy>>? copies)=>
        copies?.ToDictionary(x=>x.Key,x=>x.Value.ToDictionary(y=>y.Key,y=>y.Value.Parts));

    // Public text can predate the translation policy. A Japanese character beside a GUID is
    // a word character, so checking word boundaries would let identifiers reach the translator.
    static readonly Regex TranslationIdentifier=new(GuestGuidPattern,
        RegexOptions.IgnoreCase|RegexOptions.CultureInvariant|RegexOptions.NonBacktracking);

    static bool TranslationBlocked(string[] parts)=>UntrustedText.Unsafe(parts) ||
        parts.Any(text=>TranslationIdentifier.IsMatch(text.Normalize(System.Text.NormalizationForm.FormKC)));

    Dictionary<string,LocaleSource> LocaleSources(Guid project,GuestBook book,string? only=null)
    {
        var all=new Dictionary<string,LocaleSource>();
        if(only==null||only.StartsWith("doc-",StringComparison.Ordinal))
        {
            foreach(var doc in PublishedDocuments(project,book)??[])
            {
                var key=DocumentKey(doc.Kind);
                if(only!=null&&key!=only)continue;
                all[key]=new(key,GuestDocumentDigest(doc),doc.Chapters,!TranslationBlocked(doc.Chapters),doc.Revision);
            }
            if(only!=null)return all;
        }
        var policy=AiPolicy(project);
        var active=policy.Mode=="public" && Load<Project>($"project/{project}") is {} p &&
            GuestLive(p,book) && ActivePublicRule(p,policy,book);
        var owners=book.Items.Where(x=>x.Value.Ticket!=null).ToDictionary(x=>x.Value.Number);
        foreach(var source in WorkspaceSources(book,Flow(project)))
        {
            if(only!=null&&source.Key!=only)continue;
            var candidate=source;
            if(source.Key.StartsWith("issue-") || source.Key.StartsWith("comment-"))
            {
                var row=owners[int.Parse(source.Key.Split('-')[1])];
                candidate=source with {Restricted=DeniesAi(policy,row.Key)};
                if(active && source.NeedsConsent && source.CommentAt==null &&
                    PublicEligibility(GetIssue(project,row.Key),row.Value)=="eligible")
                    candidate=candidate with {Allowed=true,NeedsConsent=false};
            }
            all[source.Key]=TranslationBlocked(source.Parts)?candidate with {Allowed=false,NeedsConsent=false}:candidate;
            if(only!=null)break;
        }
        return all;
    }

    // A one-request grant never goes into GuestRecord.Ai, which authorizes other agents and private fields.
    static bool MatchesTranslation(LocaleRow row,LocaleSource? source)=>
        source!=null && row.Stamp==source.Stamp &&
        (row.Local?source.LocalOnly:row.TranslationOnly?source.NeedsConsent||source.Allowed:source.Allowed);

    void ReconcileTranslations(Guid project,GuestBook book)
    {
        // Removing a source or a grant must invalidate pending work even if the same text is later republished.
        foreach(var language in PublicLanguages)
        {
            var path=LocalePath(project,language);
            if(ReadGuest<LocaleQueue>(path) is not {Rows.Length:>0} batch)continue;
            var sources=LocaleSources(project,book);
            var retained=batch.Rows.Where(row=>{
                var source=sources.GetValueOrDefault(row.Key);
                if(source==null || source.Stamp!=row.Stamp)return false;
                if(row.Status=="stopped" || row.Status=="review" && row.Answer!=null && source.Restricted)return true;
                return MatchesTranslation(row,source);
            }).ToArray();
            if(retained.Length!=batch.Rows.Length)
                WriteGuest(path,batch with {Rows=retained,Version=Guid.NewGuid()});
        }
    }

    bool ActiveTranslation(Project p,LocaleQueue batch)=>
        batch.Until>DateTimeOffset.UtcNow && batch.Membership==p.Revision &&
        DocumentReviewer(p,batch.Author,"manage") && DocumentReviewer(p,batch.Author,"read") &&
        (!batch.Rows.Any(r=>r.TranslationOnly||r.Local)||IsGuestOwner(p,batch.Author)) &&
        (batch.Agent==null?batch.Rows.All(r=>r.Local):(batch.Directory==Agents(p.Id).Revision &&
            batch.Agent==Translator(p) && DocumentReviewer(p,batch.Agent.Owner,"read"))) &&
        !Control(p.Id).Stopped && Control(p.Id).Revision==batch.Control;

    // Transfer consent and the lifetime of an already submitted translation are independent.
    void StopLocaleTransfers(Guid project, GuestBook book, bool all)
    {
        Dictionary<string,LocaleSource>? sources=null;
        foreach(var language in PublicLanguages)
        {
            var path=LocalePath(project,language);
            if(ReadGuest<LocaleQueue>(path) is not {Rows.Length:>0} batch)continue;
            bool changed=false;
            for(var i=0;i<batch.Rows.Length;i++)
            {
                var row=batch.Rows[i];
                if(row.Status is not ("queued" or "running"))continue;
                if(!all)
                {
                    sources??=LocaleSources(project,book);
                    var source=sources.GetValueOrDefault(row.Key);
                    if(source is {Restricted:false} && MatchesTranslation(row,source))continue;
                }
                batch.Rows[i]=row with {Status="stopped",Client=null};
                changed=true;
            }
            if(changed)WriteGuest(path,batch with {Version=Guid.NewGuid()});
        }
    }

    public object LocaleSettings(Guid id,Human actor,string language,string? key=null,LocaleCommand? input=null)
    {
        var path=LocalePath(id,language);
        var p=DocumentPublisher(id,actor);
        var canConsent=IsGuestOwner(p,actor.Id);
        var book=ActiveGuestBook(id)??throw new Denied(409);
        var sources=LocaleSources(id,book,key);
        var agent=Translator(p);
        var control=Control(id);
        var transferStopped=AiPolicy(id).Mode=="blocked";
        var batch=ReadGuest<LocaleQueue>(path);
        var version=batch?.Version??Guid.Empty;
        var rows=batch?.Rows.ToDictionary(r=>r.Key)??[];
        var active=batch!=null&&ActiveTranslation(p,batch);
        var copies=CurrentCopies(book,Flow(id))??[];
        var published=copies.GetValueOrDefault(language)??[];
        var rule=ReviewRule(id,language);
        if(input==null)
        {
            if(key!=null)
            {
                if(!sources.TryGetValue(key,out var source))throw new Denied(404);
                return new {version,book.Revision,source.Parts,answer=active?rows.GetValueOrDefault(key)?.Answer:null,
                    published=published.GetValueOrDefault(key)?.Parts};
            }
            var checks=rows.Values.Where(r=>r.Status=="review").ToDictionary(r=>r.Key,r=>
                active?ReviewProblem(r,sources.GetValueOrDefault(r.Key)):"changed");
            var canDraft=canConsent&&!control.Stopped&&(rows.Count==0||active&&batch!.Author==actor.Id&&rows.Count<500);
            return new {version,book.Revision,agent,stopped=control.Stopped||transferStopped,transferStopped,languages=PublicLanguages,until=batch?.Until,
                automatic=AutoTranslationStatus(p,actor.Id,language,book),
                reviewPolicy=ReviewOverview(p,actor.Id,language,book,rule,checks),
                items=sources.Values.Select(s=>new {s.Key,s.Revision,s.CommentAt,
                    title=s.Revision!=null?null:s.CommentAt!=null?Excerpt(s.Parts[0]):s.Parts[0],
                    local=rows.GetValueOrDefault(s.Key)?.Local==true,canDraft=canDraft&&s.LocalOnly&&!rows.ContainsKey(s.Key),
                    allowed=!transferStopped&&!s.Restricted&&s.Allowed,
                    canConsent=canConsent&&!transferStopped&&!s.Restricted&&s.NeedsConsent,published=published.ContainsKey(s.Key),
                    autoPublished=published.GetValueOrDefault(s.Key)?.Automatic==true,
                    autoReviewed=published.GetValueOrDefault(s.Key)?.Reviewed==true,
                    reviewProblem=checks.GetValueOrDefault(s.Key)??rows.GetValueOrDefault(s.Key)?.AutoHold,
                    status=rows.TryGetValue(s.Key,out var r)?active?r.Status:"stale":"none"})};
        }
        if(!input.Confirmed||input.Keys is not {Length:>0} keys||keys.Length>500||
            keys.Any(k=>k==null||!sources.ContainsKey(k))||keys.Distinct().Count()!=keys.Length)throw new Denied(400);
        if(input.Revision!=book.Revision || input.Version!=version)throw new Denied(409);
        if(input.Action!="draft"&&input.Drafts!=null)throw new Denied(400);
        if(input.Action is "request" or "draft" && ReviewEnabled(p,book,rule) &&
            input.ReviewRevision!=rule.Revision)throw new Denied(409);
        var limited=input.TranslationOnlyKeys??[];
        if(limited.Length>0)
        {
            if(!canConsent)throw new Denied(403);
            if(input.Action!="request" || limited.Length>keys.Length || limited.Distinct().Count()!=limited.Length ||
                limited.Any(k=>!keys.Contains(k)||sources[k].Restricted||!sources[k].NeedsConsent))throw new Denied(400);
        }
        switch(input.Action)
        {
            case "draft":
                if(!canConsent)throw new Denied(403);
                if(input.Drafts is not {} drafts||drafts.Count!=keys.Length||
                    keys.Any(k=>!drafts.ContainsKey(k)||!sources[k].LocalOnly))throw new Denied(400);
                if(control.Stopped||rows.Count+keys.Length>500||keys.Any(rows.ContainsKey)||
                    rows.Count>0&&(!active||batch!.Author!=actor.Id))throw new Denied(409);
                // Appending a local draft must never renew the existing runner's deadline or grants.
                var prior=rows.Count==0?new LocaleQueue(Guid.Empty,actor.Id,null,0,p.Revision,control.Revision,
                    DateTimeOffset.UtcNow.AddHours(24),[]):batch!;
                var local=keys.Select(k=>new LocaleRow(Guid.NewGuid(),k,sources[k].Stamp,"review",
                    CheckedTranslation(sources[k],drafts[k]),Local:true)).ToArray();
                batch=prior with {Version=Guid.NewGuid(),Rows=[..prior.Rows,..local]};
                WriteGuest(path,batch);
                break;
            case "request":
                if(transferStopped||agent==null||input.Agent!=agent||control.Stopped||rows.Count!=0||
                    !DocumentReviewer(p,agent.Owner,"read")||keys.Any(k=>sources[k].Restricted||!sources[k].Allowed&&!limited.Contains(k)))throw new Denied(409);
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
                if(batch!=null && keys.Any(rows.ContainsKey))
                    WriteGuest(path,batch with {Version=Guid.NewGuid(),Rows=batch.Rows.Select(r=>
                        keys.Contains(r.Key)?r with {AutoHold="withdrawn"}:r).ToArray()});
                break;
            default: throw new Denied(400);
        }
        if(input.Action is "request" or "draft" or "publish" or "hide")
            PreferManualTranslation(id,language,keys,actor.Id);
        if(input.Action is "publish" or "hide")
            SaveGuestChange(p,book with {Locales=copies},actor.Id,id,"guest.locale."+input.Action);
        var targets=input.Action is "publish" or "draft"?string.Join(',',keys):keys[0];
        Log(id,actor.Id,"locale."+input.Action,id,$"{language} {keys.Length} {targets} {batch?.Version}");
        if(input.Action=="draft")ReviewTranslations(p,book,language,batch!,keys.ToHashSet());
        return LocaleSettings(id,actor,language);
    }

    static string Excerpt(string value)
    {
        if(value.Length<=72)return value;
        int end=char.IsHighSurrogate(value[71])?71:72;
        return value[..end]+"…";
    }

    static string[] CheckedTranslation(LocaleSource source,string[]? values)
    {
        if(values==null||values.Length!=source.Parts.Length||values.Any(string.IsNullOrWhiteSpace))throw new Denied(400);
        if(TranslationBlocked(values))throw new Denied(422);
        foreach(var text in values)
        {
            if(source.Revision==null||source.Key=="doc-charter")CheckGuestText(text);
            else CheckDevelopmentText(text);
        }
        return values;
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
        var row=batch.Rows.FirstOrDefault(r=>!r.Local&&(request==null?r.Status=="queued":r.Id==request));
        if(row==null)return request==null?new {available=false}:throw new Denied(409);
        var source=LocaleSources(id,book,row.Key).GetValueOrDefault(row.Key);
        if(source==null||source.Restricted||AiPolicy(id).Mode=="blocked"||!MatchesTranslation(row,source))throw new Denied(409);
        void Update(LocaleRow next)
        {
            var updated=batch with {Version=Guid.NewGuid(),Rows=batch.Rows.Select(x=>x.Id==row.Id?next:x).ToArray()};
            WriteGuest(path,updated);
            Log(id,client.Owner,"locale."+next.Status,id,$"{language} {next.Key} {next.Id}");
            if(next.Status=="review")ReviewTranslations(p,book,language,updated,[next.Key]);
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
            if(parts.ValueKind!=JsonValueKind.Array||parts.EnumerateArray().Any(x=>x.ValueKind!=JsonValueKind.String))
                throw new Denied(400);
            Update(row with {Status="review",Answer=CheckedTranslation(source,parts.Deserialize<string[]>())});
        }
        return new {accepted=true};
    }
}
