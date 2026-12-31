using System.Text.Json;
using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record OpsDeploymentPlan(int Issue,int IssueRevision,string Service,string Environment,string Version,
    Guid Owner,DateTimeOffset Scheduled,string Reason,string Impact,string? Verification,string? Notify,
    string? RollbackIf,string? RollbackHow,string? Check,string? Build=null,int? Proposal=null,int? Explanation=null);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record OpsDeploymentInput(Guid RequestId,int Revision,string Action,string Basis,
    OpsDeploymentPlan? Plan=null,string? Observed=null);
record OpsDeploymentOrigin(Guid Issue,Guid? Release,Guid? Explanation,Guid OwnerTerm);
record OpsDeployment(int Number,int Revision,int Edition,string State,OpsDeploymentPlan Plan,OpsDeploymentOrigin Origin,
    Guid? ApprovedBy,Guid ApprovalTerm,Guid? AuthorizedBy,int? ReleaseDirectory,DateTimeOffset At);
record OpsDeploymentEvent(int Revision,int Edition,string Action,string Actor,DateTimeOffset At,string Basis,
    string? Observed,OpsDeploymentPlan? Plan);
record DeploymentCheck(string[] Missing,bool Stale,ReleaseRef? Ledger,BuildReport? Build,ExplanationJob? Explanation);

sealed partial class Store
{
    static string DeploymentRoot(Guid p)=>OpsRoot(p)+"/changes";
    static string DeploymentKey(Guid p,int n)=>DeploymentRoot(p)+"/"+n;
    OpsDeployment DeploymentAt(Guid p,int n)=>n<1?throw new Denied(400):
        Load<OpsDeployment>(DeploymentKey(p,n))??throw new Denied(404);
    IEnumerable<OpsDeployment> DeploymentsOf(Guid p)
    {
        for(int n=Count(DeploymentRoot(p));n>0;n--)yield return DeploymentAt(p,n);
    }
    ReleaseRef? LedgerRelease(Guid p,string version)=>
        RefToken(version) && Load<GuidRef>($"trace/tag/{p}/{version}") is {} id?
            Load<ReleaseRef>($"trace/release/{p}/{id.Id}")??throw new Denied(503):null;

    Issue OpsIssue(Guid p,int number)
    {
        if(number<=0 || number>Count($"count/{p}"))throw new Denied(404);
        var found=Load<List<IssueRef>>($"refs/{p}/{(number-1)/PageSize}")?.SingleOrDefault(x=>x.Number==number);
        return GetIssue(p,found?.Id??throw new Denied(404));
    }

    IEnumerable<(string Id,BuildReport Build)> DeploymentBuilds(Guid p,ReleaseRef? release)
    {
        if(release==null)yield break;
        var path=$"trace/out/{p}/submission/{release.Artifact.ToUpperInvariant()}";
        for(int n=Count(path);n>0;n--)
        {
            var edge=Load<GuidRef>(path+"/"+n)??throw new Denied(503);
            if(Load<TraceEdge>($"trace/link/{p}/{edge.Id}") is not
                {Removed:null,Manual:false,Relation:"tested_by",To:{Type:"ci_run"} target})continue;
            if(Load<BuildReport>($"trace/ci/{p}/{target.Id}") is {} run && run.Issue==release.Issue &&
                string.Equals(run.Artifact,release.Artifact,StringComparison.OrdinalIgnoreCase) &&
                (run.Repository==null || GitHubSettings.Read(p).Repositories.Contains(run.Repository,StringComparer.OrdinalIgnoreCase)))
                yield return (target.Id,run);
        }
    }
    public object DeploymentSources(Guid p,Human user,int number,string? tag)
    {
        Require(p,user.Id,"read");
        var issue=OpsIssue(p,number);
        var release=tag==null?null:LedgerRelease(p,tag);
        if(release!=null && release.Issue!=issue.Id)throw new Denied(409);
        return new {issue.Number,issue.Revision,issue.Fields.Title,issue.Fields.TargetVersion,
            release=release?.Tag,runs=DeploymentBuilds(p,release).Select(row=>new {
                row.Id,row.Build.Run,row.Build.Outcome,row.Build.Passed,row.Build.Failed,row.Build.Commit}).ToArray()};
    }

