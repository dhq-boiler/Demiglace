using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;

record CourtCheck(string Category,bool? Required,string? Reason,string? Procedure,string? Expected,string? Environment=null);
record CourtPolicy(int Revision,string[] Mandatory);
record TestCharter(Guid Id,Guid Issue,string Basis,WorkScope[] Requirements,CourtCheck[] Checks,
    AgentSeat Judge,DateTimeOffset LockedAt);
record CourtTrial(Guid Plan,string Artifact,string Category,Guid Trial,string Environment,
    string Observation,string Counterexample,string Outcome,string Digest,AgentSeat Judge);
record CourtDisclosure(Guid Plan,string Artifact,Guid Judge,DateTimeOffset At);
record TrialLink(Guid File,string Hash,Guid Trial);
record Finding(Guid Id,Guid Plan,string? Artifact,string Status,string Reason,string[] Missing,
    string[] Failed,string Next,Guid[] Trials,Guid Judge,DateTimeOffset At);
record CourtInput(Guid Issue,string Action,string? Basis,CourtCheck[]? Checks,Guid Plan,string? Artifact,
    string? Category,Guid Trial,string? Environment,string? Observation,string? Counterexample,
    string? Outcome,byte[]? Evidence,string? Digest)
{
    public static readonly string[] Categories=["unit","integration","system","regression","ux",
        "accessibility","performance","security","device"];
    static readonly string[] Sample=["plan","artifact","category","trial","environment","observation",
        "counterexample","outcome","evidence","digest"];
    public static readonly string[] Fields=["issue","action","basis?","checks?",..Sample.Select(x=>x+"?")];
    public static object Schema()
    {
        var text=new {type="string"};
        var category=new {type="string",@enum=Categories};
        var uuid=new {type="string",format="uuid"};
        return new {type="object",additionalProperties=false,required=new[]{"issue","action"},
            properties=new {issue=uuid,action=new {type="string",@enum=new[]{"basis","lock","inspect","record","decide"}},
                plan=uuid,trial=uuid,basis=text,artifact=text,category,environment=text,observation=text,
                counterexample=text,outcome=new {type="string",@enum=new[]{"pass","fail"}},
                evidence=new {type="string",description="独立テストの証拠をBase64化"},digest=new {type="string",description="復号後の証拠のSHA-256"},
                checks=new {type="array",minItems=9,maxItems=9,items=new {type="object",additionalProperties=false,
                    required=new[]{"category","required"},properties=new {category,required=new {type="boolean"},
                        reason=text,procedure=text,expected=text,environment=text}}}}};
    }

    static readonly JsonSerializerOptions Strict=new(){
        PropertyNamingPolicy=JsonNamingPolicy.CamelCase,UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow,
        AllowDuplicateProperties=false
    };
    public static CourtInput Parse(JsonElement input)
    {
        var r=input.Deserialize<CourtInput>(Strict)??throw new Denied(400);
        string[] fields=r.Action switch {
            "basis"=>[], "lock"=>["basis","checks"], "inspect" or "decide"=>["plan"],
            "record"=>Sample, _=>throw new Denied(400)
        };
        if(!input.EnumerateObject().Select(x=>x.Name).ToHashSet().SetEquals(["issue","action",..fields]))
            throw new Denied(400);
        return r;
    }
}

sealed partial class Store
{
    static string CourtRoot(Guid project,Guid issue)=>$"court/{project}/{issue}";
    CourtPolicy PolicyFor(Guid project)=>Load<CourtPolicy>($"court/policy/{project}")??new(0,["system"]);

    public CourtPolicy SetCourtPolicy(Guid project,Human actor,CourtPolicy? input=null)
    {
        Require(project,actor.Id,"environment");
        var current=PolicyFor(project);
        if(input==null)return current;
        if(current.Revision!=input.Revision)throw new Denied(409);
        if(input.Mandatory is not {Length:>0} required || required.Distinct().Count()!=required.Length ||
           required.Except(CourtInput.Categories).Any() || current.Mandatory.Except(required).Any())throw new Denied(400);
        if(required.Length==current.Mandatory.Length)return current;
        var saved=new CourtPolicy(checked(current.Revision+1),required.Order(StringComparer.Ordinal).ToArray());
        Save($"court/policy/{project}",saved);
        Log(project,actor.Id,"court.policy",project,$"v{saved.Revision} {string.Join(',',saved.Mandatory)}");
        return saved;
    }

