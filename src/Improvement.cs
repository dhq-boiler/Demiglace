using System.Text.Json;
using System.Text.RegularExpressions;

record Improvement(Guid Id,Guid Issue,Guid Finding,string Kind,string Team,Guid? Owner,
    DateTimeOffset Due,string Reason,DateTimeOffset Created);
record Resolution(Guid By,DateTimeOffset At,string Reason,Guid? Finding);
record AppealInput(Guid Finding,string Reason,DateTimeOffset Due);
record ResolveInput(string Reason,Guid? Finding);
record CurrentResult(Guid? Finding,string Status,bool Eligible,string Reason);
record FindingPointer(Guid Issue,int Sequence);
record ChangeCycle(Guid Issue,Guid Verdict,string Tag,string ApprovalDigest);
record IncidentInput(Guid Release,Guid Issue,Guid Requirement,int Revision);

sealed partial class Store
{
    static string CycleKey(Guid p,Guid issue)=>$"cycle/{p}/{issue}";
    Finding FindDecision(Guid p,Guid issue,Guid id)
    {
        var index=Load<FindingPointer>($"decision/{p}/{id}");
        if(index?.Issue!=issue)throw new Denied(404);
        return Load<Finding>($"{CourtRoot(p,issue)}/findings/{index.Sequence}")??throw new Denied(404);
    }

    void TracePlan(Guid p,TestCharter plan)
    {
        var node=IndexNode(p,RefOf("test_plan",plan.Id),Hash(JsonSerializer.SerializeToUtf8Bytes(plan)));
        Connect(p,IssueRefOf(plan.Issue),node,"checks");
        foreach(var m in plan.Requirements)Connect(p,BillRef(m),node,"specifies");
        TraceAudit(p,node);
    }

    void TraceTrial(Guid p,TestCharter plan,CourtInput r,Guid file,string hash)
    {
        var node=IndexNode(p,RefOf("trial",r.Trial),hash,r.Category);
        Connect(p,RefOf("test_plan",plan.Id),node,"runs");
        Connect(p,new("submission",r.Artifact!),node,"tested_by");
        Connect(p,node,IndexNode(p,RefOf("evidence",file),hash,file:file),"captures");
        TraceAudit(p,node);
    }

    void TraceDecision(Project p,Issue issue,ChangeRoles roles,Finding f,int sequence)
    {
        Save($"decision/{p.Id}/{f.Id}",new FindingPointer(issue.Id,sequence));
        var node=IndexNode(p.Id,RefOf("verdict",f.Id),sequence.ToString(),f.Status);
        Connect(p.Id,IssueRefOf(issue.Id),node,"judged");
        Connect(p.Id,RefOf("test_plan",f.Plan),node,"evaluates");
        if(f.Artifact!=null)Connect(p.Id,new("submission",f.Artifact),node,"evaluated");
        foreach(var id in f.Trials)Connect(p.Id,RefOf("trial",id),node,"supports");
        TraceAudit(p.Id,node);
        if(sequence>1)
        {
            var previous=Load<Finding>($"{CourtRoot(p.Id,issue.Id)}/findings/{sequence-1}")!;
            Connect(p.Id,RefOf("verdict",previous.Id),node,"reassessed");
        }
        if(f.Status=="合格")return;
        var (kind,team,owner)=f.Status switch {
            "不合格"=>("fix","builder",(Guid?)roles.Builder.Owner),
            "判定不能"=>("supplement","judge",roles.Judge.Owner),
            _=>("reconsider","legislature",null)
        };
        OpenImprovement(p,issue,f,kind,team,owner,f.Reason,DateTimeOffset.UtcNow.AddDays(7),null);
    }

