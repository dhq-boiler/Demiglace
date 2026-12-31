using System.Text.Json.Serialization;

record IssueFields(string Title, string Type = "bug", string Priority = "normal",
    string? Body = null, Guid? Assignee = null, DateOnly? Due = null, string? FoundVersion = null,
    string? TargetVersion = null, string? Milestone = null, string? Environment = null,
    string? Expected = null, string? Actual = null, string? Frequency = null, string? Steps = null,
    Guid? Parent = null, Guid[]? Dependencies = null,
    decimal? EstimateHours = null, decimal? RemainingHours = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] Guid[]? Tags = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? AgentName = null);
record IssueImage(Guid Id,byte[] Data);
record IssueEdit(IssueFields Fields, int Revision = 0, bool ReplaceHours = false,IssueImage[]? Images=null,
    int TagRevision = 0,int? HandoffRevision=null,string? Audience=null,int? GuestRevision=null);
record IssueProgress(int Revision, decimal? RemainingHours, string Text, int? FlowRevision=null, int? AiCompletionRevision=null);
record Issue(Guid Id, int Number, Guid Reporter, string ReporterName, DateTimeOffset Created,
    int Revision, IssueFields Fields, string State = "open", string? Resolution = null, string? Reason = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] ReviewTransfer? ReviewTransfer=null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] ReviewStage? ReviewStage=null);
record IssueRef(Guid Id, int Number, string Title, int Revision, string State, string Priority,
    string Type, Guid? Assignee, DateOnly? Due, string? TargetVersion, string? Milestone,
    string Reporter, string? Resolution, string? AssigneeName = null,
    decimal? EstimateHours = null, decimal? RemainingHours = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] Guid[]? Tags = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? AgentName = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] bool? AgentActive = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] int TagRevision = 0,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] ReviewTransfer? ReviewTransfer=null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] bool? Classified=null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] ReviewStage? ReviewStage=null);
record IssueCount(int Value);
record NoteInput(string Text,bool Markdown=false,IssueImage[]? Images=null,string? Audience=null,int? GuestRevision=null,int? ParentRevision=null);
record FileInput(string Name, string Kind, byte[] Data, string? Category=null);
record Entry(Guid Id, Guid Author, string Name, DateTimeOffset At, string Text, string? Kind, DateTimeOffset? Expires=null, DateTimeOffset? ProtectUntil=null, string? Unavailable=null, Guid? RunId=null,bool Markdown=false,
    [property: JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingDefault)] bool ProjectOnly=false);

sealed partial class Store
{
    const int PageSize = 40;
    Issue GetIssue(Guid project, Guid issue) =>
        Load<Issue>($"issues/{project}/{issue}") ?? throw new Denied(404);

    int Count(string key) => Load<IssueCount>(key)?.Value ?? 0;

    IEnumerable<object> Candidates(Project p) =>
        p.Members.Where(m => m.Value.Allows("read") &&
            Load<Human>("user/" + m.Value.Name)?.Digest.Length > 0)
            .Select(m => new { id = m.Key, Name=m.Value.Caption() });

    public object IssueList(Guid project, Guid actor, int page, int pages)
    {
        var p = Require(project, actor, "read");
        int count = Count($"count/{project}");
        if (page < 0 || page > count / PageSize || pages is < 1 or > 25) throw new Denied(400);
        int end = Math.Min(page + pages, (int)((count + (long)PageSize - 1) / PageSize));
        var items = new List<IssueRef>();
        for (int n = page; n < end; n++)
            items.AddRange(Load<List<IssueRef>>($"refs/{project}/{n}") ?? []);
        var directory=Agents(project);
        var registered=directory.Items;
        var active=registered.Select(a=>a.Owner).Distinct().Where(id=>CanOwnAgent(p,id)).ToHashSet();
        var agents=page==0 && p.Members[actor].Allows("write") ?
            registered.Where(a=>active.Contains(a.Owner))
            .Select(a=>new {a.Owner,a.Name,account=p.Members[a.Owner].Caption(),mine=a.Owner==actor && directory.Policies?.Any(r=>r.Agent==a)!=true}).ToArray() : null;
        var showClassification = TagTriageFor(project).Enabled;
        var stages=ActiveReviews(project);
        var summaries = items.Select(x=>x.Revision == 0 ? Summary(GetIssue(project,x.Id)) : x)
            .Select(x=> x with { ReviewStage=stages.GetValueOrDefault(x.Id)?.Stage, Classified=showClassification ? x.Classified : null, AgentActive=x.AgentName==null ? null :
                x.Assignee is Guid principal && active.Contains(principal) && registered.Contains(new(principal,x.AgentName)),
                AssigneeName=x.Assignee is Guid a ? p.Members.GetValueOrDefault(a)?.Caption() : null })
            .ToArray();
        var book=GuestAt(project);
        var requirement=page==0?AssignmentRule(project):null;
        return new { listStamp=ListStamp(project), requirement, handoffRevision=requirement?.Enabled==true?(int?)Handoffs(project).Revision:null,
            items = summaries, agents, viewer=actor,flow=page==0?Flow(project) with {ReviewStages=StageSettings(project)}:null, more = count > (long)end*PageSize,
            guest=page==0?GuestAccess(p,actor,book):null,translatedTitles=MemberTitles(p,book,summaries),
            tags = page == 0 ? VisibleTags(p,actor) : null,
            candidates = p.Members[actor].Allows("write") && page == 0 ? Candidates(p).ToArray() : [] };
    }

