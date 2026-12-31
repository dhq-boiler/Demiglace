using System.Security.Cryptography;
using System.Text;

record ReviewCommand(int Revision, int Sequence, string Action, int Entries,Guid? ReviewId=null);
record ReviewVersion(Issue item, Guid Id);
record ReviewResponse(Guid Reviewer, string Account, Guid Client, string Model, string Outcome,
    string Artifact, string Report, string Digest, DateTimeOffset At, ReviewFinding[]? Findings=null,PullPin? Pull=null,CombinedReport? Combination=null);
record ReviewRequest(Guid Id, int Sequence, int Revision, int Entries, Guid Requester, string Name,
    DateTimeOffset Requested, Guid? CancelledBy=null, ReviewResponse? Response=null,ReviewLease? Lease=null,ReviewCriterion[]? Criteria=null,DateTimeOffset? CancelledAt=null,int ControlRevision=0,
    AcceptancePlan? Acceptance=null,AcceptanceResult? Result=null,
    [property: System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)] int? ReturnedRevision=null,
    [property: System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)] int UnassignedRevision=0);

sealed partial class Store
{
    static string ReviewRoot(Guid project, Guid issue) => $"retrospective/{project}/{issue}";
    ReviewRequest RequestAt(string root,int n) =>
        Load<ReviewRequest>($"{root}/{n}") ?? throw new Denied(404);

    string ReviewState(Guid project,Issue item,int entries,ReviewRequest r) =>
        r.ReturnedRevision==item.Revision && item.State=="working" ? "returned" :
        r.CancelledBy!=null ? "cancelled" :
        r.Result?.CompletedRevision==item.Revision && item.State=="done" && item.Resolution=="accepted" ? "accepted" :
        item.Revision!=r.Revision || item.State!="review" || entries!=r.Entries ? "outdated" :
        r.Response!=null ? "answered" : r.ControlRevision!=AiControl(project,item.Id).Revision ? "cancelled" :
        ReviewNeedsAssignee(project,item,r) || !IssueTransferAllowed(project,item) ? "outdated" :
        r.Acceptance!=null && !AcceptanceCurrent(project,item,r) ? "outdated" :
        r.Lease==null ? "pending" :
        r.Lease.Until>DateTimeOffset.UtcNow ? "running" : "expired";

    static bool LocalReviewSample(Issue item) => item.Number==1 &&
        Environment.GetEnvironmentVariable("DG_LOCAL_SAMPLE") is "notes-v1" or "first-use-v1";

    string? SampleStep(Guid project,Issue item)
    {
        if(!LocalReviewSample(item))return null;
        if(item.State=="done")return "finished";
        if(item.State=="open")return "opened";
        var root=ReviewRoot(project,item.Id);
        int total=Count(root);
        if(item.State=="working")return total==0?"opened":"retry";
        if(total==0)return "submitted";
        var latest=RequestAt(root,total);
        var state=ReviewState(project,item,Count($"entries/{project}/{item.Id}"),latest);
        if(state is "pending" or "outdated")return "submitted";
        if(state=="answered" && latest.Response is {Outcome:"inconclusive"})return "missing";
        if(state=="answered" && total==2 && RequestAt(root,1).Response?.Outcome=="inconclusive" &&
           latest.Response is {Outcome:"pass",Findings:{Length:3} findings} &&
           findings.All(row=>row.Status=="pass" && !string.IsNullOrWhiteSpace(row.Evidence)))return "ready";
        return "changed";
    }