    ExplanationJob? DeploymentExplanation(Guid p,OpsDeploymentPlan plan)
    {
        if(plan.Proposal is not int proposal || plan.Explanation is not int index ||
            Load<ExplanationJob>($"{ExplanationKey(p)}/{proposal}/{index}") is not {Canceled:false,Result:not null} job)return null;
        var source=ChangeAt(p,proposal);
        return source.Status=="approved" && ActiveVersion(p,source) && job.Input.Version==source.Id?job:null;
    }
    static OpsDeploymentPlan ValidateDeployment(OpsDeploymentPlan x)
    {
        if(x.Scheduled==default || x.Owner==Guid.Empty || x.Issue<1 || x.IssueRevision<1 ||
            x.Build!=null && !Sha(x.Build) || x.Proposal.HasValue!=x.Explanation.HasValue ||
            x.Proposal is <=0 || x.Explanation is <=0)throw new Denied(400);
        static string? Note(string? s)=>string.IsNullOrWhiteSpace(s)?null:OpsText(s);
        return x with {Service=OpsText(x.Service,100,true),Environment=OpsText(x.Environment,100,true),
            Version=OpsText(x.Version,100,true),Reason=OpsText(x.Reason),Impact=OpsText(x.Impact),
            Scheduled=x.Scheduled.ToUniversalTime(),Verification=Note(x.Verification),Notify=Note(x.Notify),
            RollbackIf=Note(x.RollbackIf),RollbackHow=Note(x.RollbackHow),Check=Note(x.Check)};
    }

    DeploymentCheck InspectDeployment(Project project,OpsDeployment item)
    {
        var p=project.Id;
        var plan=item.Plan;
        var issue=GetIssue(p,item.Origin.Issue);
        var release=LedgerRelease(p,plan.Version);
        var explanation=DeploymentExplanation(p,plan);
        List<string> missing=[];
        if(plan.Verification==null)missing.Add("verification");
        if(plan.Notify==null)missing.Add("notify");
        if(plan.RollbackIf==null)missing.Add("rollbackIf");
        if(plan.RollbackHow==null)missing.Add("rollbackHow");
        if(plan.Check==null)missing.Add("check");
        var run=plan.Build==null?null:DeploymentBuilds(p,release).FirstOrDefault(r=>r.Id==plan.Build).Build;
        if(release!=null && run==null)missing.Add("build");
        if(run!=null && run.Outcome!="pass")missing.Add("failed");
        if(!string.IsNullOrEmpty(issue.Fields.TargetVersion) && issue.Fields.TargetVersion!=plan.Version)
            missing.Add("version");
        var count=missing.Count;
        if(issue.Revision!=plan.IssueRevision)missing.Add("issueChanged");
        if(release?.Id!=item.Origin.Release || release!=null && release.Issue!=issue.Id)missing.Add("releaseChanged");
        if(plan.Build!=null && run==null)missing.Add("lostBuild");
        if(item.Origin.Explanation!=explanation?.Id)missing.Add("lostExplanation");
        if(Operator(project,plan.Owner)==null || item.Origin.OwnerTerm!=TermFor(p,plan.Owner,"write"))
            missing.Add("lostOperator");
        if(item.ApprovedBy is Guid approver && (!DocumentReviewer(project,approver,"approve") ||
            item.ApprovalTerm!=TermFor(p,approver,"approve")))missing.Add("lostApproval");
        if(item.AuthorizedBy is Guid publisher && (!DocumentReviewer(project,publisher,"environment") ||
            item.ReleaseDirectory!=project.Revision))missing.Add("lostAuthorization");
        return new(missing.ToArray(),count!=missing.Count,release?.Issue==issue.Id?release:null,run,explanation);
    }

