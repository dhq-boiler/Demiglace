record AcceptanceTarget(Guid Issue,int Number,int Revision,int Entries,int Sequence);
record AcceptanceRelease(int CharterRevision,int FlowRevision,int ControlRevision,string Artifact,AcceptanceTarget[] Targets,string? CatalogDigest=null);
record AcceptancePlan(Guid Owner,Guid Judge,string Artifact,int Charter,int Policy,int Flow,int Control,
    int Directory,int Membership,AcceptanceTarget Target,int HandoffRevision=0);
record AcceptanceResult(string State,string? Evidence,int? CompletedRevision=null,Guid? WaitingFor=null);
record AcceptanceWait(Guid Request,int Sequence,string Report,string Evidence);

sealed partial class Store
{
    const string PmoAgent="demiglace-pmo";
    static string AcceptanceKey(Guid project,Guid issue,int revision)=>$"pmo/intake/{project}/{issue}/{revision}";
    static string AcceptanceWaitKey(Guid project,Guid dependency)=>$"pmo/acceptance-wait/{project}/{dependency}";
    static bool IsSha256(string? value)=>value is {Length:64} && value.All(char.IsAsciiHexDigitLower);

    // Only agents with no delegated tools can be the label for this internal coordinator.
    bool PmoSponsor(Project p,Guid owner)
    {
        if(!p.Members.TryGetValue(owner,out var member) || !member.Allows("manage") ||
           !member.Allows("approve") || !member.Allows("write"))return false;
        var account=Load<Human>("user/"+member.Name);
        return account is {Digest.Length:>0} && account.Id==owner &&
            Agents(p.Id).Policies?.Any(x=>x.Agent==new IssueAgent(owner,PmoAgent) && x.Permissions.Length==0)==true;
    }

    bool OrdinaryIssue(Project p,Issue item,Guid judge)
    {
        // A bill or a governed delivery must always pass the original separation and evidence gates.
        return !MissingAssignee(p,item) && !p.Members.ContainsKey(judge) && item.Reporter!=judge && item.Fields.Assignee!=judge &&
            item.ReviewTransfer?.Implementer!=judge && CurrentTransfer(p,item) && !WasPullWorker(p.Id,item.Id,judge) &&
            Governance(p.Id,item.Id)==null && RequirementIndex(ImpactKey(p.Id,item.Id)).Items.Count==0 &&
            !HasChangeRequest(p.Id,item.Id) && !GitData(p.Id,item.Id).Links.Any(l=>l.Kind=="pull") &&
            !ReviewPlan(p.Id,item).Any(c=>c.Key.StartsWith("unmapped",StringComparison.Ordinal));
    }

    public object RegisterAcceptance(Guid project,Human actor,AcceptanceRelease release)
    {
        var p=Require(project,actor.Id,"manage");
        if(!PmoSponsor(p,actor.Id))throw new Denied(403);
        CheckCatalogDigest(project,release.CatalogDigest);
        if(!IsSha256(release.Artifact) || release.Targets is not {Length:>0 and <=32} ||
           release.Targets.Any(t=>t==null) || release.Targets.Select(t=>t.Issue).Distinct().Count()!=release.Targets.Length)
            throw new Denied(400);
        var charter=Charter(project);
        var flow=Flow(project);
        var control=Control(project);
        if(!charter.PmoAcceptance || charter.Revision!=release.CharterRevision ||
           charter.Policy.Revision!=PolicyFor(project).Revision || control.Stopped || control.Revision!=release.ControlRevision ||
           flow.Revision!=release.FlowRevision || !AutomaticReview(project,out var judge))throw new Denied(409);
        foreach(var target in release.Targets)
        {
            var item=GetIssue(project,target.Issue);
            RequireTransfer(project,item);
            var root=ReviewRoot(project,item.Id);
            var n=Count(root);
            var key=AcceptanceKey(project,item.Id,target.Revision);
            if(ActiveReview(project,item)!=null || item.State is not ("review" or "working") || item.Resolution!=null || item.Number!=target.Number ||
               target.Revision!=(item.State=="working"?checked(item.Revision+1):item.Revision) ||
               Count($"entries/{project}/{item.Id}")!=target.Entries || n!=target.Sequence ||
               !OrdinaryIssue(p,item,judge) || flow.Nodes.Any(x=>x.Approver!=null) ||
               !flow.Edges.Contains(new FlowEdge("review","done")) ||
               Load<TimelineVersion>($"versions/{project}/{item.Id}/{item.Revision}")?.FlowRevision!=flow.Revision ||
               n>0 && ReviewState(project,item,target.Entries,RequestAt(root,n)) is "pending" or "running")
                throw new Denied(409);
            var policy=Handoffs(project);
            int handoff=item.ReviewTransfer?.WorkflowRevision ??
                (item.State=="working" && ReviewRoute(policy,item)!=null?policy.Revision:0);
            if(item.ReviewTransfer is {} transfer && transfer.Coordinator!=actor.Id)throw new Denied(403);
            var plan=new AcceptancePlan(actor.Id,judge,release.Artifact,charter.Revision,charter.Policy.Revision,
                flow.Revision,AiControl(project,item.Id).Revision,Agents(project).Revision,p.Revision,target,handoff);
            // An enrollment held by the charter may be started explicitly once in review.
            if(Load<AcceptancePlan>(key) is {} previous &&
               !(previous==plan && item.State=="review" && item.ReviewTransfer!=null && !policy.StartReview) &&
               (previous==plan || previous.Target.Sequence==n && previous.Charter==plan.Charter &&
                previous.Control==plan.Control && previous.Target.Entries==target.Entries))
                throw new Denied(409);
            Save(key,plan);
            Log(project,actor.Id,"pmo.enroll",item.Id,$"v{target.Revision} entries={target.Entries} charter={plan.Charter} flow={plan.Flow} artifact={plan.Artifact}");
            if(item.State=="review")StartRegisteredAcceptance(p,item);
        }
        return new {count=release.Targets.Length};
    }

