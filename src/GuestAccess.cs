using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record GuestChoice(Guid Id,int Revision,bool Listed,bool Body,bool History,Guid[] Comments,bool Ai);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record GuestAiTarget(Guid Id,int Revision);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record GuestPlan(int Revision,Guid[] Publishers,GuestChoice[] Items,Dictionary<Guid,string>? Aliases=null,bool UpdateName=false,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] GuestAiTarget? GrantAi=null);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record GuestConfirm(int Revision,Guid Preview=default);

record GuestEvent(DateTimeOffset Time,string Kind,string? Before=null,string? After=null,string? Text=null,
    [property: JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] IssueTagDelta? TagDelta=null);
record GuestTicket(int Number,string Type,string State,string Title,string? Body,GuestEvent[] Events,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] GuestCard? Card=null,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] string[]? AutomaticLanguages=null);
record GuestTagUpdate(TagHistoryPosition Position,GuestEvent Event);
record GuestAiAuthority(Guid Owner,Guid Term);
record GuestRecord(int Number,GuestTicket? Ticket,bool History,Guid[] Comments,string? Ai,bool? ResumeBody=null,
    GuestTagUpdate[]? LiveTagUpdates=null,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] GuestAiAuthority? AiAuthority=null);
record GuestBook(int Revision,Guid Owner,Guid Term,string Name,int Flow,int Last,Dictionary<Guid,Guid> Publishers,
    Dictionary<Guid,GuestRecord> Items,string? PublicPath=null,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] GuestDocumentPin[]? Documents=null,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] Dictionary<string,Dictionary<string,PublicCopy>>? Locales=null,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] Dictionary<Guid,GuestAlias>? Aliases=null);
record GuestPreview(Guid Id,DateTimeOffset Created,GuestPlan Plan,string Stamp);

sealed partial class Store
{
    // Gate the stored projection separately from the ordinary issue and entry records.
    static string GuestRoot(Guid p)=>$"guest/{p}";
    // SilverHamu hex-encodes values inside a 1 MiB request. A reviewed project can span many requests.
    const int GuestPartBytes=256*1024, GuestPartLimit=32;
    T? ReadGuest<T>(string key) where T:class
    {
        int parts=Count(key);
        if(parts==0)return null;
        if(parts is <1 or >GuestPartLimit)throw new Denied(503);
        using var data=new MemoryStream();
        for(int n=0;n<parts;n++)
            data.Write(db.Get(Key($"{key}/part/{n}"))??throw new Denied(503));
        return JsonSerializer.Deserialize<T>(data.GetBuffer().AsSpan(0,(int)data.Length))??throw new Denied(503);
    }

    record GuestHeader(int Value,GuestBook? Access,string? Stamp);
    static readonly System.Collections.Concurrent.ConcurrentDictionary<Guid,(Guid Version,string? Book,string Stamp)> publicStamps=new();

    // The public marker covers only the anonymous payload. Internal activity must not change it.
    static GuestHeader PublicHeader(GuestBook book,string? json)=>new(0,
        book with { Items=[],Publishers=[],Documents=null,Locales=null,Aliases=null },json==null?null:AccessApi.PublicStamp(json));

    void SaveBook(Guid id,GuestBook book,string? json)
    {
        book=book with {Locales=CurrentCopies(book,Flow(id))};
        ReconcileTranslations(id,book);
        TrackNewPublicTickets(id,book,json!=null);
        RetirePublicationReviews(id,book,json!=null);
        WriteGuest(GuestRoot(id),book,PublicHeader(book,json));
        ChangeList(id);
    }

    void WriteGuest<T>(string key,T value,GuestHeader? header=null)
    {
        var data=JsonSerializer.SerializeToUtf8Bytes(value);
        int parts=(data.Length+GuestPartBytes-1)/GuestPartBytes;
        if(parts>GuestPartLimit)throw new Denied(413);
        int old=Count(key);
        for(int n=0;n<parts;n++)
            db.Put(Key($"{key}/part/{n}"),data.AsSpan(n*GuestPartBytes,Math.Min(GuestPartBytes,data.Length-n*GuestPartBytes)));
        for(int n=parts;n<old;n++)db.Delete(Key($"{key}/part/{n}"));
        if(header==null)Save(key,new IssueCount(parts));
        else Save(key,header with {Value=parts});
    }

