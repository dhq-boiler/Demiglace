using System.Text.Json;

record DocumentEdit(string Kind,string Body);
record DocumentProposal(int Latest,string Origin,string Reason,DocumentEdit[] Changes,Guid? Replace=null);
record DocumentDecision(Guid RequestId,string Action,string? Role=null,string? Reason=null,string? IntegratedCommit=null,FollowupConsent? Followup=null);
record DocumentVersion(string Kind,int Revision,int Source,bool Git=false);
record DocumentHead(int Latest,DocumentVersion[] Current,GitPin? Git=null);
record DocumentApproval(string Role,Guid Actor,string Name,Guid Term,DateTimeOffset At);
record DocumentImpact(string Kind,string Impact,string Evidence,string Recommendation);
record ImpactReport(Guid Client,string Agent,DateTimeOffset At,DocumentImpact[] Items);
record DocumentChange(int Number,Guid Id,Guid Author,string AuthorName,DateTimeOffset Created,string Reason,
    string Origin,DocumentVersion[] Before,string[] Changed,string Status,ImpactReport? Analysis,
    DocumentApproval[] Approvals,string? ClosedBy=null,string? ClosedRole=null,string? ClosureReason=null,
    DateTimeOffset? ClosedAt=null,GitPin? Git=null);


sealed partial class Store
{
    internal static readonly string[] DocumentKinds=["requirements","basic","detailed"];
    static readonly string[] DocumentRoles=["pm","po"];
    static string DocumentsKey(Guid project)=>$"documents/{project}";
    static string DocumentTerm(Guid p,Guid person,string role)=>$"document-term/{p}/{person}/{role}";
    Guid TermFor(Guid p,Guid person,string role)=>Load<GuidRef>(DocumentTerm(p,person,role))?.Id??Guid.Empty;

    void UpdateDocumentTerms(Guid p,Guid person,Grant? before,Grant? after)
    {
        if(before is {Pending:false} && (!before.Current || after is null or {Pending:true} || after.Allows("audit")))
            ClearDocumentNotifications(p,person);
        // Reassigning a role must not revive approvals made during the previous term.
        foreach(var role in DocumentRoles.Append("write").Append("approve"))
            if((before?.Allows(role)==true)!=(after?.Allows(role)==true))
                Save(DocumentTerm(p,person,role),new GuidRef(Guid.NewGuid()));
    }

    bool DocumentReviewer(Project p,Guid id,string role)=>p.Members.TryGetValue(id,out var g) && g.Allows(role) &&
        Load<Human>("user/"+g.Name) is {Digest.Length:>0} h && h.Id==id;

    bool LiveApproval(Project p,DocumentApproval a)=>DocumentReviewer(p,a.Actor,a.Role) &&
        a.Term!=Guid.Empty && TermFor(p.Id,a.Actor,a.Role)==a.Term;

    DocumentHead DocumentIndex(Guid p)=>Load<DocumentHead>(DocumentsKey(p))??
        new(0,DocumentKinds.Select(k=>new DocumentVersion(k,0,0)).ToArray());
    DocumentChange ChangeAt(Guid p,int number)=>Load<DocumentChange>($"{DocumentsKey(p)}/{number}")??throw new Denied(404);
    // JSON escaping can push a Japanese document beyond SilverHamu's 256 KiB value limit.
    static readonly System.Text.UTF8Encoding DocumentEncoding=new(false,true);
    string SourceAt(Guid p,int number,string kind)=>number==0?"":DocumentEncoding.GetString(
        db.Get(Key($"{DocumentsKey(p)}/{number}/{kind}"))??throw new Denied(409));
    object[] TextsAt(Guid project,DocumentVersion[] refs)=>refs.Select(v=>v.Git?
        (object)new {v.Kind,v.Revision,v.Source,chapters=ChaptersAt(project,v.Source,v.Kind)}:
        new {v.Kind,v.Revision,v.Source,body=SourceAt(project,v.Source,v.Kind)}).ToArray();
    object[] ProposedTexts(Guid p,DocumentChange change)=>change.Changed.Select(k=>change.Git!=null?
        (object)new {kind=k,chapters=ChaptersAt(p,change.Number,k)}:
        new DocumentEdit(k,SourceAt(p,change.Number,k))).ToArray();