    string BasisFor(Project p,Guid issue,WorkScope[] mandates) =>
        Hash(JsonSerializer.SerializeToUtf8Bytes(new {p.Id,issue,mandates,policy=PolicyFor(p.Id)}));

    static void ValidateChecks(CourtCheck[]? checks,CourtPolicy policy)
    {
        if(checks==null || checks.Length!=CourtInput.Categories.Length ||
           checks.Any(c=>c==null || c.Required==null || c.Reason?.Length>1000 ||
               (c.Environment!=null && !Filled(c.Environment,500)) || c.Expected?.Length>1000 || c.Procedure?.Length>2000 ||
               (c.Required==true ? !Filled(c.Expected,1000)||!Filled(c.Procedure,2000) : !Filled(c.Reason,1000))) ||
           CourtInput.Categories.Except(checks.Select(x=>x.Category)).Any())throw new Denied(400);
        var required=checks.Where(c=>c.Required==true).Select(c=>c.Category).ToArray();
        if(required.Length==0)throw new Denied(422);
        if(policy.Mandatory.Except(required).Any())throw new Denied(403);
    }

    byte[]? VerifiedCourtFile(Guid project,Guid file,string kind,string digest)
    {
        try
        {
            var meta=Meta(project,file);
            if(meta.Kind!=kind || meta.Expired || meta.DeleteReason!=null || meta.Digest!=digest)return null;
            var bytes=Vault.Open(project,file,meta);
            return Hash(bytes)==digest?bytes:null;
        }
        catch(Exception e) when(e is CryptographicException or IOException or InvalidDataException or Denied or UnauthorizedAccessException)
        {return null;}
    }