    GuestBook? GuestAt(Guid p)
    {
        if(!IsGuestProject(p) || ReadGuest<GuestBook>(GuestRoot(p)) is not {} book)return null;
        // A second PO can approve just one issue without taking ownership of the public workspace.
        foreach(var grants in book.Items.Where(r=>r.Value.AiAuthority!=null).GroupBy(r=>r.Value.AiAuthority!))
            if(TermFor(p,grants.Key.Owner,"access-owner")!=grants.Key.Term)
                foreach(var (id,row) in grants)book.Items[id]=row with {Ai=null,AiAuthority=null};
        return book;
    }
    bool IsGuestOwner(Project p,Guid actor)=>DocumentReviewer(p,actor,"po") && p.Members[actor].Allows("read");
    bool GuestLive(Project p,GuestBook? book)=>book!=null && book.Owner!=Guid.Empty &&
        IsGuestProject(p.Id) && (book.PublicPath??"/public/dogfooding")==GuestPaths[p.Id] &&
        IsGuestOwner(p,book.Owner) &&
        book.Term==TermFor(p.Id,book.Owner,"access-owner") && book.Flow==Flow(p.Id).Revision;

    bool GuestWriter(Project p,Guid actor,GuestBook? book)=>book!=null &&
        book.Publishers.TryGetValue(actor,out var term) && term==TermFor(p.Id,actor,"write") &&
        DocumentReviewer(p,actor,"write");

    static readonly Regex SecretPattern=new(
        @"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|xox[baprs]-)[a-z0-9_-]{16,}|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bBearer\s+[a-z0-9._~+/-]{12,}|\b[a-z][a-z0-9_-]{0,31}\.[a-f0-9]{64}\b|(?:password|passwd|api[_-]?key|access[_-]?token|client[_-]?secret|パスワード|秘密鍵)\s*[""']?\s*[:=]\s*[""']?[^\s""']{4,}",
        RegexOptions.CultureInvariant|RegexOptions.IgnoreCase|RegexOptions.NonBacktracking);
    static void CheckPostText(string? text)
    {
        if(text!=null && SecretPattern.IsMatch(text.Normalize(System.Text.NormalizationForm.FormKC)))throw new Denied(422);
    }

    const string GuestGuidPattern=@"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}";
    static readonly Regex PrivateReference=new(
        @"(?:https?://|www\.|/issue-images/|/api/|/projects/|t3-thread:|file:|!\[|<img\b|\b[^\s@]+@[^\s@]+\.[^\s@]+|\b"+GuestGuidPattern+@"\b)",
        RegexOptions.IgnoreCase|RegexOptions.CultureInvariant|RegexOptions.NonBacktracking);
    static void CheckGuestText(string? text)
    {
        CheckPostText(text);
        if(text!=null && PrivateReference.IsMatch(text.Normalize(System.Text.NormalizationForm.FormKC)))throw new Denied(422);
    }

    static string GuestInput(Issue item)=>Hash(JsonSerializer.SerializeToUtf8Bytes(new {
        item.Fields.Type,fields=Translatable(item.Fields)
    }));

    GuestBook? ActiveGuestBook(Guid project)
    {
        var book=GuestAt(project);
        return book!=null && Load<Project>($"project/{project}") is {} p && GuestLive(p,book)?book:null;
    }

    static object TransferFields(Guid project,IssueFields f)=>!IsGuestProject(project)?f:
        new {f.Type,f.Title,f.Body,f.Expected,f.Actual,f.Steps};

    static object TransferIssue(Guid project,Issue item)=>!IsGuestProject(project)?item:
        new {item.Id,item.Number,item.Revision,item.State,fields=TransferFields(project,item.Fields)};

    void RequireTransfer(Guid project,Issue item)
    {
        if(!IssueTransferAllowed(project,item))throw new Denied(403);
    }

    IEnumerable<IssueRef> GuestRefs(Guid project)
    {
        var count=Count($"count/{project}");
        for(int n=0;n<count;n+=PageSize)
        {
            var rows=Load<List<IssueRef>>($"refs/{project}/{n/PageSize}")??throw new Denied(503);
            if(rows.Count!=Math.Min(PageSize,count-n))throw new Denied(503);
            foreach(var row in rows)yield return row.Revision==0?Summary(GetIssue(project,row.Id)):row;
        }
    }

