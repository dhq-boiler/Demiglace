using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

record ChangedFile(string Path,string Content);
record WorkInput(Guid Issue,string Action,Guid Order,int Version,int Revision,string? Wbs,
    string[]? Tasks,string[]? Allowed,string[]? Denied,int Seconds,int MaxAttempts,int MaxCalls,
    int MaxTokens,int MaxYen,int Done,int? Tokens,int? Yen,string? Reason,ChangedFile[]? Files,
    string? SelfTest,string? Capacity)
{
    static readonly JsonSerializerOptions Strict=new(){
        PropertyNamingPolicy=JsonNamingPolicy.CamelCase,UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow
    };
    static readonly string[] Numbers=["version","revision","seconds","maxAttempts","maxCalls","maxTokens","maxYen","done","tokens","yen"];
    public static readonly string[] Fields=["issue","action","order?","wbs?","tasks?","allowed?","denied?",
        "capacity?","reason?","files?","selfTest?",..Numbers.Select(n=>n+"?")];
    public static object Schema()
    {
        var properties=new Dictionary<string,object>();
        foreach(var n in Fields.Select(x=>x.TrimEnd('?')))
            properties[n]=n switch {
                "issue" or "order"=>new {type="string",format="uuid"},
                "action"=>new {type="string",@enum=new[]{"plan","status","inspect","claim","heartbeat","progress","fail","submit","cancel","stopped"}},
                "tasks" or "allowed" or "denied"=>new {type="array",items=new {type="string"}},
                "files"=>new {type="array",items=new {type="object",required=new[]{"path","content"},
                    properties=new {path=new {type="string"},content=new {type="string"}},additionalProperties=false}},
                _ when Numbers.Contains(n)=>new {type="integer",minimum=0},
                _=>new {type="string"}
            };
        return new {type="object",properties,required=new[]{"issue","action"},additionalProperties=false};
    }

    public static WorkInput Parse(JsonElement input)
    {
        var request=input.Deserialize<WorkInput>(Strict)??throw new Denied(400);
        string[] extra=request.Action switch {
            "plan"=>["revision","wbs","tasks","allowed","denied","seconds","maxAttempts","maxCalls","maxTokens","maxYen","capacity"],
            "status"=>[],
            "heartbeat" or "claim" or "stopped" or "inspect"=>["order","version"],
            "cancel"=>["order","version","reason"],
            "progress"=>["order","version","done","tokens","yen","capacity"],
            "fail"=>["order","version","reason","tokens","yen"],
            "submit"=>["order","version","files","selfTest","tokens","yen","done"],
            _=>throw new Denied(400)
        };
        if(input.EnumerateObject().Any(f=>f.Name is not ("issue" or "action") && !extra.Contains(f.Name)) ||
           request.Capacity is not (null or "normal" or "low" or "unknown" or "exhausted"))
            throw new Denied(400);
        return request;
    }
}

record WorkCancel(Guid Order,int Version,string Reason);
record WorkRefusal(Guid Order,int Status);
record WorkLimit(int Revision=0,int Concurrent=4,int MonthlyYen=3000);
record WorkBudget(int Yen);
record WorkPointer(Guid Project,Guid Id);
record WorkScope(Guid Requirement,int Revision,string Digest);
record WorkPlan(string Wbs,string[] Tasks,string[] Allowed,string[] Denied,int MaxAttempts,int MaxCalls,
    int MaxTokens,int MaxYen,Guid[] Dependencies,int EstimateSeconds);