    bool AcceptanceCurrent(Guid project,Issue item,ReviewRequest request)
    {
        var plan=request.Acceptance!;
        var p=Load<Project>($"project/{project}")??throw new Denied(404);
        var charter=Charter(project);
        var control=AiControl(project,item.Id);
        return IssueTransferAllowed(project,item) && plan.Target.Issue==item.Id && plan.Target.Revision==item.Revision && plan.Target.Number==item.Number &&
            plan.Target.Entries==request.Entries && plan.Target.Sequence+1==request.Sequence &&
            plan.HandoffRevision==(item.ReviewTransfer?.WorkflowRevision??0) &&
            (item.ReviewTransfer==null || item.ReviewTransfer.Coordinator==plan.Owner) &&
            plan.Owner==request.Requester && p.Revision==plan.Membership && Agents(project).Revision==plan.Directory &&
            charter.PmoAcceptance && charter.Revision==plan.Charter && PolicyFor(project).Revision==plan.Policy &&
            !control.Stopped && control.Revision==plan.Control && Flow(project).Revision==plan.Flow &&
            AutomaticReview(project,out var judge) && judge==plan.Judge && PmoSponsor(p,plan.Owner) &&
            OrdinaryIssue(p,item,judge) && request.Criteria!=null && ReviewPlan(project,item).SequenceEqual(request.Criteria) &&
            Load<AcceptancePlan>(AcceptanceKey(project,item.Id,item.Revision))==plan;
    }

    void StartRegisteredAcceptance(Project p,Issue item)
    {
        var plan=Load<AcceptancePlan>(AcceptanceKey(p.Id,item.Id,item.Revision));
        if(plan==null || !IssueTransferAllowed(p.Id,item))return;
        var root=ReviewRoot(p.Id,item.Id);
        int n=checked(Count(root)+1), entries=Count($"entries/{p.Id}/{item.Id}");
        var request=new ReviewRequest(Guid.NewGuid(),n,item.Revision,entries,plan.Owner,PmoAgent,DateTimeOffset.UtcNow,
            Criteria:ReviewPlan(p.Id,item),ControlRevision:plan.Control,Acceptance:plan,
            UnassignedRevision:UnassignedRevision(p.Id,item));
        if(!AcceptanceCurrent(p.Id,item,request))return;
        Save(root,new IssueCount(n));
        Save($"{root}/{n}",request);
        EnqueueReview(p.Id,item.Id,request);
        Log(p.Id,null,"pmo.request",item.Id,$"{request.Id} v{item.Revision} entries={entries} charter={plan.Charter} artifact={plan.Artifact}");
    }

    bool CurrentAnswer(Guid project,Issue item,ReviewRequest request) =>
        item.Resolution==null && request.Acceptance is {} plan && request.Response is {} answer &&
        Count(ReviewRoot(project,item.Id))==request.Sequence && answer.Reviewer==plan.Judge &&
        request.Lease?.Client==answer.Client && request.ControlRevision==plan.Control &&
        ReviewState(project,item,Count($"entries/{project}/{item.Id}"),request)=="answered" &&
        AcceptanceCurrent(project,item,request);