    object? GuestAccess(Project p,Guid actor,GuestBook? book)
    {
        if(!IsGuestProject(p.Id))return null;
        var live=GuestLive(p,book);
        return new {path=GuestPaths[p.Id],revision=book?.Revision??0,mode=live?"live":book==null?"index":"stopped",
            canManageDocuments=p.Members[actor].Allows("manage"),canModerate=CanModerate(p,actor),canManage=IsGuestOwner(p,actor),canStop=p.Members[actor].Allows("manage")||IsGuestOwner(p,actor),
            canPost=live&&GuestWriter(p,actor,book),automaticTranslation=live&&AutoTranslator(p.Id).Agent!=null&&!AiControl(p.Id).Stopped,
            publicAi=live&&ActivePublicRule(p,AiPolicy(p.Id),book),
            restricted=book?.Items.Where(x=>x.Value.Ticket==null && x.Value.ResumeBody==null).Select(x=>x.Key).ToArray()??[],
            published=live?book!.Items.Where(x=>x.Value.Ticket!=null).Select(x=>new {
                id=x.Key,number=x.Value.Number,body=x.Value.Ticket!.Body!=null,comments=x.Value.Comments
            }).ToArray():[]};
    }

    public object GuestSettings(Guid id,Human actor,bool candidates=false)
    {
        if(!IsGuestProject(id))throw new Denied(404);
        var p=Require(id,actor.Id,"read");
        if(!IsGuestOwner(p,actor.Id))
        {
            if(candidates)throw new Denied(403);
            return GuestAccess(p,actor.Id,GuestAt(id))!;
        }
        var book=GuestAt(id);
        bool live=GuestLive(p,book);
        var flow=Flow(id);
        var aliases=ActiveAliases(p,live?book:null);
        var members=p.Members.Where(x=>DocumentReviewer(p,x.Key,"write"))
            .Select(x=>new {id=x.Key,name=x.Value.Caption(),alias=aliases.GetValueOrDefault(x.Key)?.Label}).ToArray();
        var aiPolicy=AiPolicy(id);
        var items=GuestRefs(id).Select(x=>{
            var row=live?book!.Items.GetValueOrDefault(x.Id):null;
            return new {x.Id,x.Number,x.Title,x.Type,state=flow.Node(x.State).Label,x.Revision,
                listed=row?.Ticket!=null,body=row?.Ticket?.Body!=null,comments=row?.Comments??[],
                history=row?.History??false,ai=row?.Ai!=null && row.Ai==GuestInput(GetIssue(id,x.Id)),
                aiRestricted=DeniesAi(aiPolicy,x.Id),publicNumber=row?.Ticket?.Number,
                defaults=candidates?GuestDefaults(id,GetIssue(id,x.Id),book?.Items.GetValueOrDefault(x.Id),live):null};
        }).ToArray();
        return new {path=GuestPaths[id],revision=book?.Revision??0,mode=live?"live":book==null?"index":"stopped",
            canManage=true,canPost=live&&GuestWriter(p,actor.Id,book),members,
            automaticTranslation=live&&AutoTranslator(id).Agent!=null&&!AiControl(id).Stopped,
            publicName=live?book!.Name:null,currentName=p.Name,states=flow.Nodes.Select(x=>x.Label).ToArray(),
            publishers=live?members.Where(m=>GuestWriter(p,m.id,book)).Select(m=>m.id).ToArray():[],items};
    }