    public object ReviewHistory(Guid project,Guid issue,Human user,int? sequence=null)
    {
        var p=Require(project,user.Id,"read");
        var grant=p.Members[user.Id];
        var item=GetIssue(project,issue);
        var root=ReviewRoot(project,issue);
        int total=Count(root), entries=Count($"entries/{project}/{issue}");
        int n=sequence??total;
        if(sequence.HasValue && (n<1 || n>total)) throw new Denied(404);
        var request=n==0 ? null : RequestAt(root,n);
        var governed=Governance(project,issue)!=null;
        bool transferBlocked=!IssueTransferAllowed(project,item);
        var waitingFor=n==total?AcceptanceDependency(project,item,request):null;
        var state=request==null?"none":ReviewState(project,item,entries,request);
        var held=ActiveReview(project,item);
        var stage=held?.Stage;
        var assigneeBlocked=item.State=="review" && MissingAssignee(p,item);
        var canTake=!assigneeBlocked && n==total && item.State=="review" && item.Resolution==null && stage==null && waitingFor==null &&
            state is not ("pending" or "running") && HasReviewStages(project) && HumanReviewer(p,item,user.Id);
        var captureKeys=grant.CanRead("file") && request?.Response!=null
            ? Load<CheckFile>(CaptureKey(project,issue,n))?.Keys ?? [] : null;
        // The study must keep the completion guard without giving away the decision.
        var sampleStep = Environment.GetEnvironmentVariable("DG_LOCAL_SAMPLE") == "notes-v1"
            ? SampleStep(project,item) : null;
        return new {total,entries,request,captureKeys,waitingFor,sampleStep,legacyChecks=LegacyObservations(project,item,request),state,
            reviewStage=stage,canTake,canRelease=held!=null && CurrentReviewer(p,item,held,user.Id),
            stopped=Control(project).Stopped,automatic=AutomaticReview(project,out _),
            online=Load<RunnerHeartbeat>(RunnerRoot(project)+"/pulse")?.At>DateTimeOffset.UtcNow.AddSeconds(-100),
            revision=item.Revision,governed,eligible=item.State=="review" && !governed,
            assigneeBlocked,transferBlocked,transferRestriction=AiRestriction(project,item.Id),canRequest=!assigneeBlocked && stage?.Reviewer==null && !transferBlocked && grant.Allows("write") && !Control(project).Stopped,canCancel=request?.Requester==user.Id || grant.Allows("manage")};
    }

    public object ChangeReview(Guid project,Guid issue,Human user,ReviewCommand input)
    {
        var p=Require(project,user.Id,"read");
        var item=GetIssue(project,issue);
        var root=ReviewRoot(project,issue);
        int n=Count(root), entries=Count($"entries/{project}/{issue}");
        if(Governance(project,issue)!=null || item.State!="review" || item.Revision!=input.Revision ||
            n!=input.Sequence || entries!=input.Entries) throw new Denied(409);
        var prior=n==0?null:RequestAt(root,n);
        bool pending=prior!=null && ReviewState(project,item,entries,prior) is "pending" or "running";
        var held=ActiveReview(project,item);
        if(input.Action=="take")
        {
            if(pending || held!=null)throw new Denied(409);
            TakeHumanReview(p,item,user,n,prior);
            return ReviewHistory(project,issue,user);
        }
        if(input.Action=="release")
        {
            if(held==null || held.Stage.Id!=input.ReviewId)throw new Denied(409);
            if(!CurrentReviewer(p,item,held,user.Id))throw new Denied(403);
            ReleaseReview(p,item,held,"引受者がレビューを解除しました。");
            return ReviewHistory(project,issue,user);
        }
        ReviewRequest next;
        if(input.Action=="request")
        {
            RequireTransfer(project,item);
            Require(project,user.Id,"write");
            if(MissingAssignee(p,item))throw AssignmentBlocked();
            var control=AiControl(project,item.Id);
            if(pending || held!=null || control.Stopped) throw new Denied(409);
            n=checked(n+1);
            next=new(Guid.NewGuid(),n,item.Revision,entries,user.Id,user.Name,DateTimeOffset.UtcNow,Criteria:ReviewPlan(project,item),
                ControlRevision:control.Revision,UnassignedRevision:UnassignedRevision(project,item));
            Save(root,new IssueCount(n));
            EnqueueReview(project,issue,next);
            foreach(var (id,g) in p.Members)
                if(id!=user.Id && g.Allows("approve") && !g.Allows("write"))
                    PushNotice(project,id,new(issue,item.Number,item.Revision,"recheck",user.Name,next.Requested));
        }
        else if(input.Action=="cancel")
        {
            if(!pending || prior==null) throw new Denied(409);
            if(prior.Requester!=user.Id && !p.Members[user.Id].Allows("manage")) throw new Denied(403);
            next=prior with { CancelledBy=user.Id,CancelledAt=DateTimeOffset.UtcNow };
        }
        else throw new Denied(400);
        Save($"{root}/{n}",next);
        if(input.Action=="cancel")FinishAiReview(p,item,next,"依頼の取消によりAIレビューを中断しました。");
        Log(project,user.Id,"recheck."+input.Action,issue,$"{next.Id} v{item.Revision} entries={entries}");
        return ReviewHistory(project,issue,user);
    }