    DocumentChange PendingChange(Guid p,DocumentHead head,Guid request)
    {
        if(head.Latest==0)throw new Denied(409);
        var change=ChangeAt(p,head.Latest);
        if(change.Id!=request || change.Status!="pending" || !change.Before.SequenceEqual(head.Current))
            throw new Denied(409);
        return change;
    }

    public object PendingDocumentTask(Guid project,Human actor)
    {
        var p=Find(project,actor.Id);
        var head=DocumentIndex(project);
        if(head.Latest==0 || ChangeAt(project,head.Latest) is not {Status:"pending"} c)
            return new {pending=false};
        return new {pending=true,c.Number,c.Origin,c.Changed,
            git=c.Git==null?null:GitComparison(ReadGit(project),c.Git),
            analyzed=c.Analysis!=null,uncertain=c.Analysis?.Items.Any(x=>x.Impact=="uncertain")==true,
            waiting=WaitingFor(p,c)};
    }

    public object Documents(Guid project,Human actor,int? number=null)
    {
        var p=Find(project,actor.Id);
        var grant=p.Members[actor.Id];
        var head=DocumentIndex(project);
        if(number is <=0 || number>head.Latest)throw new Denied(404);
        var change=head.Latest==0?null:ChangeAt(project,number??head.Latest);
        var prior=change!=null && !change.Before.SequenceEqual(head.Current);
        var analyst=Agents(project).Policies?.SingleOrDefault(r=>r.Permissions.Contains("impact"))?.Agent;
        return new {
            head.Latest,current=TextsAt(project,head.Current),git=GitOverview(project,grant,head,change),
            canPropose=!grant.Allows("audit"),roles=DocumentRoles.Where(grant.Allows).ToArray(),
            missing=DocumentRoles.Where(role=>!p.Members.Keys.Any(id=>DocumentReviewer(p,id,role))).ToArray(),
            agent=analyst?.Name,stopped=AiControl(project).Stopped,
            change=change==null?null:new {
                change.Number,change.Id,change.AuthorName,change.Created,change.Reason,change.Origin,change.Status,
                change.Analysis,change.ClosedAt,change.ClosedBy,change.ClosedRole,change.ClosureReason,change.Git,
                followup=DocumentFollowup(p,actor.Id,change),mine=change.Author==actor.Id,before=prior?TextsAt(project,change.Before):null,
                changes=ProposedTexts(project,change),
                approvals=change.Approvals.Select(a=>new {a.Role,a.Name,a.At,
                    valid=change.Status!="pending" || LiveApproval(p,a)}).ToArray()
            }};
    }

    public object ProposeDocuments(Guid project,Human actor,DocumentProposal input)
    {
        var p=Find(project,actor.Id);
        var grant=p.Members[actor.Id];
        if(grant.Allows("audit"))throw new Denied(403);
        var head=DocumentIndex(project);
        if(input.Latest!=head.Latest || head.Git!=null)throw new Denied(409);
        if(!Filled(input.Reason,500) || !DocumentKinds.Contains(input.Origin) ||
            input.Changes is not {Length:>=1 and <=3} ||
            input.Changes.Any(x=>x==null || !DocumentKinds.Contains(x.Kind) || !Filled(x.Body,48000)) ||
            input.Changes.Select(x=>x.Kind).Distinct().Count()!=input.Changes.Length ||
            !input.Changes.Any(x=>x.Kind==input.Origin))throw new Denied(400);
        var now=DateTimeOffset.UtcNow;
        UntrustedText.RequireSafe(input.Reason);
        foreach(var edit in input.Changes)UntrustedText.RequireSafe(edit.Body);
        var prior=head.Latest==0?null:ChangeAt(project,head.Latest);
        if(prior is {Status:"pending"})
        {
            if(input.Replace!=prior.Id || prior.Git!=null)throw new Denied(409);
            if(prior.Author!=actor.Id)throw new Denied(403);
            SaveDocumentDecision(p,prior with {Status="superseded",ClosedBy=actor.Name,ClosedAt=now});
            Log(project,actor.Id,"document.replace",prior.Id,$"proposal={prior.Number}");
        }
        else if(input.Replace!=null)throw new Denied(409);
        var number=checked(head.Latest+1);
        var key=$"{DocumentsKey(project)}/{number}";
        foreach(var edit in input.Changes)
        {
            var body=edit.Body.ReplaceLineEndings("\n");
            var version=head.Current.Single(v=>v.Kind==edit.Kind);
            if(body==SourceAt(project,version.Source,edit.Kind))throw new Denied(400);
            db.Put(Key(key+"/"+edit.Kind),DocumentEncoding.GetBytes(body));
        }
        var change=new DocumentChange(number,Guid.NewGuid(),actor.Id,actor.Name,now,input.Reason.Trim(),input.Origin,
            head.Current,input.Changes.Select(x=>x.Kind).ToArray(),"pending",null,[]);
        Save(key,change);
        Save(DocumentsKey(project),head with {Latest=number});
        Log(project,actor.Id,"document.propose",change.Id,$"proposal={number} {string.Join(',',change.Changed)}");
        return Documents(project,actor);
    }