    // Member DTOs contain account names and revision metadata that cannot enter anonymous HTML.
    string GuestJson(Guid project,IssueFlow flow,GuestBook book)
    {
        foreach(var node in flow.Nodes)CheckGuestText(node.Label);
        CheckGuestText(book.Name);
        bool populated=book.Items.Values.Any(row=>row.Ticket!=null);
        var names=flow.Nodes.Select((node,index)=>(node.Id,Key:node.Id is "open" or "working" or "review" or "done"
            ?node.Id:$"state{index}")).ToDictionary(x=>x.Id,x=>x.Key);
        var active=ActiveReviews(project);
        var nodes=flow.Nodes.ToList();
        var edges=flow.Edges.ToList();
        if(HasReviewStages(project))
        {
            int at=nodes.FindIndex(n=>n.Id=="review")+1;
            edges.RemoveAll(e=>e.From=="review" && e.To is "done" or "working");
            foreach(var stage in new[]{AiStage,HumanStage})
            {
                names[stage]=stage;
                nodes.Insert(at++,new(stage,StageLabel(stage)));
                edges.AddRange([new("review",stage),new(stage,"done"),new(stage,"working"),new(stage,"review")]);
            }
        }
        var cards=GuestCards(project,book);
        var copies=CurrentCopies(book,flow);
        var json=JsonSerializer.Serialize(new GuestPayload(
            book.Name,!string.IsNullOrEmpty(AccessApi.PostingOrigin),new {
                nodes=nodes.Where(_=>populated).Select(n=>new {id=names[n.Id],n.Label,n.Terminal}),
                edges=edges.Where(_=>populated).Select(e=>new {from=names[e.From],to=names[e.To]})
            },
            book.Items.Where(x=>x.Value.Ticket!=null).OrderByDescending(x=>x.Value.Number)
                .Select(x=>WithCard(x.Value,x.Key)),PublishedDocuments(project,book),VisibleTranslations(copies)),JsonSerializerOptions.Web);
        if(json.Length>4_000_000)throw new Denied(413);
        return json;

        GuestTicket WithCard(GuestRecord r,Guid id)=>r.Ticket! with {
                    Card=cards.GetValueOrDefault(id),
                    AutomaticLanguages=copies?.Where(x=>x.Value.GetValueOrDefault(TicketKey(r.Number))?.Automatic==true)
                        .Select(x=>x.Key).ToArray() is {Length:>0} languages?languages:null,
                    State=names[active.GetValueOrDefault(id)?.Stage.State??r.Ticket!.State],
                    Events=r.LiveTagUpdates is {Length:>0} updates
                        ? r.Ticket.Events.Concat(updates.Select(u=>u.Event)).OrderBy(e=>e.Time).ToArray()
                        : r.Ticket.Events
                };
    }

    public string PublicListStamp(Guid project)
    {
        var header=Load<GuestHeader>(GuestRoot(project))??throw new Denied(404);
        if(header.Access!=null)
        {
            var p=Load<Project>("project/"+project)??throw new Denied(404);
            if(header.Stamp==null || !GuestLive(p,header.Access))throw new Denied(404);
        }
        // The internal list version also changes for private edits. Only expose the public digest.
        if(publicStamps.TryGetValue(project,out var cached) && cached.Version==ListStamp(project) &&
            cached.Book==header.Stamp)return cached.Stamp;
        return AccessApi.PublicStamp(PublicWorkspace(project));
    }

    public string PublicWorkspace(Guid project)
    {
        var p=Load<Project>("project/"+project)??throw new Denied(404);
        var book=GuestAt(project);
        if(!GuestLive(p,book))throw new Denied(404);
        var json=GuestJson(project,Flow(project),book!);
        publicStamps[project]=(ListStamp(project),Load<GuestHeader>(GuestRoot(project))?.Stamp,AccessApi.PublicStamp(json));
        return json;
    }

    static bool SafeGuestLabel(Project p,string? label)
    {
        if(label==null || !CanPublishText(label))return false;
        var name=label.Normalize(System.Text.NormalizationForm.FormKC);
        return !p.Members.Values.Any(m=>
            Regex.IsMatch(name,$@"(?<![a-z0-9_-]){Regex.Escape(m.Name)}(?![a-z0-9_-])",
                RegexOptions.IgnoreCase|RegexOptions.CultureInvariant) ||
            m.DisplayName is {Length:>0} display &&
            name.Contains(display.Normalize(System.Text.NormalizationForm.FormKC),StringComparison.OrdinalIgnoreCase));
    }

    static GuestEvent? GuestTags(Project p,DateTimeOffset at,IssueTagDelta delta)
    {
        (string? Label,string? Color)[] Filter(string?[] labels,string?[]? colors) =>
            labels.Select((label,i)=>(Label:label,Color:colors?.ElementAtOrDefault(i))).Where(x=>SafeGuestLabel(p,x.Label)).ToArray();
        var added=Filter(delta.Added,delta.Palette?.Added);
        var removed=Filter(delta.Removed,delta.Palette?.Removed);
        if(added.Length+removed.Length==0)return null;
        TagPalette? palette=delta.Palette==null?null:new(added.Select(x=>x.Color).ToArray(),
            removed.Select(x=>x.Color).ToArray(),delta.Palette.Recovered);
        return new(at,"tags",TagDelta:new(added.Select(x=>x.Label).ToArray(),removed.Select(x=>x.Label).ToArray(),palette));
    }