    public IssueDetail Detail(Guid project, Guid actor, Guid issue, bool withMinutes = false)
    {
        var p = Require(project, actor, "read");
        var item = GetIssue(project, issue);
        var key = $"entries/{project}/{issue}";
        var entries = new List<Entry>();
        int count = Count(key);
        for (int n = 1; n <= count; n++)
        {
            var e = Load<Entry>($"{key}/{n}") ?? throw new InvalidDataException();
            if (e.Kind == null) entries.Add(e);
            else if (p.Members[actor].CanRead(e.Kind))
            {
                var m=Meta(project,e.Id);
                entries.Add(e with { Expires=m.Expires,ProtectUntil=m.ProtectUntil,
                    Unavailable=m.DeleteReason ?? (m.Expired ? "保存期限満了" : null) });
            }
        }
        var summary = TagReference(project, item);
        item = item with { ReviewStage=ActiveReview(project,item)?.Stage, Fields = item.Fields with { Tags = summary.Tags } };
        return new IssueDetail(item, entries, item.Fields.Assignee is Guid a
            ? p.Members.GetValueOrDefault(a)?.Caption() : null, GitData(project,issue), summary.TagRevision,
            withMinutes ? ReadLinkedMinutes(project,issue) : null,
            TagTriageFor(project).Enabled && NeedsFirstTag(project,item,summary),
            withMinutes ? InitialStatus(p, item, actor) : null,
            withMinutes && Count(WorkIssueKey(project,issue)+"/history")>0);
    }

    void CheckLinks(Guid project, Guid issue, IssueFields fields, bool parent)
    {
        IEnumerable<Guid> Edges(IssueFields f) => parent
            ? f.Parent is Guid id ? [id] : []
            : f.Dependencies ?? [];
        var remaining = new Stack<Guid>(Edges(fields));
        var visited = new HashSet<Guid>();
        while (remaining.TryPop(out var id))
        {
            if (id == issue) throw new Denied(422);
            if (!visited.Add(id)) continue;
            foreach (var next in Edges(GetIssue(project, id).Fields)) remaining.Push(next);
        }
    }

    static bool InvalidHours(decimal? value) =>
        value is decimal hours && (hours<0 || hours>100000 || decimal.Round(hours,2)!=hours);

    public Issue ReportProgress(Guid project,Human actor,Guid id,IssueProgress input)
    {
        var p=Require(project,actor.Id,"write");
        var old=GetIssue(project,id);
        if(Governance(project,id)!=null || LockedForApproval(project,old))throw new Denied(403);
        if(old.Revision!=input.Revision || old.Resolution!=null)throw new Denied(409);
        if(input.RemainingHours==null || InvalidHours(input.RemainingHours) ||
            string.IsNullOrWhiteSpace(input.Text) || input.Text.Length>4000)throw new Denied(400);
        var next=old with {Revision=checked(old.Revision+1),
            Fields=old.Fields with {RemainingHours=input.RemainingHours}};
        next=PersistIssue(p,actor,old,next,"progress");
        Append(project,actor,id,input.Text,null);
        if(input.RemainingHours!=0 || old.Fields.AgentName is not {} agent || old.Fields.Assignee is not Guid owner)
            return next;
        var policy=CompletionFor(project);
        var flow=Flow(project);
        if(input.AiCompletionRevision is int expected && expected!=(policy?.Revision??0) ||
           input.FlowRevision is int version && version!=flow.Revision)throw new Denied(409);
        if(policy==null || policy.Routes.SingleOrDefault(r=>r.From==old.State) is not {} route ||
            Control(project).Stopped || !ActiveImplementer(p,owner,agent))return next;
        if(flow.CompletionEdge(route) is not {} edge || JobFor(project,id)?.State=="started" ||
            LatestOrder(project,id)?.Running==true)throw new Denied(409);
        // A separate version keeps the progress entry outside any previously authorized review.
        return MoveCore(project,actor,id,new(next.Revision,flow.Action(edge),FlowRevision:flow.Revision),
            false,null,policy.Revision);
    }