    public object DecideDocuments(Guid project,Human actor,DocumentDecision input)
    {
        var p=Find(project,actor.Id);
        var grant=p.Members[actor.Id];
        if(grant.Allows("audit"))throw new Denied(403);
        var head=DocumentIndex(project);
        var change=PendingChange(project,head,input.RequestId);
        var now=DateTimeOffset.UtcNow;
        var role=input.Role;
        if(input.Action=="publish")
        {
            if(change.Git==null || !DocumentRoles.All(r=>change.Approvals.Any(a=>a.Role==r && LiveApproval(p,a))))
                throw new Denied(409);
            var match=CheckGit(project,change.Git);
            if(!match.Integrated || input.IntegratedCommit!=match.Commit)throw new Denied(409);
            change=PublishDocuments(project,head,change,now,match);
        }
        else if(input.Action=="withdraw")
        {
            if(actor.Id!=change.Author)throw new Denied(403);
            change=change with {Status="withdrawn",ClosedBy=actor.Name,ClosedAt=now};
        }
        else
        {
            if(input.Action is not ("approve" or "reject") || role is not ("pm" or "po"))throw new Denied(400);
            if(!grant.Allows(role))throw new Denied(403);
            if(input.Action=="reject")
            {
                if(!Filled(input.Reason,500))throw new Denied(400);
                change=change with {Status="rejected",ClosedBy=actor.Name,ClosedRole=role,
                    ClosureReason=input.Reason!.Trim(),ClosedAt=now};
            }
            else
            {
                if(change.Analysis==null || change.Analysis.Items.Any(x=>x.Impact=="uncertain"))throw new Denied(409);
                var term=TermFor(project,actor.Id,role);
                var votes=change.Approvals.Where(a=>LiveApproval(p,a)).ToList();
                if(term==Guid.Empty || votes.Any(a=>a.Role==role))throw new Denied(409);
                votes.Add(new(role,actor.Id,actor.Name,term,now));
                change=change with {Approvals=votes.ToArray()};
                var match=change.Git==null?null:CheckGit(project,change.Git);
                if(DocumentRoles.All(r=>votes.Any(a=>a.Role==r)) && (match==null || match.Integrated))
                    change=PublishDocuments(project,head,change,now,match);
            }
        }
        if(input.Followup is {} consent)
        {
            if(change.Status!="approved")throw new Denied(409);
            var source=DocumentSource(change,input.Action=="publish"?"publish":role!,change.Git?.IntegratedCommit);
            EnqueueFollowup(p,actor,source,consent);
        }
        SaveDocumentDecision(p,change);
        Log(project,actor.Id,"document."+input.Action,change.Id,$"proposal={change.Number} {role} {change.Status}");
        return Documents(project,actor);
    }

    DocumentChange PublishDocuments(Guid project,DocumentHead head,DocumentChange change,DateTimeOffset now,GitMatch? match)
    {
        var pin=change.Git==null?null:change.Git with {IntegratedCommit=match!.Commit,IntegratedAt=match.At};
        var next=head.Current.Select(v=>change.Changed.Contains(v.Kind)?
            new DocumentVersion(v.Kind,checked(v.Revision+1),change.Number,pin!=null):v).ToArray();
        Save(DocumentsKey(project),head with {Current=next,Git=pin});
        return change with {Status="approved",ClosedAt=now,Git=pin};
    }