    void PublishTagChange(Guid project,Guid issue,TagHistoryPosition position,DateTimeOffset at,IssueTagDelta delta)
    {
        if(!IsGuestProject(project) || Load<Project>($"project/{project}") is not {} p)return;
        var book=GuestAt(project);
        if(book?.Items.GetValueOrDefault(issue) is not {Ticket:not null} row || !GuestLive(p,book) ||
            GuestTags(p,at,delta) is not {} change)return;
        book.Items[issue]=row with {LiveTagUpdates=[.. (row.LiveTagUpdates??[]),new(position,change)]};
        SaveBook(project,book,GuestJson(project,Flow(project),book));
    }

    GuestEvent[] GuestHistory(Project p,Issue item,int tagRevision,GuestTagUpdate[]? liveTags)
    {
        var project=p.Id;
        var events=new List<GuestEvent>{new(item.Created,"created")};
        foreach(var mark in StageHistory(project,item.Id))
            events.Add(new(mark.At,"step",mark.From,mark.To));
        var alreadyPublished=liveTags?.Select(e=>e.Position).ToHashSet();
        string? prior=null;
        var flow=DefaultFlow();
        foreach(var (_, v, tagChanges) in IssueVersionHistory(project,item,tagRevision))
        {
            if(v!=null && prior!=null && prior!=v.item.State)
            {
                if(flow.Revision!=v.FlowRevision)
                    flow=v.FlowRevision==0?DefaultFlow():Load<IssueFlow>($"{FlowPath(project)}/{v.FlowRevision}")??throw new Denied(409);
                string Label(string state)=>flow.Nodes.FirstOrDefault(x=>x.Id==state)?.Label??throw new Denied(409);
                var before=v.ReviewFrom is {} stage?StageLabel(stage):Label(prior);
                var after=Label(v.item.State);
                CheckGuestText(before);
                CheckGuestText(after);
                events.Add(new(v.At,"step",before,after));
            }
            prior=v?.item.State;
            foreach(var tag in tagChanges)
                if(alreadyPublished?.Contains(tag.Position)!=true && GuestTags(p,tag.At,tag.Delta) is {} change)
                    events.Add(change);
        }
        return events.ToArray();
    }

    // Rebuilding a publication just to grant AI access could also republish historical events.
    (GuestBook Book,string Json,string Stamp) PrepareGuestGrant(Project p,Human actor,GuestBook? book,GuestPlan plan,GuestAiTarget target)
    {
        if(plan.Items is not {Length:0} || plan.Publishers is not {Length:0} || plan.UpdateName || plan.Aliases!=null)
            throw new Denied(400);
        if(book==null || !GuestLive(p,book))throw new Denied(409);
        if(DeniesAi(p.Id,target.Id))throw new Denied(409);
        var issue=GetIssue(p.Id,target.Id);
        var previous=book.Items.GetValueOrDefault(target.Id)??new GuestRecord(0,null,false,[],null);
        var allowed=GuestInput(issue);
        if(issue.Revision!=target.Revision || previous.Ai==allowed)throw new Denied(409);
        foreach(var field in Translatable(issue.Fields).Values)CheckPostText(field);
        var term=TermFor(p.Id,actor.Id,"access-owner");
        book.Items[target.Id]=previous with {Ai=allowed,AiAuthority=actor.Id==book.Owner?null:new(actor.Id,term)};
        var next=book with {Revision=checked(book.Revision+1)};
        var json=GuestJson(p.Id,Flow(p.Id),next);
        var stamp=Hash(JsonSerializer.SerializeToUtf8Bytes(new {target,allowed,p.Revision,
            term,policy=AiPolicy(p.Id).Revision,payload=AccessApi.PublicStamp(json)}));
        return (next,json,stamp);
    }