record Delivery(Guid File,string ArtifactDigest,string Origin,DateTimeOffset At,int Attempt);
record WorkOrder(Guid Id,Guid Project,Guid Issue,int Revision,ChangeRoles Roles,WorkScope[] Mandates,
    WorkPlan Plan,DateTimeOffset Created,DateTimeOffset Deadline,string Capacity,
    int Version=0,string State="waiting",int Attempts=0,int Calls=0,int Tokens=0,int Yen=0,int Done=0,
    DateTimeOffset? Lease=null,string? StopReason=null,Delivery? Submission=null,Guid? Previous=null,
    DateTimeOffset? Started=null,DateTimeOffset? Finished=null,string? Reason=null,PolicyStamp? Permit=null)
{
    public bool Running=>State is "waiting" or "active" or "stopping";
    public object View()=>new {Id,Issue,Revision,Version,State,Created,Deadline,Lease,Capacity,Mandates,
        Plan.Wbs,Plan.Tasks,Plan.Dependencies,Plan.EstimateSeconds,Started,Finished,Reason,Plan.Allowed,Plan.Denied,Plan.MaxAttempts,Plan.MaxCalls,Plan.MaxTokens,
        Plan.MaxYen,Attempts,Calls,Tokens,Yen,Done,StopReason,Submission,Previous,
        builder=Roles.Builder.Session,supervisor=Roles.Supervisor.Session};
}

sealed partial class Store
{
    const string WorkQueue="work/active";
    static string OrderPath(Guid project,Guid id)=>$"work/order/{project}/{id}";
    static string LatestPath(Guid project,Guid issue)=>$"work/latest/{project}/{issue}";
    static string LimitPath(Guid project)=>$"work/limits/{project}";
    static string BudgetPath(Guid project,DateTimeOffset at)=>$"work/reserved/{project}/{at:yyyyMM}";
    List<WorkPointer> ActiveOrders()=>Load<List<WorkPointer>>(WorkQueue)??[];
    WorkOrder OrderAt(Guid project,Guid id)=>Load<WorkOrder>(OrderPath(project,id))??throw new Denied(404);
    WorkOrder? LatestOrder(Guid project,Guid issue)=>Load<GuidRef>(LatestPath(project,issue)) is {} link?
        OrderAt(project,link.Id):null;
    WorkLimit Limits(Guid project)=>Load<WorkLimit>(LimitPath(project))??new();

    public WorkLimit WorkLimits(Guid project,Human actor,WorkLimit? next=null)
    {
        Require(project,actor.Id,"environment");
        var current=Limits(project);
        if(next==null)return current;
        if(current.Revision!=next.Revision) throw new Denied(409);
        if(next.Concurrent is <0 or >32 || next.MonthlyYen is <0 or >10000000)throw new Denied(400);
        var saved=next with {Revision=checked(next.Revision+1)};
        Save(LimitPath(project),saved);
        Log(project,actor.Id,"work.limits",project,$"v{saved.Revision} {saved.Concurrent} {saved.MonthlyYen}");
        return saved;
    }

    WorkOrder RecordWork(WorkOrder order,Guid? actor,string action)
    {
        var next=order with {Version=checked(order.Version+1),
            Finished=order.Running?null:DateTimeOffset.UtcNow};
        var path=OrderPath(next.Project,next.Id);
        Save(path,next);
        Save($"{path}/{next.Version}",new {at=DateTimeOffset.UtcNow,actor,action,next.State,next.Attempts,
            next.Done,next.Calls,next.Tokens,next.Yen,next.StopReason,next.Reason});
        var queue=ActiveOrders();
        var pointer=new WorkPointer(next.Project,next.Id);
        if(next.Running && !queue.Contains(pointer)) queue.Add(pointer);
        if(!next.Running) queue.Remove(pointer);
        Save(WorkQueue,queue);
        Log(next.Project,actor,"work."+action,next.Id,$"{next.Issue} v{next.Version} {next.State} {next.Done} {next.Calls} {next.Tokens} {next.Yen}");
        if(action is "plan" or "submit")TraceOrder(next);
        else IndexNode(next.Project,RefOf("order",next.Id),next.Version.ToString(),next.State);
        if(next.State is "cancelled" or "stopping" or "blocked" or "expired" or "revoked" or "quota_exceeded")
        {
            var item=GetIssue(next.Project,next.Issue);
            var p=Load<Project>("project/"+next.Project)!;
            foreach(var (id,g) in p.Members)
                if(g.Allows("manage") || (g.Allows("read") && id==item.Reporter))
                    PushNotice(p.Id,id,new(item.Id,item.Number,item.Revision,"workStop",
                        $"{next.StopReason} ／ {next.Calls}回・推定{next.Yen}円 ／ 委託を確認",DateTimeOffset.UtcNow));
        }
        return next;
    }