    static string[] DeploymentActions(Project project,Guid user,OpsDeployment item,DeploymentCheck check)
    {
        var grant=project.Members[user];
        var responder=grant.Allows("write") && (user==item.Plan.Owner || grant.Allows("manage"));
        if(item.State is "applied" or "failed" or "rolledBack")
        {
            List<string> record=[];
            // Record actual recovery after a revocation or rollback without reusing an earlier release decision.
            if(responder && item.State is "applied" or "failed")record.Add("rollback");
            if(responder && item.State=="applied")record.Add("fail");
            if(responder)record.Add("confirm");
            return record.ToArray();
        }
        if(item.State is not ("requested" or "approved" or "authorized"))return [];
        List<string> actions=[];
        if(check.Missing.Length==0)
        {
            if(item.State=="requested" && grant.Allows("approve"))actions.Add("approve");
            if(item.State=="approved" && grant.Allows("environment"))actions.Add("authorize");
            if(item.State=="authorized" && responder)actions.AddRange(["apply","fail"]);
        }
        if(responder || grant.Allows("approve") || grant.Allows("environment"))actions.Add("defer");
        if(responder)actions.Add("revise");
        return actions.ToArray();
    }

    public object DeploymentList(Guid p,Human actor)
    {
        var project=Require(p,actor.Id,"read");
        var can=project.Members[actor.Id].Allows("write");
        return new {canWrite=can,viewer=actor.Id,operators=can?Operators(project):[],
            items=DeploymentsOf(p).Select(x=>new {x.Number,x.State,x.Edition,x.At,x.Plan.Service,x.Plan.Environment,
                x.Plan.Version,x.Plan.Scheduled,x.Plan.Issue,owner=project.Members.GetValueOrDefault(x.Plan.Owner)?.Caption()})
                .ToArray()};
    }

    public object DeploymentDetail(Guid p,Human actor,int number)
    {
        var project=Require(p,actor.Id,"read");
        var item=DeploymentAt(p,number);
        var plan=item.Plan;
        var check=InspectDeployment(project,item);
        var job=check.Explanation;
        var answer=job?.Result;
        var source=GetIssue(p,item.Origin.Issue);
        var ci=check.Build;
        var incidentRefs=IncidentsOf(p).Where(x=>x.Service==plan.Service && x.Environment==plan.Environment &&
                (x.Version==plan.Version || ActiveWork(WorkLinkKey(p,x.Number)).Any(link=>link.Issue==source.Id)))
            .Select(x=>new {x.Number,x.Service,x.Environment,x.Version,x.State}).ToArray();
        return new {item.Number,item.Revision,item.Edition,item.State,plan,source.Fields.Title,
            owner=project.Members.GetValueOrDefault(plan.Owner)?.Caption(),
            actions=DeploymentActions(project,actor.Id,item,check),issues=check.Missing,check.Stale,
            incidents=incidentRefs,ledger=check.Ledger==null?null:new {check.Ledger.Tag,check.Ledger.At,check.Ledger.Artifact},
            ci=ci==null?null:new {ci.Run,ci.Outcome,ci.Passed,ci.Failed,ci.Commit,ci.LogDigest},
            explanation=answer==null?null:new {job!.Agent,job.Input.Source,answer.Summary,answer.Steps,
                answer.Counterexample,answer.Question,answer.Answer,answer.TestLine,answer.Limits},
            steps=Enumerable.Range(1,item.Revision).Select(i=>Load<OpsDeploymentEvent>(
                DeploymentKey(p,number)+"/history/"+i)??throw new Denied(503)).ToArray()};
    }