    (GuestBook Book,string Json,string Stamp) PrepareGuest(Project p,Human actor,GuestPlan plan)
    {
        var id=p.Id;
        if(!IsGuestProject(id) || !IsGuestOwner(p,actor.Id))throw new Denied(403);
        var old=GuestAt(id);
        if(plan.Revision!=(old?.Revision??0))throw new Denied(409);
        if(plan.GrantAi is {} target)return PrepareGuestGrant(p,actor,old,plan,target);
        if(plan.Items==null || plan.Publishers==null || plan.Publishers.Distinct().Count()!=plan.Publishers.Length ||
           plan.Items.Any(x=>x==null || x.Comments==null || x.Comments.Distinct().Count()!=x.Comments.Length ||
               !x.Listed && (x.Body || x.History || x.Comments.Length!=0)) ||
           plan.Items.Select(x=>x.Id).Distinct().Count()!=plan.Items.Length)throw new Denied(400);
        var choices=plan.Items.ToDictionary(x=>x.Id);
        var listed=plan.Items.Where(x=>x.Listed).Select(x=>x.Id).ToHashSet();
        var grants=new Dictionary<Guid,Guid>();
        foreach(var person in plan.Publishers)
        {
            if(!DocumentReviewer(p,person,"write"))throw new Denied(403);
            grants.Add(person,TermFor(id,person,"write"));
        }
        var last=old?.Last??0;
        var records=new Dictionary<Guid,GuestRecord>();
        var flow=Flow(id);
        var live=GuestLive(p,old);
        var aiPolicy=AiPolicy(id);
        var counts=new List<int>();
        foreach(var summary in GuestRefs(id))
        {
            var key=summary.Id;
            if(!choices.Remove(key,out var pick) || pick.Revision!=summary.Revision)throw new Denied(409);
            var prior=old?.Items.GetValueOrDefault(key);
            var number=prior?.Number??0;
            var path=$"entries/{id}/{key}";
            int count=Count(path);
            counts.Add(count);
            if(!pick.Listed && !pick.Ai)
            {
                records[key]=new(number,null,false,[],null);
                continue;
            }
            var item=GetIssue(id,key);
            if(item.Revision!=summary.Revision)throw new Denied(409);
            GuestTicket? ticket=null;
            var liveTags=prior is {Ticket:not null} or {ResumeBody:not null}?prior.LiveTagUpdates:null;
            if(pick.Listed)
            {
                var f=item.Fields;
                if(f.Parent is Guid parent && !listed.Contains(parent))throw new Denied(422);
                CheckGuestText(f.Title);
                if(pick.Body)CheckGuestText(f.Body);
                if(number==0)number=checked(++last);
                var events=new List<GuestEvent>();
                if(pick.History)events.AddRange(GuestHistory(p,item,summary.TagRevision,liveTags));
                else if(live && prior is {History:false,Ticket:not null})
                    events.AddRange(prior.Ticket.Events.Where(e=>e.Kind!="comment"));
                var selected=pick.Comments.ToHashSet();
                for(int i=1;i<=count && selected.Count!=0;i++)
                {
                    var entry=Load<Entry>($"{path}/{i}")??throw new Denied(409);
                    if(!selected.Remove(entry.Id))continue;
                    if(!GuestCommentEligible(entry))throw new Denied(400);
                    CheckGuestText(entry.Text);
                    events.Add(new(entry.At,"comment",Text:entry.Text));
                }
                if(selected.Count!=0)throw new Denied(409);
                ticket=new(number,f.Type,item.State,f.Title,pick.Body?f.Body??"":null,events.OrderBy(e=>e.Time).ToArray());
            }
            if(pick.Ai)
            {
                if(DeniesAi(aiPolicy,key) && (!live || prior?.Ai!=GuestInput(item)))throw new Denied(409);
                foreach(var field in Translatable(item.Fields).Values)CheckPostText(field);
            }
            records[key]=new(number,ticket,pick.History,pick.Comments,pick.Ai?GuestInput(item):null,
                LiveTagUpdates:ticket==null?null:liveTags);
        }
        if(choices.Count!=0)throw new Denied(409);
        var book=new GuestBook(checked(plan.Revision+1),actor.Id,TermFor(id,actor.Id,"access-owner"),
            live&&!plan.UpdateName?old!.Name:p.Name,flow.Revision,last,grants,records,GuestPaths[id],live?old!.Documents:null,live?old!.Locales:null,
            PlanAliases(p,plan,live?old:null));
        var json=GuestJson(id,flow,book);
        var stamp=Hash(JsonSerializer.SerializeToUtf8Bytes(new {book=Hash(JsonSerializer.SerializeToUtf8Bytes(book)),counts,p.Revision,policy=aiPolicy.Revision,translation=AutoTranslator(id).Revision,payload=AccessApi.PublicStamp(json)}));
        return (book,json,stamp);
    }