    public object Judiciary(Principal actor,CourtInput r)
    {
        var (user,client)=actor;
        var p=Require(client.Project,user.Id,"read");
        var issue=GetIssue(p.Id,r.Issue);
        var roles=Governance(p.Id,issue.Id)??throw new Denied(403);
        if(roles.Judge.Session!=client.Id || roles.Judge.Owner!=user.Id ||
           Seat(p,issue.Id,client.Id,"approve","judge")!=roles.Judge)
        {
            var reason=roles.Builder.Owner==user.Id?"builder_conflict":
                roles.Supervisor.Owner==user.Id?"supervisor_conflict":"judge_unassigned";
            throw new Denied(403,$"{r.Action} {issue.Id} {reason}");
        }
        if(issue.State=="done" && r.Action is "decide" or "lock" or "record")throw new Denied(409);
        var root=CourtRoot(p.Id,issue.Id);
        var policy=PolicyFor(p.Id);
        if(r.Action is "basis" or "lock")
        {
            if(issue.State is not ("working" or "review"))throw new Denied(409);
            var requirements=Mandates(p,issue.Id);
            if(!requirements.Any(m=>ReadBill(p.Id,m.Requirement).Text.Issues.Contains(issue.Id)))throw new Denied(409);
            var basis=BasisFor(p,issue.Id,requirements);
            var path=$"{root}/basis/{basis}";
            var prior=Load<GuidRef>(path);
            if(r.Action=="basis")return new {basis,policy,requirements=requirements.Select(m=>{
                var bill=ReadBill(p.Id,m.Requirement);
                return new {m.Requirement,m.Revision,m.Digest,bill.Text.Title,bill.Text.Body,bill.Text.Acceptance};
            }).ToArray(),plan=prior==null?null:Load<TestCharter>($"{root}/plan/{prior.Id}")};
            if(prior!=null || r.Basis!=basis)throw new Denied(409);
            ValidateChecks(r.Checks,policy);
            var locked=new TestCharter(Guid.NewGuid(),issue.Id,basis,requirements,r.Checks!,roles.Judge,DateTimeOffset.UtcNow);
            Save($"{root}/plan/{locked.Id}",locked);
            Save(path,new GuidRef(locked.Id));
            Log(p.Id,user.Id,"court.lock",locked.Id,basis);
            TracePlan(p.Id,locked);
            return locked;
        }
        var plan=Load<TestCharter>($"{root}/plan/{r.Plan}")??throw new Denied(r.Action=="inspect"?403:409);
        var order=LatestOrder(p.Id,issue.Id);
        var delivery=order?.Submission;
        object Decide(string status,string reason,string next,string[] missing,string[] failed,Guid[] trials)
        {
            if(r.Action!="decide")throw new Denied(409);
            var finding=new Finding(Guid.NewGuid(),plan.Id,delivery?.ArtifactDigest,status,reason,missing,failed,next,
                trials,client.Id,DateTimeOffset.UtcNow);
            var history=$"{root}/findings";
            var index=checked(Count(history)+1);
            Save($"{history}/{index}",finding);
            Save(history,new IssueCount(index));
            Log(p.Id,user.Id,"court.decide",finding.Id,
                $"{plan.Id} {status} {reason} issue={issue.Id} v{issue.Revision} session={client.Id} artifact={delivery?.ArtifactDigest??"none"}");
            TraceDecision(p,issue,roles,finding,index);
            if(status=="合格")TryPmoCompletion(p,issue.Id);
            return finding;
        }
        object Incomplete(string cause)=>Decide("判定不能",cause,"司法による再検証",[],[],[]);
        WorkScope[] current;
        try {current=Mandates(p,issue.Id);}
        catch(Denied){return Decide("再審議","approval_invalid","人間による議決",[],[],[]);}
        if(!current.SequenceEqual(plan.Requirements))
            return Decide("再審議","requirements_changed","人間による要件の再確認",[],[],[]);
        if(plan.Basis!=BasisFor(p,issue.Id,current))return Incomplete("policy_changed");
        if(issue.State!="review" || order==null || order.State!="submitted" || delivery==null ||
           order.Revision+1!=issue.Revision || !order.Mandates.SequenceEqual(current) ||
           order.Roles!=roles || plan.Judge.Owner!=roles.Judge.Owner)return Incomplete("submission_mismatch");
        try {ResolveRoles(p,issue.Id,new(issue.Revision,roles.Builder.Session,roles.Supervisor.Session,roles.Judge.Session));}
        catch(Denied){return Incomplete("delegation_invalid");}
        var artifact=delivery.ArtifactDigest;
        var data=VerifiedCourtFile(p.Id,delivery.File,"work",artifact);
        if(data==null)return Incomplete("artifact_unavailable");
        var prefix=$"{root}/evidence/{plan.Id}/{artifact}";
        // A policy revision cannot make a previously disclosed artifact unseen again.
        var openingKey=$"{root}/opened/{artifact}";
        var opened=Load<CourtDisclosure>(openingKey);
        if(opened!=null && (opened.Plan!=plan.Id || opened.Artifact!=artifact ||
           opened.Judge!=client.Id || opened.At<=plan.LockedAt))return Incomplete("disclosure_mismatch");
        if(r.Action=="inspect")
        {
            using var document=JsonDocument.Parse(data);
            if(opened==null)
            {
                var at=DateTimeOffset.UtcNow;
                if(at<=plan.LockedAt)throw new Denied(409);
                Save(openingKey,new CourtDisclosure(plan.Id,artifact,client.Id,at));
            }
            Log(p.Id,user.Id,"court.inspect",plan.Id,artifact);
            return new {artifact,files=document.RootElement.GetProperty("files").Deserialize<ChangedFile[]>()};
        }
        if(opened==null)return Incomplete("unverified_disclosure");
        if(r.Action=="record")return RecordTrial(p,roles.Judge,r,plan,prefix,artifact);
        return AssessTrials(p,roles.Judge,plan,prefix,artifact,Decide);
    }

    object RecordTrial(Project p,AgentSeat judge,CourtInput r,TestCharter plan,string prefix,string artifact)
    {
        if(r.Artifact!=artifact)throw new Denied(409);
        var check=plan.Checks.SingleOrDefault(c=>c.Required==true && c.Category==r.Category);
        if(check?.Environment!=null && check.Environment!=r.Environment)throw new Denied(409);
        if(check==null || r.Trial==Guid.Empty ||
           !Filled(r.Environment,500) || !Filled(r.Observation,2000) || !Filled(r.Counterexample,2000) ||
           r.Outcome is not ("pass" or "fail") || r.Evidence is not {Length:>0 and <=65536} ||
           !string.Equals(Hash(r.Evidence),r.Digest,StringComparison.OrdinalIgnoreCase))throw new Denied(400);
        var trialKey=$"court/trial/{p.Id}/{r.Trial}";
        var key=$"{prefix}/{r.Category}";
        if(Load<GuidRef>(trialKey)!=null || Load<TrialLink>(key)!=null)throw new Denied(409);
        var record=new CourtTrial(plan.Id,artifact,r.Category!,r.Trial,r.Environment!,r.Observation!,
            r.Counterexample!,r.Outcome!,Hash(r.Evidence),judge);
        var data=JsonSerializer.SerializeToUtf8Bytes(new {record,bytes=r.Evidence});
        if(Used(p.Id)+data.Length>Rules(p.Id).QuotaBytes)throw new Denied(413);
        var file=Guid.NewGuid();
        var hash=Hash(data);
        var meta=new Attachment("judiciary",hash,data.Length,
            Rules(p.Id).RetentionSeconds is int ttl?DateTimeOffset.UtcNow.AddSeconds(ttl):null,Category:"log");
        Register(p.Id,file,meta);
        Vault.Seal(p.Id,file,meta,data);
        Save(trialKey,new GuidRef(file));
        Save(key,new TrialLink(file,hash,r.Trial));
        Log(p.Id,judge.Owner,"court.record",r.Trial,$"{plan.Id} {r.Category} {hash}");
        TraceTrial(p.Id,plan,r,file,hash);
        return new {r.Trial,file,hash};
    }