    public Issue SaveIssue(Guid project, Human actor, Guid? id, IssueEdit input,bool followup=false)
    {
        var p = Require(project, actor.Id, "write");
        var old = id.HasValue ? GetIssue(project, id.Value) : null;
        if (old != null && (Governance(project,old.Id) != null || LockedForApproval(project,old))) throw new Denied(403);
        if (input.Revision != (old?.Revision ?? 0)) throw new Denied(409);
        var f = input.Fields;
        if (f is null || string.IsNullOrWhiteSpace(f.Title) || f.Title.Length > 160 ||
            f.Type is not ("bug" or "feature" or "improvement" or "task") ||
            f.Priority is not ("low" or "normal" or "high" or "urgent") ||
            new[] {f.Body,f.Environment,f.Expected,f.Actual,f.Steps}.Any(x=>x?.Length > 8000) ||
            new[] {f.Frequency,f.FoundVersion,f.TargetVersion,f.Milestone}.Any(x=>x?.Length > 160) ||
            InvalidHours(f.EstimateHours) || InvalidHours(f.RemainingHours) ||
            f.Dependencies is {Length: >100} ||
            f.Dependencies?.Distinct().Count() != f.Dependencies?.Length) throw new Denied(400);
        if(IsGuestProject(project))
            foreach(var value in new[]{f.Title,f.Body,f.Actual,f.Expected,f.Environment,f.Steps,f.FoundVersion,f.TargetVersion,f.Frequency,f.Milestone})CheckPostText(value);
        if (f.Tags != null)
        {
            var reference = old == null ? null : TagReference(project, old);
            if ((reference?.TagRevision ?? 0) != input.TagRevision) throw new Denied(409);
            ValidateTags(TagsFor(project), f.Tags);
            if (f.Tags.Length > 0) ClaimFirstTags(project, actor.Id, old, reference);
        }
        // Older clients omit both fields when editing the rest of the issue.
        if(old!=null && !input.ReplaceHours)
            f=f with {EstimateHours=f.EstimateHours??old.Fields.EstimateHours,
                RemainingHours=f.RemainingHours??old.Fields.RemainingHours};
        // Legacy editors omit the agent field. An explicit empty string selects the human instead.
        var agentName=f.AgentName ?? (old?.Fields.Assignee==f.Assignee ? old?.Fields.AgentName : null);
        if(agentName=="") agentName=null;
        if(agentName!=null && (f.Assignee is not Guid owner || !ValidName(agentName) ||
            !CanOwnAgent(p,owner) || !Agents(project).Items.Contains(new(owner,agentName)))) throw new Denied(422);
        f=f with {AgentName=agentName};
        if (f.Assignee is Guid person && (!p.Members.TryGetValue(person, out var member) ||
            !member.Allows("read") || Load<Human>("user/" + member.Name)?.Digest.Length is not > 0))
            throw new Denied(422);
        CheckAssigneeEdit(p,old,f,input.HandoffRevision);
        var issue = id ?? Guid.NewGuid();
        CheckLinks(project, issue, f, true);
        CheckLinks(project, issue, f, false);
        var countKey = $"count/{project}";
        int number = old?.Number ?? checked(Count(countKey)+1);
        var item = new Issue(issue, number, old?.Reporter ?? actor.Id, old?.ReporterName ?? actor.Name,
            old?.Created ?? DateTimeOffset.UtcNow, input.Revision+1, f with {Title=f.Title.Trim()},
            old?.State ?? "open", old?.Resolution, old?.Reason,old?.ReviewTransfer);
        var (body,attached)=StoreImages(project,actor,f.Body,input.Images??[]);
        item=item with {Fields=item.Fields with {Body=body}};
        GuestChange(p,actor,old,item,input);
        var result=PersistIssue(p, actor, old, item, "edit");
        foreach(var file in attached)RecordEntry(project,actor,issue,$"image-{file}.png","normal",file,null);
        // A consent-bound job owns this handoff. The general dispatcher would create a second start.
        return followup ? result : DispatchAssignment(p,actor,old,result);
    }