    public (Guid Id,string Json) PreviewGuest(Guid id,Human actor,GuestPlan plan)
    {
        var p=Require(id,actor.Id,"po");
        var (_,json,stamp)=PrepareGuest(p,actor,plan);
        var copy=new GuestPreview(Guid.NewGuid(),DateTimeOffset.UtcNow,plan,stamp);
        WriteGuest($"{GuestRoot(id)}/preview/{actor.Id}",copy);
        return (copy.Id,json);
    }

    public object ConfirmGuest(Guid id,Human actor,GuestConfirm input,bool stop)
    {
        var p=Find(id,actor.Id);
        if(!IsGuestProject(id) || !(IsGuestOwner(p,actor.Id) || stop&&p.Members[actor.Id].Allows("manage")))
            throw new Denied(403);
        var current=GuestAt(id);
        if((current?.Revision??0)!=input.Revision)throw new Denied(409);
        GuestBook book;
        GuestAiTarget? granted=null;
        string? json=null;
        if(stop)
        {
            if(current==null || current.Owner==Guid.Empty)throw new Denied(409);
            RetirePublicRule(p,actor.Id);
            book=new(checked(current.Revision+1),Guid.Empty,Guid.Empty,"",0,current.Last,[],
                current.Items.ToDictionary(x=>x.Key,x=>x.Value with {
                    Ticket=null,Ai=null,AiAuthority=null,ResumeBody=x.Value.Ticket==null?null:x.Value.Ticket.Body!=null
                }));
        }
        else
        {
            var preview=ReadGuest<GuestPreview>($"{GuestRoot(id)}/preview/{actor.Id}")??throw new Denied(409);
            if(preview.Id!=input.Preview || preview.Created.AddMinutes(15)<=DateTimeOffset.UtcNow)throw new Denied(409);
            var next=PrepareGuest(p,actor,preview.Plan);
            if(next.Stamp!=preview.Stamp)throw new Denied(409);
            book=next.Book;
            granted=preview.Plan.GrantAi;
            json=next.Json;
        }
        if(granted!=null)
        {
            WriteGuest(GuestRoot(id),book,PublicHeader(book,json));
            ChangeList(id);
            Log(id,actor.Id,"guest.ai.allow",granted.Id,$"v{book.Revision} issue v{granted.Revision}");
        }
        else
        {
            SaveBook(id,book,json);
            Log(id,actor.Id,stop?"guest.stop":"guest.publish",id,$"v{book.Revision} visible={book.Items.Values.Count(x=>x.Ticket!=null)}");
        }
        return new {book.Revision};
    }

