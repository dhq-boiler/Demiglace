record CompletionPreview(Guid Issue,int Number,int Revision,string Title,Guid? Finding,
    string Status,string Reason,string? Reference,bool Candidate);
record PmoReceipt(int Revision,Guid Finding,int CharterRevision,int FlowRevision);

sealed partial class Store
{
    static string PmoKey(Guid project,Guid issue)=>$"pmo/{project}/{issue}";

    static string WaitingKey(Guid project,Guid dependency)=>$"pmo/wait/{project}/{dependency}";

    void ResumePmo(Project p,Guid dependency)
    {
        // Dependency chains have no fixed depth. Keep the call stack independent of the project size.
        Queue<Guid> resolved=new();
        resolved.Enqueue(dependency);
        while(resolved.TryDequeue(out var current))
        {
            var key=WaitingKey(p.Id,current);
            if(Load<Dictionary<Guid,Guid>>(key) is {Count:>0} waiting)
            {
                Save(key,new Dictionary<Guid,Guid>());
                foreach(var (issue,finding) in waiting)
                    if(TryFormalCompletion(p,issue,finding,current))resolved.Enqueue(issue);
            }
            ResumeAcceptances(p,current,resolved);
        }
    }

    void TryPmoCompletion(Project p,Guid issue)
    {
        if(TryFormalCompletion(p,issue,null,null))ResumePmo(p,issue);
    }

    bool TryFormalCompletion(Project p,Guid issue,Guid? expected,Guid? trigger)
    {
        var charter=Charter(p.Id);
        if(!charter.AutoComplete)return false;
        var item=GetIssue(p.Id,issue);
        if(item.State!="review" || item.Resolution!=null)return false;
        var flow=Flow(p.Id);
        var result=CurrentFinding(p,item);
        if(!result.Eligible || result.Finding is not Guid finding ||
           expected!=null && expected!=finding)return false;
        var verdict=FindDecision(p.Id,issue,finding);
        if(charter.At is not {} since || verdict.At<since)return false;
        var gate=CompletionReason(p,item,result,flow,out var blockedBy);
        if(blockedBy is Guid dependency)
        {
            // Wait on one prerequisite. Its resolution rechecks all others, including reopened ones.
            var key=WaitingKey(p.Id,dependency);
            var waiting=Load<Dictionary<Guid,Guid>>(key)??new();
            waiting[issue]=finding;
            Save(key,waiting);
            Log(p.Id,null,"pmo.wait",issue,$"finding={finding} dependency={dependency}");
            return false;
        }
        if(gate!="ready" || MissingAssignee(p,item))return false;
        int revision=checked(item.Revision+1);
        var reason=$"PMO 自動完了 ／ 憲法 第{charter.Revision}版 ／ 合格判定 {finding}";
        Save(PmoKey(p.Id,issue),new PmoReceipt(revision,finding,charter.Revision,flow.Revision));
        var source=trigger is Guid id?$" dependency={id}":"";
        Log(p.Id,null,"pmo.complete",issue,$"v{revision} finding={finding} charter={charter.Revision} flow={flow.Revision}{source}");
        PersistIssue(p,null,item,item with {Revision=revision,State="done",Resolution="verified",
            Reason=reason,Fields=item.Fields with {RemainingHours=0}},"complete",reason);
        return true;
    }

    public object PreviewCompletions(Guid project,Human actor,int page)
    {
        var p=Require(project,actor.Id,"manage");
        if(!p.Members[actor.Id].Allows("read"))throw new Denied(403);
        int count=Count($"count/{project}");
        if(page<0 || page>count/PageSize)throw new Denied(400);
        var flow=Flow(project);
        List<CompletionPreview> items=[];
        if((long)page*PageSize<count)
        {
            var refs=Load<List<IssueRef>>($"refs/{project}/{page}")??throw new Denied(409);
            foreach(var row in refs.Where(x=>x.State=="review"))
            {
                var item=GetIssue(project,row.Id);
                if(item.State!="review" || item.Revision!=row.Revision || item.Resolution!=null)
                    throw new Denied(409);
                var current=CurrentFinding(p,item);
                var root=ReviewRoot(project,item.Id);
                int n=Count(root);
                var reference=n==0?null:ReviewState(project,item,Count($"entries/{project}/{item.Id}"),RequestAt(root,n));
                var reason=CompletionReason(p,item,current,flow,out _);
                items.Add(new(item.Id,item.Number,item.Revision,item.Fields.Title,current.Finding,
                    current.Status,reason,reference,current.Eligible && reason=="ready"));
            }
        }
        return new {page,more=count>((long)page+1)*PageSize,flowRevision=flow.Revision,items};
    }

    string CompletionReason(Project p,Issue item,CurrentResult current,IssueFlow flow,out Guid? blockedBy)
    {
        blockedBy=null;
        var control=Control(p.Id);
        if(control.Stopped)return "automation_stopped";
        if(HasChangeRequest(p.Id,item.Id))return "pull_request_review";
        // A retrospective opinion cannot substitute for a verdict on a sealed submission.
        if(Governance(p.Id,item.Id)==null)return "formal_review_required";
        if(!current.Eligible)return current.Reason;
        if(control.ChangedAt is {} resumed && current.Finding is Guid finding &&
           FindDecision(p.Id,item.Id,finding).At<=resumed)return "automation_recheck";
        return CompletionBarriers(p,item,flow,out blockedBy);
    }

    string CompletionBarriers(Project p,Issue item,IssueFlow flow,out Guid? blockedBy)
    {
        blockedBy=null;
        if(flow.Nodes.Any(n=>n.Approver!=null) ||
           Load<TimelineVersion>($"versions/{p.Id}/{item.Id}/{item.Revision}")?.FlowRevision!=flow.Revision ||
           !flow.Edges.Contains(new FlowEdge("review","done")))
            return "workflow_review";
        foreach(var dependency in item.Fields.Dependencies??[])
        {
            if(GetIssue(p.Id,dependency).Resolution!=null)continue;
            blockedBy=dependency;
            return "dependency";
        }
        var cycle=CycleKey(p.Id,item.Id);
        for(int i=Count(cycle);i>0;i--)
        {
            var change=Load<Improvement>($"{cycle}/{i}")??throw new Denied(409);
            if(Load<Resolution>($"{cycle}/closed/{change.Id}")==null)return "improvement";
        }
        return "ready";
    }
}