    void CheckImpactSource(Guid project,DocumentChange change)
    {
        UntrustedText.RequireSafe(change.Origin,change.Reason);
        foreach(var v in change.Before)
        {
            void CheckVersion(int source,bool git)
            {
                if(!git)UntrustedText.RequireSafe(SourceAt(project,source,v.Kind));
                else foreach(var chapter in ChaptersAt(project,source,v.Kind))
                    UntrustedText.RequireSafe(chapter.Path,chapter.Body);
            }
            CheckVersion(v.Source,v.Git);
            if(change.Changed.Contains(v.Kind))CheckVersion(change.Number,change.Git!=null);
        }
    }

    object ImpactRequest(ClientKey client)
    {
        var p=client.Project;
        var head=DocumentIndex(p);
        if(head.Latest==0 || ChangeAt(p,head.Latest) is not {Status:"pending",Analysis:null} c)
            return new {pending=false};
        if(c.Git!=null && !GitComparison(ReadGit(p),c.Git).Valid)return new {pending=false};
        CheckImpactSource(p,c);
        return new {pending=true,requestId=c.Id,c.Origin,c.Reason,current=TextsAt(p,c.Before),changes=ProposedTexts(p,c)};
    }

    object RecordImpact(ClientKey client,Guid id,JsonElement input)
    {
        var p=client.Project;
        var change=PendingChange(p,DocumentIndex(p),id);
        if(change.Git!=null)CheckGit(p,change.Git);
        CheckImpactSource(p,change);
        if(change.Analysis!=null)throw new Denied(409);
        if(!input.TryGetProperty("impacts",out var rows) || rows.ValueKind!=JsonValueKind.Array ||
            rows.GetArrayLength()!=3)throw new Denied(400);
        var items=new List<DocumentImpact>();
        foreach(var row in rows.EnumerateArray())
        {
            if(row.ValueKind!=JsonValueKind.Object || row.EnumerateObject().Count()!=4)throw new Denied(400);
            string Field(string name)=>row.TryGetProperty(name,out var value) && value.ValueKind==JsonValueKind.String &&
                Filled(value.GetString(),1000)?value.GetString()!.Trim():throw new Denied(400);
            var result=new DocumentImpact(Field("kind"),Field("impact"),Field("evidence"),Field("recommendation"));
            if(!DocumentKinds.Contains(result.Kind) || items.Any(x=>x.Kind==result.Kind) ||
                result.Impact is not ("affected" or "none" or "uncertain"))throw new Denied(400);
            items.Add(result);
        }
        var analysis=new ImpactReport(client.Id,client.Name,DateTimeOffset.UtcNow,items.ToArray());
        Save($"{DocumentsKey(p)}/{change.Number}",change with {Analysis=analysis});
        Log(p,client.Owner,"document.analyze",change.Id,$"proposal={change.Number} client={client.Id}");
        return new {requestId=id,received=true};
    }
}

static partial class AccessApi
{
    static void MapDocuments(RouteGroupBuilder group)
    {
        var routes=group.MapGroup("/{id:guid}/documents");
        MapExplanations(routes);
        routes.MapPost("/git/preview",(HttpContext c,Guid id,GitDocumentInput input)=>
            Results.Ok(Db(c).GitDocuments(id,Actor(c),input,true)));
        routes.MapPost("/git",(HttpContext c,Guid id,GitDocumentInput input)=>
            Results.Ok(Db(c).GitDocuments(id,Actor(c),input,false)));
        routes.MapGet("/pending",(HttpContext c,Guid id)=>Results.Ok(Db(c).PendingDocumentTask(id,Actor(c))));
        routes.MapGet("/notifications",(HttpContext c,Guid id)=>Results.Ok(Db(c).DocumentNotifications(id,Actor(c).Id)));
        routes.MapPost("/notifications/read",(HttpContext c,Guid id,DocumentRead input)=>
        {
            Db(c).ReadDocumentNotifications(id,Actor(c).Id,input.Stamp);
            return Results.NoContent();
        });
        routes.MapGet("/",(HttpContext c,Guid id,int? number)=>Results.Ok(Db(c).Documents(id,Actor(c),number)));
        routes.MapPost("/",(HttpContext c,Guid id,DocumentProposal input)=>Results.Ok(Db(c).ProposeDocuments(id,Actor(c),input)));
        routes.MapPost("/decisions",(HttpContext c,Guid id,DocumentDecision input)=>{
            if(input.Followup!=null && !c.Request.Headers.Authorization.ToString().StartsWith("Session ",StringComparison.Ordinal))
                throw new Denied(403);
            return Results.Ok(Db(c).DecideDocuments(id,Actor(c),input));
        });
    }
}