    Improvement OpenImprovement(Project p,Issue issue,Finding f,string kind,string team,Guid? owner,
        string reason,DateTimeOffset due,Guid? by)
    {
        var key=CycleKey(p.Id,issue.Id);
        var item=new Improvement(Guid.NewGuid(),issue.Id,f.Id,kind,team,owner,due,reason,DateTimeOffset.UtcNow);
        int n=checked(Count(key)+1);
        NumberDecision(p.Id,item.Id);
        Save($"{key}/{n}",item);
        Save($"{key}/ref/{item.Id}",new IssueCount(n));
        Save(key,new IssueCount(n));
        if(kind=="appeal")Save(key+"/appeal",new GuidRef(item.Id));
        Log(p.Id,by,"cycle.open",item.Id,$"{f.Id} {kind}");
        var node=IndexNode(p.Id,RefOf("improvement",item.Id),label:kind);
        Connect(p.Id,RefOf("verdict",f.Id),node,"requests");
        TraceAudit(p.Id,node);
        foreach(var (id,g) in p.Members)
            if((id==owner && g.Allows("read")) || g.Allows("manage") || (owner==null && g.Allows("legislate")))
                PushNotice(p.Id,id,new(issue.Id,issue.Number,issue.Revision,"improvement",
                    kind switch {"fix"=>"修正依頼","supplement"=>"証拠の補完","appeal"=>"異議の審議",_=>"要件の再審議"},item.Created));
        return item;
    }

    CurrentResult CurrentFinding(Project p,Issue issue)
    {
        var root=CourtRoot(p.Id,issue.Id);
        var n=Count(root+"/findings");
        var f=Load<Finding>($"{root}/findings/{n}");
        if(f==null)return new(null,"未判定",false,"no_finding");
        CurrentResult Invalid(string reason)=>new(f.Id,"判定不能",false,reason);
        var plan=Load<TestCharter>($"{root}/plan/{f.Plan}");
        if(plan==null)return Invalid("missing_plan");
        WorkScope[] current;
        try {current=Mandates(p,issue.Id);}
        catch(Denied){return new(f.Id,"再審議",false,"approval_invalid");}
        if(!current.SequenceEqual(plan.Requirements))return new(f.Id,"再審議",false,"requirements_changed");
        var cycle=CycleKey(p.Id,issue.Id);
        if(Load<GuidRef>(cycle+"/appeal") is {} appeal &&
           Load<Resolution>($"{cycle}/closed/{appeal.Id}")==null)return Invalid("appealed");
        if(plan.Basis!=BasisFor(p,issue.Id,current))return Invalid("policy_changed");
        var order=LatestOrder(p.Id,issue.Id);
        var revision=issue.Revision;
        if(issue.State=="done" && issue.Resolution=="verified" &&
           Load<PmoReceipt>(PmoKey(p.Id,issue.Id)) is {} receipt &&
           receipt.Revision==issue.Revision && receipt.Finding==f.Id)
            revision--;
        else if(issue.State!="review")return Invalid("submission_changed");
        if(order?.Submission is not {} delivery || order.Revision+1!=revision ||
           delivery.ArtifactDigest!=f.Artifact || order.Roles!=Governance(p.Id,issue.Id))return Invalid("submission_changed");
        var roles=order.Roles;
        try {ResolveRoles(p,issue.Id,new(issue.Revision,roles.Builder.Session,roles.Supervisor.Session,roles.Judge.Session));}
        catch(Denied){return Invalid("delegation_invalid");}
        if(VerifiedCourtFile(p.Id,delivery.File,"work",delivery.ArtifactDigest)==null)return Invalid("artifact_unavailable");
        if(f.Status is not ("合格" or "不合格"))return new(f.Id,f.Status,false,f.Reason);
        var result=AssessTrials(p,roles.Judge,plan,$"{root}/evidence/{plan.Id}/{f.Artifact}",f.Artifact!,
            (status,reason,next,missing,failed,trials)=>new CurrentResult(f.Id,status,status=="合格",reason));
        return ((CurrentResult)result).Status==f.Status?(CurrentResult)result:Invalid("evidence_changed");
    }