    (string? Text,List<Guid> Files) StoreImages(Guid project,Human actor,string? text,IssueImage[] images)
    {
        if(images.Length>12 || images.Any(x=>x==null || x.Id==Guid.Empty || x.Data==null ||
            !ValidImageHeader(x.Data) ||
            text?.Contains($"](/issue-images/{x.Id})")!=true) ||
            images.DistinctBy(x=>x.Id).Count()!=images.Length)throw new Denied(400);
        var attached=new List<Guid>();
        if(images.Length>0)
        {
            long total=images.Sum(x=>(long)x.Data.Length);
            if(total>1048576 || Used(project)+total>Rules(project).QuotaBytes)throw new Denied(413);
            foreach(var image in images)
            {
                var file=Attach(project,actor.Id,"normal",image.Data);
                text=text!.Replace(
                    $"](/issue-images/{image.Id})",$"](/issue-images/{file})");
                attached.Add(file);
            }
        }
        return (text,attached);
    }

    public Guid Comment(Guid project,Human actor,Guid issue,NoteInput input)
    {
        var p=Require(project,actor.Id,"write");
        var item=GetIssue(project,issue);
        var entry=AddComment(project,actor,issue,input);
        GuestComment(p,actor,item,input,entry);
        return entry;
    }

    Guid AddComment(Guid project,Human actor,Guid issue,NoteInput input)
    {
        if(!input.Markdown)
        {
            if(input.Images is {Length:>0})throw new Denied(400);
            return Append(project,actor,issue,input.Text,null);
        }
        Require(project,actor.Id,"write");
        GetIssue(project,issue);
        if(string.IsNullOrWhiteSpace(input.Text)||input.Text.Length>4000)throw new Denied(400);
        var (text,files)=StoreImages(project,actor,input.Text,input.Images??[]);
        foreach(var file in files)RecordEntry(project,actor,issue,$"image-{file}.png","normal",file,null);
        return RecordEntry(project,actor,issue,text!,null,Guid.NewGuid(),null,true);
    }

    static bool ValidImageHeader(ReadOnlySpan<byte> data)
    {
        if(data.Length<57 || !data.StartsWith(new byte[]{137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82}) ||
            !data.EndsWith(new byte[]{0,0,0,0,73,69,78,68,174,66,96,130}))return false;
        var width=System.Buffers.Binary.BinaryPrimitives.ReadUInt32BigEndian(data[16..]);
        var height=System.Buffers.Binary.BinaryPrimitives.ReadUInt32BigEndian(data[20..]);
        return (ulong)width*height is >0 and <=16777216;
    }

    public Guid Append(Guid project, Human actor, Guid issue, string text, FileInput? file, Guid? runId=null)
    {
        Require(project, actor.Id, "write");
        GetIssue(project, issue);
        if (string.IsNullOrWhiteSpace(text) || text.Length > (file == null ? 4000 : 255) ||
            (file != null && (file.Data is not {Length: >0 and <=1048576} ||
                text.IndexOfAny(['/', '\\', '\r', '\n']) >= 0))) throw new Denied(400);
        var id = file == null ? Guid.NewGuid() : Attach(project, actor.Id, file.Kind, file.Data, file.Category);
        return RecordEntry(project,actor,issue,text,file?.Kind,id,runId);
    }

    Guid RecordEntry(Guid project,Human actor,Guid issue,string text,string? kind,Guid id,Guid? runId,bool markdown=false)
    {
        var key = $"entries/{project}/{issue}";
        if(IsGuestProject(project) && kind==null)CheckPostText(text);
        int n = checked(Count(key)+1);
        Save($"{key}/{n}", new Entry(id, actor.Id, actor.Name, DateTimeOffset.UtcNow, markdown?text:text.Trim(), kind, RunId:runId,Markdown:markdown,ProjectOnly:IsGuestProject(project) && kind==null));
        Save(key, new IssueCount(n));
        var target=kind==null?IndexNode(project,RefOf("minutes",id),n.ToString()):
            IndexNode(project,RefOf("evidence",id),Meta(project,id).Digest,file:id);
        Connect(project,IssueRefOf(issue),target,"records");
        if(runId is Guid run)Connect(project,RefOf("replay_run",run),target,"captures");
        Log(project,actor.Id,kind==null?"issue.comment":"issue.attach",issue,id.ToString());
        return id;
    }
}