    bool CurrentWait(Guid project,Issue item,ReviewRequest request,Guid dependency,AcceptanceWait wait) =>
        request.Id==wait.Request && request.Sequence==wait.Sequence &&
        request.Result is {State:"dependency",CompletedRevision:null} held &&
        held.WaitingFor==dependency && held.Evidence==wait.Evidence &&
        request.Response is {Outcome:"pass",Pull:null,Combination:null} answer &&
        answer.Digest==wait.Report && item.Fields.Dependencies?.Contains(dependency)==true &&
        CurrentAnswer(project,item,request) &&
        OpinionDigest(request,answer.Findings,answer.Outcome,answer.Artifact,answer.Report)==wait.Report;

    int? AcceptanceDependency(Guid project,Issue item,ReviewRequest? request)
    {
        if(request?.Result?.WaitingFor is not Guid dependency)return null;
        var waiting=Load<Dictionary<Guid,AcceptanceWait>>(AcceptanceWaitKey(project,dependency));
        return waiting?.GetValueOrDefault(item.Id) is {} wait && CurrentWait(project,item,request,dependency,wait)
            ? GetIssue(project,dependency).Number : null;
    }

    void ResumeAcceptances(Project p,Guid dependency,Queue<Guid> resolved)
    {
        var key=AcceptanceWaitKey(p.Id,dependency);
        if(Load<Dictionary<Guid,AcceptanceWait>>(key) is not {Count:>0} waiting)return;
        Save(key,new Dictionary<Guid,AcceptanceWait>());
        foreach(var (issue,wait) in waiting)
        {
            var item=GetIssue(p.Id,issue);
            var request=RequestAt(ReviewRoot(p.Id,issue),wait.Sequence);
            if(!CurrentWait(p.Id,item,request,dependency,wait))
            {
                Log(p.Id,null,"pmo.outdated",issue,$"request={wait.Request} dependency={dependency}");
                continue;
            }
            if(AssessAcceptance(p,item,request,wait.Evidence,dependency))resolved.Enqueue(issue);
        }
    }

    void EvaluateAcceptance(Project p,Issue item,ReviewRequest request,string? evidence)
    {
        if(!CurrentAnswer(p.Id,item,request))throw new Denied(409);
        if(AssessAcceptance(p,item,request,evidence,null))ResumePmo(p,item.Id);
    }

    bool AssessAcceptance(Project p,Issue item,ReviewRequest request,string? evidence,Guid? trigger)
    {
        var plan=request.Acceptance!;
        var answer=request.Response!;
        var key=ReviewRoot(p.Id,item.Id);
        bool proof=IsSha256(evidence) && answer.Report.EndsWith("検証ログ SHA-256 "+evidence,StringComparison.Ordinal);
        Guid? blockedBy=null;
        string state=answer.Outcome!="pass"?answer.Outcome:
            answer.Artifact!=plan.Artifact || !proof || answer.Findings is not {Length:>0} rows ||
            rows.Any(x=>x.Status!="pass")?"inconclusive":CompletionBarriers(p,item,Flow(p.Id),out blockedBy);
        int? revision=state=="ready"?checked(item.Revision+1):null;
        var result=new AcceptanceResult(revision==null?state:"accepted",proof?evidence:null,revision,blockedBy);
        Save($"{key}/{request.Sequence}",request with {Result=result});
        var source=trigger is Guid id?$" dependency={id}":"";
        Log(p.Id,null,"pmo.assess",item.Id,$"{request.Id} {result.State} v{item.Revision} report={answer.Digest} proof={result.Evidence}{source}");
        if(blockedBy is Guid dependency)
        {
            var waitKey=AcceptanceWaitKey(p.Id,dependency);
            var waiting=Load<Dictionary<Guid,AcceptanceWait>>(waitKey)??new();
            waiting[item.Id]=new(request.Id,request.Sequence,answer.Digest,evidence!);
            Save(waitKey,waiting);
            Log(p.Id,null,"pmo.wait",item.Id,$"request={request.Id} dependency={dependency}");
        }
        if(revision is not int next)
        {
            FinishAiReview(p,item,request with {Result=result});
            return false;
        }
        var stage=ActiveReview(p.Id,item);
        if(stage!=null && stage.Stage.Id!=request.Id)throw new Denied(409);
        var reason=$"PMO 受入れ完了 ／ 課題 第{item.Revision}版 ／ 要件適合チェック 第{request.Sequence}回 全{answer.Findings!.Length}項目充足 ／ 憲法 第{plan.Charter}版";
        Log(p.Id,null,"pmo.accept",item.Id,$"v{next} request={request.Id} charter={plan.Charter} flow={plan.Flow} artifact={answer.Artifact} report={answer.Digest}");
        PersistIssue(p,null,item,item with {Revision=next,State="done",Resolution="accepted",Reason=reason,
            Fields=item.Fields with {RemainingHours=0}},"complete",reason,reviewId:stage?.Stage.Id);
        return true;
    }
}