    WorkScope[] Mandates(Project p,Guid issue)
    {
        var result=new List<WorkScope>();
        foreach(var id in RequirementIndex(ImpactKey(p.Id,issue)).Items)
        {
            var bill=ReadBill(p.Id,id);
            if(Tally(p,bill).Status!="approved")throw new Denied(409);
            result.Add(new(id,bill.Revision,BillDigest(p.Id,bill)));
        }
        return result.ToArray();
    }

    string? InvalidWork(Project p,WorkOrder w)
    {
        var now=DateTimeOffset.UtcNow;
        if(w.State=="active" && (w.Permit!=null? w.Permit!=CurrentStamp(p,w.Issue):
            OrderRestriction(Policy(p.Id,null),Policy(p.Id,w.Issue),w)>0))return "policy_changed";
        if(w.Lease<=now)return "lease_lost";
        if(w.Plan.Dependencies.Any(id=>GetIssue(p.Id,id).Resolution==null))return "dependency";
        if(w.Deadline<=now)return "expired";
        if(Governance(p.Id,w.Issue)!=w.Roles)return "revoked";
        try
        {
            ResolveRoles(p,w.Issue,new(w.Revision,w.Roles.Builder.Session,w.Roles.Supervisor.Session,w.Roles.Judge.Session));
            if(!Mandates(p,w.Issue).SequenceEqual(w.Mandates))return "mandate_changed";
        }
        catch(Denied e){return e.Status==403?"revoked":"mandate_changed";}
        return null;
    }

    WorkOrder Reconcile(Project p,WorkOrder order,bool restore=false)
    {
        if(!order.Running)return order;
        var reason=restore?"restored":InvalidWork(p,order);
        if(reason==null || (order.State=="stopping" && reason is not ("lease_lost" or "restored")))return order;
        var state=reason is "lease_lost" or "restored"?"blocked":order.State=="active"?"stopping":
            reason=="expired"?"expired":"revoked";
        return RecordWork(order with {State=state,StopReason=reason},null,"interrupt");
    }

    void SweepOrders(bool restore)
    {
        foreach(var pointer in ActiveOrders())
            Reconcile(Load<Project>("project/"+pointer.Project)!,OrderAt(pointer.Project,pointer.Id),restore);
    }

    void RequireSubmission(Project p,Issue item)
    {
        var order=LatestOrder(p.Id,item.Id);
        if(order==null && RequirementIndex(ImpactKey(p.Id,item.Id)).Items.Count==0)return;
        if(order is not {State:"submitted",Submission:{} delivery} || order.Revision!=item.Revision ||
           InvalidWork(p,order)!=null)throw new Denied(409);
        var meta=Meta(p.Id,delivery.File);
        if(meta.Expired || meta.DeleteReason!=null || Hash(Vault.Open(p.Id,delivery.File,meta))!=delivery.ArtifactDigest)
            throw new Denied(409);
    }
    static bool WorkPath(string? value,bool directory=false)
    {
        if(string.IsNullOrWhiteSpace(value) || value.Length>220)return false;
        var path=directory?value.TrimEnd('/'):value;
        return !value.Contains("//") && path.Split('/').All(part=>
            Regex.IsMatch(part,@"\A[A-Za-z0-9_][A-Za-z0-9_.-]*\z") && !part.EndsWith('.') &&
            !Regex.IsMatch(part,@"(?i)^(con|prn|aux|nul|com[0-9]|lpt[0-9]|secrets?|credentials?|judiciary|workflows|id_rsa|id_ed25519|private_key)(\.|$)|\.(key|pem|pfx|p12|env)$"));
    }

    static bool MatchesPath(string path,string rule)=>rule.EndsWith('/')?
        path.StartsWith(rule,StringComparison.Ordinal):path.Equals(rule,StringComparison.Ordinal);