    void GuestChange(Project p,Human actor,Issue? prior,Issue next,IssueEdit edit)
    {
        var scope=edit.Audience;
        if(scope is not (null or "public" or "project" or "inherit"))throw new Denied(400);
        if(!IsGuestProject(p.Id))
        {
            if(scope is "public" or "inherit")throw new Denied(403);
            return;
        }
        var book=GuestAt(p.Id);
        var record=book?.Items.GetValueOrDefault(next.Id);
        bool live=GuestLive(p,book);
        var ticket=live?record?.Ticket:null;
        if(edit.GuestRevision!=null && edit.GuestRevision!=(book?.Revision??0))throw new Denied(409);
        if(scope=="inherit" && (live || edit.GuestRevision==null ||
           record is {Ticket:null,ResumeBody:null}))throw new Denied(409);
        if((ticket!=null || scope=="public") && next.Fields.Parent is Guid parent &&
           book?.Items.GetValueOrDefault(parent)?.Ticket==null)throw new Denied(422);
        if(scope=="public")
        {
            if(!live || !GuestWriter(p,actor.Id,book))throw new Denied(403);
            if(edit.GuestRevision!=book!.Revision || edit.Images is {Length:>0})throw new Denied(409);
            // An existing internal or summary-only issue requires its own PO preview.
            if(prior!=null && ticket?.Body==null)throw new Denied(403);
            var f=next.Fields;
            CheckGuestText(f.Title);
            CheckGuestText(f.Body);
            int number=ticket?.Number??checked(book.Last+1);
            var published=new GuestTicket(number,f.Type,next.State,f.Title,f.Body??"",
                ticket?.Events??[new(next.Created,"created")]);
            book.Items[next.Id]=new(number,published,record?.History??true,record?.Comments??[],record?.Ai,
                LiveTagUpdates:record?.LiveTagUpdates,AiAuthority:record?.AiAuthority);
            book=book with {Last=Math.Max(book.Last,number)};
            SaveGuestChange(p,book,actor.Id,next.Id,"guest.issue");
        }
        else if(ticket!=null && prior!=null && (prior.Fields.Title!=next.Fields.Title ||
            prior.Fields.Type!=next.Fields.Type || ticket.Body!=null && prior.Fields.Body!=next.Fields.Body))
            throw new Denied(409);
        else if(ticket==null && scope!="inherit" && (prior==null || prior.Fields.Title!=next.Fields.Title ||
            prior.Fields.Body!=next.Fields.Body || prior.Fields.Type!=next.Fields.Type) &&
            record is not {Ticket:null,ResumeBody:null})
        {
            book??=PrivateBook();
            book.Items[next.Id]=new(record?.Number??0,null,false,[],null);
            SaveGuestChange(p,book,actor.Id,next.Id,"guest.internal");
        }
    }

    void SaveGuestChange(Project p,GuestBook book,Guid? actor,Guid issue,string action)
    {
        var next=book with {Revision=checked(book.Revision+1)};
        SaveBook(p.Id,next,GuestLive(p,next)?GuestJson(p.Id,Flow(p.Id),next):null);
        Log(p.Id,actor,action,issue,$"v{next.Revision}");
    }

    void GuestTransition(Project p,Guid? actor,Issue? prior,Issue next,DateTimeOffset at,IssueFlow flow,ReviewStage? finished)
    {
        if(!IsGuestProject(p.Id) || prior==null)return;
        var book=GuestAt(p.Id);
        if(book?.Items.GetValueOrDefault(next.Id) is not {} row)return;
        bool revoked=row.Ai!=null && row.Ai!=GuestInput(next);
        if(revoked)row=row with {Ai=null,AiAuthority=null};
        if(prior.State!=next.State && row.Ticket is {} ticket && GuestLive(p,book))
        {
            var before=finished==null?flow.Node(prior.State).Label:StageLabel(finished.State);
            var step=new GuestEvent(at,"step",before,flow.Node(next.State).Label);
            row=row with {Ticket=ticket with {State=next.State,Events=[..ticket.Events,step]}};
        }
        else if(!revoked)return;
        book.Items[next.Id]=row;
        SaveGuestChange(p,book,actor,next.Id,revoked?"guest.revokeAi":"guest.state");
    }

    void GuestComment(Project p,Human actor,Issue item,NoteInput input,Guid entry)
    {
        if(input.Audience is null or "project")return;
        if(input.Audience!="public" || input.Images is {Length:>0})throw new Denied(400);
        var book=GuestAt(p.Id);
        if(!GuestLive(p,book) || !GuestWriter(p,actor.Id,book) ||
           book!.Items.GetValueOrDefault(item.Id) is not {Ticket:{} ticket} row)throw new Denied(403);
        if(input.GuestRevision!=book.Revision || input.ParentRevision!=item.Revision)throw new Denied(409);
        CheckGuestText(input.Text);
        var path=$"entries/{p.Id}/{item.Id}";
        var saved=Load<Entry>($"{path}/{Count(path)}")??throw new Denied(409);
        if(saved.Kind!=null || saved.Id!=entry)throw new Denied(409);
        Save($"{path}/{Count(path)}",saved with {ProjectOnly=false});
        var ev=new GuestEvent(saved.At,"comment",Text:saved.Text);
        book.Items[item.Id]=row with {Comments=[..row.Comments,entry],Ticket=ticket with {Events=[..ticket.Events,ev]}};
        SaveGuestChange(p,book,actor.Id,item.Id,"guest.comment");
    }
}
