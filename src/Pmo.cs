record CompletionPreview(Guid Issue,int Number,int Revision,string Title,Guid? Finding,
    string Status,string Reason,string? Reference,bool Candidate);
record PmoReceipt(int Revision,Guid Finding,int CharterRevision,int FlowRevision);

sealed partial class Store
{
    static string PmoKey(Guid project,Guid issue)=>$"pmo/{project}/{issue}";

    // Only verdict and resolution events can invoke this action inside the current transaction.
    void TryPmoCompletion(Project p,Guid issue)
    {
        var charter=Charter(p.Id);
        if(!charter.AutoComplete)return;
        var item=GetIssue(p.Id,issue);
        if(item.State!="review" || item.Resolution!=null)return;
        var flow=Flow(p.Id);
        var result=CurrentFinding(p,item);
        if(!result.Eligible || result.Finding is not Guid finding ||
           CompletionReason(p,item,result,flow)!="ready")return;
        var verdict=FindDecision(p.Id,issue,finding);
        if(charter.At is not {} since || verdict.At<since)return;
        int revision=checked(item.Revision+1);
        var reason=$"PMO 自動完了 ／ 憲法 第{charter.Revision}版 ／ 合格判定 {finding}";
        Save(PmoKey(p.Id,issue),new PmoReceipt(revision,finding,charter.Revision,flow.Revision));
        Log(p.Id,null,"pmo.complete",issue,$"v{revision} finding={finding} charter={charter.Revision} flow={flow.Revision}");
        PersistIssue(p,null,item,item with {Revision=revision,State="done",Resolution="verified",
            Reason=reason,Fields=item.Fields with {RemainingHours=0}},"complete",reason);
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
                var reference=n==0?null:ReviewState(item,Count($"entries/{project}/{item.Id}"),RequestAt(root,n));
                var reason=CompletionReason(p,item,current,flow);
                items.Add(new(item.Id,item.Number,item.Revision,item.Fields.Title,current.Finding,
                    current.Status,reason,reference,current.Eligible && reason=="ready"));
            }
        }
        return new {page,more=count>((long)page+1)*PageSize,flowRevision=flow.Revision,items};
    }

    string CompletionReason(Project p,Issue item,CurrentResult current,IssueFlow flow)
    {
        // A retrospective opinion cannot substitute for a verdict on a sealed submission.
        if(Governance(p.Id,item.Id)==null)return "formal_review_required";
        if(!current.Eligible)return current.Reason;
        if(flow.Nodes.Any(n=>n.Approver!=null) ||
           Load<TimelineVersion>($"versions/{p.Id}/{item.Id}/{item.Revision}")?.FlowRevision!=flow.Revision ||
           !flow.Edges.Contains(new FlowEdge("review","done")))
            return "workflow_review";
        if((item.Fields.Dependencies??[]).Any(id=>GetIssue(p.Id,id).Resolution==null))return "dependency";
        var cycle=CycleKey(p.Id,item.Id);
        for(int i=Count(cycle);i>0;i--)
        {
            var change=Load<Improvement>($"{cycle}/{i}")??throw new Denied(409);
            if(Load<Resolution>($"{cycle}/closed/{change.Id}")==null)return "improvement";
        }
        return "ready";
    }
}