    WorkOrder PlanWork(Project p,Issue issue,ChangeRoles roles,Guid actor,WorkInput r,WorkOrder? prior)
    {
        if(issue.State!="working" || issue.Revision!=r.Revision || prior?.Running==true ||
           prior?.State=="blocked" || prior?.Revision==r.Revision)throw new Denied(409);
        if(!Regex.IsMatch(r.Wbs??"", @"\A[A-Za-z0-9][A-Za-z0-9._-]{0,95}\z") ||
            r.Tasks is not {Length:>0 and <=32} || r.Tasks.Any(x=>!Filled(x,160)) ||
            r.Allowed is not {Length:>0 and <=32} || r.Denied is not {Length:<=32} ||
            r.Allowed.Concat(r.Denied).Any(x=>!WorkPath(x,true)) ||
            r.Seconds is <1 or >86400 || r.MaxAttempts is <1 or >10 || r.MaxCalls is <1 or >1000 ||
            r.MaxTokens is <1 or >10000000 || r.MaxYen is <0 or >10000000)throw new Denied(400);
        var dependencies=issue.Fields.Dependencies??[];
        if(dependencies.Any(id=>GetIssue(p.Id,id).Resolution==null))throw new Denied(409);
        var mandates=Mandates(p,issue.Id);
        if(mandates.Length==0 || !mandates.Any(m=>ReadBill(p.Id,m.Requirement).Text.Issues.Contains(issue.Id)))
            throw new Denied(409);
        var now=DateTimeOffset.UtcNow;
        var deadline=now.AddSeconds(r.Seconds);
        if(deadline>roles.Builder.Expires || deadline>roles.Supervisor.Expires || deadline>roles.Judge.Expires)
            throw new Denied(409);
        var limits=Limits(p.Id);
        var budget=BudgetPath(p.Id,now);
        int reserved=Load<WorkBudget>(budget)?.Yen??0;
        if(r.Capacity=="exhausted" || reserved+r.MaxYen>limits.MonthlyYen ||
            ActiveOrders().Count(x=>x.Project==p.Id)>=limits.Concurrent)throw new Denied(429);
        // Reserve the whole estimate. Lost connections must not manufacture fresh spending capacity.
        Save(budget,new WorkBudget(reserved+r.MaxYen));
        var plan=new WorkPlan(r.Wbs!,r.Tasks,r.Allowed,r.Denied,r.MaxAttempts,r.MaxCalls,r.MaxTokens,r.MaxYen,dependencies,r.Seconds);
        var order=new WorkOrder(Guid.NewGuid(),p.Id,issue.Id,r.Revision,roles,mandates,plan,
            now,deadline,r.Capacity??"unknown",Previous:prior?.Id);
        NumberDecision(p.Id,order.Id);
        Save(LatestPath(p.Id,issue.Id),new GuidRef(order.Id));
        return RecordWork(order,actor,"plan");
    }

    WorkOrder CancelWork(WorkOrder order,Guid actor,string? reason)
    {
        if(!Filled(reason,500))throw new Denied(400);
        if(order.State is not ("active" or "waiting"))throw new Denied(409);
        return RecordWork(order with {State=order.State=="active"?"stopping":"cancelled",
            StopReason="cancelled",Reason=reason},actor,"cancel");
    }

    object StopWork(WorkOrder order,Guid actor,string cause,int status)
    {
        RecordWork(order with {State=order.State=="active"?"stopping":"quota_exceeded",StopReason=cause},actor,"stop");
        return new WorkRefusal(order.Id,status);
    }