    public object Cycle(Guid project,Guid issue,Human user,int page,ClientKey? client=null)
    {
        var p=Find(project,user.Id);
        var grant=p.Members[user.Id];
        if(!grant.Allows("read") && !grant.Allows("manage") && !grant.Allows("legislate") && !grant.Allows("audit"))
            throw new Denied(403);
        if(client!=null)
        {
            var roles=Governance(project,issue)??throw new Denied(403);
            if(client.Issue!=issue || (roles.Judge.Session!=client.Id && roles.Builder.Session!=client.Id &&
               roles.Supervisor.Session!=client.Id))throw new Denied(403);
        }
        var current=CurrentFinding(p,GetIssue(project,issue));
        var key=CycleKey(project,issue);
        int total=Count(key);
        if(page<0 || page>total/20)throw new Denied(400);
        int end=total-page*20;
        bool details=client==null && (grant.Allows("manage") || grant.Allows("legislate"));
        var items=Enumerable.Range(0,Math.Min(20,end)).Select(i=>{
            var item=Load<Improvement>($"{key}/{end-i}")!;
            var closed=Load<Resolution>($"{key}/closed/{item.Id}");
            var finding=FindDecision(project,issue,item.Finding);
            return new {item.Id,item.Finding,item.Kind,item.Team,item.Owner,item.Created,item.Due,
                reason=details?item.Reason:null,closed=closed?.At,resolution=details?closed:null,
                missing=client!=null && client.Id!=finding.Judge?null:finding.Missing,
                failed=client!=null && client.Id!=finding.Judge?null:finding.Failed};
        }).ToArray();
        return new {current,total,page,items};
    }

    public object Appeal(Guid project,Guid issue,Human user,AppealInput input)
    {
        var p=Require(project,user.Id,"write");
        var item=GetIssue(project,issue);
        var f=FindDecision(project,issue,input.Finding);
        if(!Filled(input.Reason,1000) || input.Due<=DateTimeOffset.UtcNow)throw new Denied(400);
        var key=CycleKey(project,issue);
        if((Load<GuidRef>(key+"/appeal") is {} open && Load<Resolution>($"{key}/closed/{open.Id}")==null) || CurrentFinding(p,item).Finding!=f.Id)throw new Denied(409);
        return OpenImprovement(p,item,f,"appeal","legislature",null,input.Reason,input.Due,user.Id);
    }

    public Resolution ResolveImprovement(Guid project,Guid issue,Guid id,Human user,ResolveInput input)
    {
        var p=Find(project,user.Id);
        var key=CycleKey(project,issue);
        var n=Load<IssueCount>($"{key}/ref/{id}")??throw new Denied(404);
        var item=Load<Improvement>($"{key}/{n.Value}")!;
        var grant=p.Members[user.Id];
        if(!grant.Allows(item.Team=="legislature"?"legislate":"manage"))throw new Denied(403);
        if(!Filled(input.Reason,1000))throw new Denied(400);
        var path=$"{key}/closed/{id}";
        if(Load<Resolution>(path)!=null)throw new Denied(409);
        if(item.Kind!="appeal")
        {
            var latest=CurrentFinding(p,GetIssue(project,issue));
            if(!latest.Eligible || latest.Finding!=input.Finding || latest.Finding==item.Finding)throw new Denied(409);
            var original=FindDecision(project,issue,item.Finding);
            var replacement=FindDecision(project,issue,input.Finding!.Value);
            if(replacement.At<=original.At || (item.Kind=="fix" && original.Artifact==replacement.Artifact))throw new Denied(409);
            Connect(project,RefOf("improvement",id),RefOf("verdict",replacement.Id),"verified");
        }
        else if(input.Finding!=null)throw new Denied(400);
        var result=new Resolution(user.Id,DateTimeOffset.UtcNow,input.Reason,input.Finding);
        Save(path,result);
        Log(project,user.Id,"cycle.resolve",id);
        TraceAudit(project,RefOf("improvement",id));
        TryPmoCompletion(p,issue);
        return result;
    }
}

static partial class AccessApi
{
    static void MapCycle(RouteGroupBuilder routes)
    {
        routes.MapGet("/{issue:guid}/improvements",(HttpContext c,Guid id,Guid issue,int? page)=>
            Results.Ok(Db(c).Cycle(id,issue,Actor(c),page??0)));
        routes.MapPost("/{issue:guid}/appeals",(HttpContext c,Guid id,Guid issue,AppealInput input)=>
            Results.Ok(Db(c).Appeal(id,issue,Actor(c),input)));
        routes.MapPost("/{issue:guid}/improvements/{request:guid}/resolve",
            (HttpContext c,Guid id,Guid issue,Guid request,ResolveInput input)=>
                Results.Ok(Db(c).ResolveImprovement(id,issue,request,Actor(c),input)));
    }
}