    object AssessTrials(Project p,AgentSeat judge,TestCharter plan,string prefix,string artifact,
        Func<string,string,string,string[],string[],Guid[],object> decide)
    {
        List<string> missing=[],failed=[];
        HashSet<Guid> trials=[];
        foreach(var check in plan.Checks.Where(c=>c.Required==true))
        {
            var link=Load<TrialLink>($"{prefix}/{check.Category}");
            var bytes=link==null?null:VerifiedCourtFile(p.Id,link.File,"judiciary",link.Hash);
            if(bytes==null || link==null){missing.Add(check.Category);continue;}
            try
            {
                using var doc=JsonDocument.Parse(bytes);
                var r=doc.RootElement.GetProperty("record").Deserialize<CourtTrial>();
                var content=doc.RootElement.GetProperty("bytes").GetBytesFromBase64();
                if(r==null || r.Plan!=plan.Id || r.Artifact!=artifact || r.Category!=check.Category ||
                   (check.Environment!=null && r.Environment!=check.Environment) ||
                   r.Trial!=link.Trial || r.Judge!=judge || r.Outcome is not ("pass" or "fail") ||
                   Load<GuidRef>($"court/trial/{p.Id}/{r.Trial}")?.Id!=link.File ||
                   content.Length==0 || Hash(content)!=r.Digest || !trials.Add(r.Trial))
                    missing.Add(check.Category);
                else if(r.Outcome=="fail")failed.Add(check.Category);
            }
            catch(Exception e) when(e is JsonException or FormatException or InvalidOperationException or KeyNotFoundException)
            {missing.Add(check.Category);}
        }
        if(missing.Count>0 || trials.Count==0)
            return decide("判定不能","missing_evidence","司法による不足証拠の確認",missing.ToArray(),failed.ToArray(),trials.ToArray());
        if(failed.Count>0)return decide("不合格","criteria_failed","行政への差し戻し",[],failed.ToArray(),trials.ToArray());
        return decide("合格","criteria_met","公開候補・別途承認が必要",[],[],trials.ToArray());
    }

    public object CourtHistory(Guid project,Guid issue,Human actor,int page)
    {
        var p=Find(project,actor.Id);
        GetIssue(p.Id,issue);
        if(!p.Members[actor.Id].Allows("manage") && !p.Members[actor.Id].Allows("audit"))throw new Denied(403);
        var root=CourtRoot(project,issue);
        var history=$"{root}/findings";
        int total=Count(history);
        if(page<0 || page>total/20)throw new Denied(400);
        int end=total-page*20;
        return new {historical=true,total,page,items=Enumerable.Range(0,Math.Min(20,end))
            .Select(i=>Load<Finding>($"{history}/{end-i}")).ToArray()};
    }
}

static partial class AccessApi
{
    static void MapCourt(RouteGroupBuilder routes)
    {
        routes.MapGet("/court-policy",(HttpContext c,Guid id)=>Results.Ok(Db(c).SetCourtPolicy(id,Actor(c))));
        routes.MapPut("/court-policy",(HttpContext c,Guid id,CourtPolicy input)=>Results.Ok(Db(c).SetCourtPolicy(id,Actor(c),input)));
        routes.MapGet("/{issue:guid}/findings",(HttpContext c,Guid id,Guid issue,int? page)=>
            Results.Ok(Db(c).CourtHistory(id,issue,Actor(c),page??0)));
    }
}