    public object RecordDeployment(Guid p,Human actor,int number,OpsDeploymentInput input)
    {
        var project=Require(p,actor.Id,"read");
        var grant=project.Members[actor.Id];
        if(number<0 || input.RequestId==Guid.Empty || (number==0)!=(input.Action=="request") ||
           (input.Action is "request" or "revise")!=(input.Plan!=null) ||
           (input.Action is "apply" or "rollback" or "fail" or "confirm")!=(input.Observed!=null))
            throw new Denied(400);
        var basis=OpsText(input.Basis);
        var observed=input.Observed==null?null:OpsText(input.Observed,100,true);
        var root=DeploymentRoot(p);
        var receipt=root+"/receipts/"+actor.Id+"/"+input.RequestId;
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(new {number,input}));
        if(Load<OperationsReceipt>(receipt) is {} previous)
        {
            if(previous.Digest!=digest)throw new Denied(409);
            return new {previous.Number,repeated=true};
        }
        var old=number==0?null:DeploymentAt(p,number);
        if((old?.Revision??0)!=input.Revision)throw new Denied(409);
        if(old!=null)
        {
            var control=InspectDeployment(project,old);
            if(!DeploymentActions(project,actor.Id,old,control).Contains(input.Action))
                throw new Denied(control.Missing.Length>0?409:403);
        }
        var now=DateTimeOffset.UtcNow;
        var revision=checked(input.Revision+1);
        OpsDeployment next;
        if(input.Plan!=null)
        {
            if(!grant.Allows("write"))throw new Denied(403);
            var plan=ValidateDeployment(input.Plan);
            if(Operator(project,plan.Owner)==null)throw new Denied(409);
            var issue=OpsIssue(p,plan.Issue);
            var release=LedgerRelease(p,plan.Version);
            var explanation=DeploymentExplanation(p,plan);
            if(issue.Revision!=plan.IssueRevision || release!=null && issue.Id!=release.Issue ||
                plan.Build!=null && !DeploymentBuilds(p,release).Any(x=>x.Id==plan.Build) ||
                plan.Explanation!=null && explanation==null)throw new Denied(409);
            if(number==0)
            {
                number=checked(Count(root)+1);
                Save(root,new IssueCount(number));
            }
            next=new(number,revision,(old?.Edition??0)+1,"requested",plan,
                new(issue.Id,release?.Id,explanation?.Id,TermFor(p,plan.Owner,"write")),null,Guid.Empty,null,null,now);
        }
        else
        {
            if(old==null)throw new Denied(400);
            if(input.Action=="apply" && observed!=old.Plan.Version)throw new Denied(409);
            if(input.Action=="rollback" && observed==old.Plan.Version)throw new Denied(409);
            if(input.Action=="confirm")
            {
                var prior=Load<OpsDeploymentEvent>(DeploymentKey(p,number)+"/history/"+old.Revision)??throw new Denied(503);
                if(observed!=prior.Observed)throw new Denied(409);
            }
            next=(input.Action switch {
                "approve"=>old with {State="approved",ApprovedBy=actor.Id,ApprovalTerm=TermFor(p,actor.Id,"approve")},
                "authorize"=>old with {State="authorized",AuthorizedBy=actor.Id,ReleaseDirectory=project.Revision},
                "apply"=>old with {State="applied"},
                "fail"=>old with {State="failed"},
                "rollback"=>old with {State="rolledBack"},
                "defer"=>old with {State="deferred"},
                "confirm"=>old with {State=old.State=="rolledBack"?"rollbackConfirmed":
                    old.State=="failed"?"failureConfirmed":"confirmed"},
                _=>throw new Denied(400)
            }) with {Revision=revision,At=now};
        }
        var path=DeploymentKey(p,number);
        Save(path,next);
        Save(path+"/history/"+revision,new OpsDeploymentEvent(revision,next.Edition,input.Action,actor.Name,now,
            basis,observed,input.Plan==null?null:next.Plan));
        Save(receipt,new OperationsReceipt(digest,number));
        Log(p,actor.Id,"operations.change."+input.Action,next.Origin.Issue,$"CHG-{number} v{revision}");
        return new {number,repeated=false};
    }
}