    // Legacy issues cannot prove the original separation of duties. Never feed this opinion into G05.
    object Recheck(Principal principal,Guid issue,Guid? requestId=null,string? outcome=null,
                   string? artifact=null,string? report=null,ReviewFinding[]? findings=null,PullProof? proof=null,CombinedAnswer? combined=null)
    {
        var (user,client)=principal;
        var project=client.Project;
        if(client.Issue!=issue || client.Model==null) throw new Denied(403);
        var grant=Require(project,user.Id,"approve").Members[user.Id];
        if(grant.Allows("write") || grant.Allows("manage") || Governance(project,issue)!=null) throw new Denied(403);
        var root=ReviewRoot(project,issue);
        int n=Count(root);
        if(n==0) throw new Denied(404);
        var request=RequestAt(root,n);
        var item=GetIssue(project,issue);
        if(request.Acceptance!=null)throw new Denied(403);
        if(ReviewState(project,item,Count($"entries/{project}/{issue}"),request)!="pending" ||
            requestId!=null && requestId!=request.Id) throw new Denied(409);
        if(request.Requester==user.Id || item.Reporter==user.Id || WasPullWorker(project,issue,user.Id)) throw new Denied(403);
        for(int v=1;v<=item.Revision;v++)
        {
            var version=Load<ReviewVersion>($"versions/{project}/{issue}/{v}");
            if(version?.item==null || version.Id==Guid.Empty || version.Id==user.Id ||
               version.item.Fields.Assignee==user.Id) throw new Denied(403);
        }
        if(requestId==null) return new {request.Id,request.Revision,request.Entries,request.Criteria,fields=TransferFields(project,item.Fields),combination=CurrentCombination(project,issue,request)};
        return RecordOpinion(project,item,request,user.Id,user.Name,client.Id,client.Model,outcome,artifact,report,findings,proof,combined);
    }

    object RecordOpinion(Guid project,Issue item,ReviewRequest request,Guid reviewer,string name,Guid client,
        string model,string? outcome,string? artifact,string? report,ReviewFinding[]? findings,PullProof? proof=null,CombinedAnswer? combined=null)
    {
        var issue=item.Id;
        if(outcome is not ("pass" or "fail" or "inconclusive") || artifact?.Length!=64 ||
           !artifact.All(char.IsAsciiHexDigit) || string.IsNullOrWhiteSpace(report)) throw new Denied(400);
        ValidateFindings(request.Criteria,findings,outcome);
        if(proof!=null && combined!=null)throw new Denied(400);
        var group=combined==null?null:PinCombination(project,issue,request,combined);
        var pin=proof==null?null:PinPull(project,issue,proof,reviewer);
        var digest=OpinionDigest(request,findings,outcome,artifact,report,pin,group);
        var result=new ReviewResponse(reviewer,name,client,model,outcome,artifact,report,digest,DateTimeOffset.UtcNow,findings,pin,group);
        Save($"{ReviewRoot(project,issue)}/{request.Sequence}",request with {Response=result});
        Log(project,reviewer,"recheck.answer",issue,$"{request.Id} {client} {outcome} {artifact} {digest}");
        PushNotice(project,request.Requester,new(issue,item.Number,item.Revision,"rechecked",name,result.At));
        return new {request.Id,result.Digest,result.Outcome};
    }

    static string OpinionDigest(ReviewRequest request,ReviewFinding[]? findings,string outcome,string artifact,
        string report,PullPin? pin=null,CombinedReport? group=null)
    {
        object payload=group!=null?new {request.Id,request.Criteria,findings,outcome,artifact,report,group}:
            pin==null?new {request.Id,request.Criteria,findings,outcome,artifact,report}:
            new {request.Id,request.Criteria,findings,outcome,artifact,report,pin};
        var content=System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(payload);
        return Convert.ToHexStringLower(SHA256.HashData(content));
    }
}