    public object Work(Principal principal,WorkInput r)
    {
        var (user,client)=principal;
        var p=Require(client.Project,user.Id,"read");
        var roles=Governance(p.Id,r.Issue)??throw new Denied(403);
        bool supervisor=roles.Supervisor.Session==client.Id;
        if(!supervisor && client.Id!=roles.Builder.Session)throw new Denied(403);
        if(r.Action!="status" && supervisor!=(r.Action is "plan" or "cancel" or "inspect"))throw new Denied(403);
        var issue=GetIssue(p.Id,r.Issue);
        var prior=LatestOrder(p.Id,r.Issue);
        if(r.Action=="plan")
        {
            if(new[]{"implement","submit"}.Any(op=>Decision(Policy(p.Id,null),Policy(p.Id,r.Issue),op)==2)){
                Remember(p.Id,r.Issue,user.Id,"deny","実装または提出が禁止されているため予約なし",issue.Revision);
                return new WorkRefusal(r.Issue,403);
            }
            ResolveRoles(p,r.Issue,new(r.Revision,roles.Builder.Session,roles.Supervisor.Session,roles.Judge.Session));
            return PlanWork(p,issue,roles,user.Id,r,prior).View();
        }
        if(prior==null)throw new Denied(404);
        var w=Reconcile(p,prior);
        if(r.Action=="status")return w.View();
        if(w.Id!=r.Order || w.Version!=r.Version || w.Roles!=roles)
            return new WorkRefusal(w.Id,409);
        object SaveStep(WorkOrder step)=>RecordWork(step,user.Id,r.Action).View();
        if(r.Action=="inspect")
        {
            if(w.Submission==null || InvalidWork(p,w)!=null)throw new Denied(409);
            var meta=Meta(p.Id,w.Submission.File);
            if(meta.DeleteReason!=null || meta.Expired)throw new Denied(410);
            var data=Vault.Open(p.Id,w.Submission.File,meta);
            if(Hash(data)!=w.Submission.ArtifactDigest)throw new Denied(409);
            return JsonSerializer.Deserialize<JsonElement>(data);
        }
        if(r.Action=="cancel")return CancelWork(w,user.Id,r.Reason).View();
        if(r.Action=="stopped" && w.State=="stopping")
            return SaveStep(w with {State="cancelled",Lease=null});
        if(w.Revision!=issue.Revision || issue.State!="working")throw new Denied(409);
        var lease=DateTimeOffset.UtcNow.AddSeconds(60);
        if(r.Action=="claim" && w.State=="waiting")
        {
            if(CheckClaim(p,w,user.Id) is {} refusal)return refusal;
            return SaveStep(w with {State="active",Attempts=w.Attempts+1,Lease=lease,Started=w.Started??DateTimeOffset.UtcNow,
                Reason=null,Permit=CurrentStamp(p,w.Issue)});
        }
        if(w.State!="active")throw new Denied(409);
        if(r.Action=="heartbeat")
        {
            Save(OrderPath(w.Project,w.Id),w with {Lease=lease});
            return (w with {Lease=lease}).View();
        }
        if(r.Action is not ("progress" or "submit" or "fail"))throw new Denied(409);
        if(r.Tokens is null or <0 || r.Yen is null or <0 ||
           (r.Action!="fail" && (r.Done<w.Done || r.Done>w.Plan.Tasks.Length)))throw new Denied(400);
        bool exceeds=r.Tokens>w.Plan.MaxTokens-w.Tokens || r.Yen>w.Plan.MaxYen-w.Yen;
        var next=w with {Calls=w.Calls+1,Tokens=(int)Math.Min(int.MaxValue,(long)w.Tokens+r.Tokens.Value),
            Yen=(int)Math.Min(int.MaxValue,(long)w.Yen+r.Yen.Value),Lease=lease,Capacity=r.Capacity??w.Capacity};
        if(exceeds || next.Capacity=="exhausted" || (r.Action!="submit" &&
            (next.Calls>=w.Plan.MaxCalls || next.Tokens>=w.Plan.MaxTokens ||
             (w.Plan.MaxYen>0 && next.Yen>=w.Plan.MaxYen))))
            return StopWork(next,user.Id,"quota_exceeded",429);
        if(r.Action=="fail")
        {
            if(!Filled(r.Reason,500))throw new Denied(400);
            var exhausted=w.Attempts>=w.Plan.MaxAttempts;
            return SaveStep(next with {State=exhausted?"quota_exceeded":"waiting",Done=0,Lease=null,
                StopReason=exhausted?"attempt_limit":null,Reason=r.Reason});
        }
        if(r.Action=="progress")return SaveStep(next with {Done=r.Done});
        if(r.Done!=w.Plan.Tasks.Length || !Filled(r.SelfTest,4000) || r.Files is not {Length:>0 and <=64})
            return StopWork(next,user.Id,"evidence_missing",400);
        var paths=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach(var file in r.Files)
        {
            if(file==null || file.Content==null || !WorkPath(file.Path) || !paths.Add(file.Path) ||
               file.Content.Contains("-----BEGIN PRIVATE KEY-----") || file.Content.Contains("-----BEGIN RSA PRIVATE KEY-----") ||
               !w.Plan.Allowed.Any(a=>MatchesPath(file.Path,a)) || w.Plan.Denied.Any(a=>
                   file.Path.Equals(a.TrimEnd('/'),StringComparison.OrdinalIgnoreCase) ||
                   file.Path.StartsWith(a.TrimEnd('/')+"/",StringComparison.OrdinalIgnoreCase)))
                return StopWork(next,user.Id,"isolation_denied",403);
        }
        foreach(var path in paths)
        {
            int pos=path.IndexOf('/');
            while(pos>=0)
            {
                if(paths.Contains(path[..pos]))return StopWork(next,user.Id,"isolation_denied",403);
                pos=path.IndexOf('/',pos+1);
            }
        }
        var bytes=JsonSerializer.SerializeToUtf8Bytes(new {w.Id,w.Attempts,w.Mandates,
            files=r.Files.OrderBy(f=>f.Path,StringComparer.Ordinal),origin="self_test",r.SelfTest});
        if(bytes.Length>1048576 || Used(p.Id)+bytes.Length>Rules(p.Id).QuotaBytes)
            return StopWork(next,user.Id,"storage_limit",413);
        // Ordinary attachment grants must not open an implementation to an uncommitted judge.
        var fileId=Guid.NewGuid();
        var metadata=new Attachment("work",Hash(bytes),bytes.Length,
            Rules(p.Id).RetentionSeconds is int ttl?DateTimeOffset.UtcNow.AddSeconds(ttl):null,Category:"source");
        Register(p.Id,fileId,metadata);
        Vault.Seal(p.Id,fileId,metadata,bytes);
        var delivery=new Delivery(fileId,metadata.Digest,"self_test",DateTimeOffset.UtcNow,w.Attempts);
        return SaveStep(next with {State="submitted",Submission=delivery,Done=r.Done,Lease=null});
    }

    public object ManageOrder(Guid project,Guid issue,Human actor,WorkCancel? cancel=null)
    {
        var p=Require(project,actor.Id,"manage");
        GetIssue(project,issue);
        if(LatestOrder(project,issue) is not {} latest)
        {
            if(cancel!=null) throw new Denied(404);
            return new {state="none"};
        }
        var order=Reconcile(p,latest);
        if(cancel==null)return order.View();
        if(cancel.Version!=order.Version || cancel.Order!=order.Id)throw new Denied(409);
        return CancelWork(order,actor.Id,cancel.Reason).View();
    }
}

static partial class AccessApi
{
    static void MapWork(RouteGroupBuilder routes)
    {
        const string policy="/{issue:guid}/delegation";
        routes.MapGet(policy,(HttpContext c,Guid id,Guid issue)=>Results.Ok(Db(c).DelegationView(id,issue,Actor(c))));
        routes.MapPut(policy,(HttpContext c,Guid id,Guid issue,PolicyEdit edit)=>
            Results.Ok(Db(c).ChangeDelegation(id,issue,Actor(c),edit)));
        routes.MapPost(policy+"/decision",(HttpContext c,Guid id,Guid issue,WorkConsent input)=>
            Results.Ok(Db(c).DecideWork(id,issue,Actor(c),input)));
        routes.MapGet("/{issue:guid}/work",(HttpContext c,Guid id,Guid issue)=>
            Results.Ok(Db(c).ManageOrder(id,issue,Actor(c))));
        routes.MapPost("/{issue:guid}/work/cancel",(HttpContext c,Guid id,Guid issue,WorkCancel cancel)=>
            Results.Ok(Db(c).ManageOrder(id,issue,Actor(c),cancel)));
        routes.MapGet("/work-limits",(HttpContext c,Guid id)=>Results.Ok(Db(c).WorkLimits(id,Actor(c))));
        routes.MapPut("/work-limits",(HttpContext c,Guid id,WorkLimit limits)=>
            Results.Ok(Db(c).WorkLimits(id,Actor(c),limits)));
    }
}
