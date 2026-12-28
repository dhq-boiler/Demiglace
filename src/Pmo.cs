record CompletionPreview(Guid Issue,int Number,int Revision,string Title,Guid? Finding,
    string Status,string Reason,string? Reference,bool Candidate);

sealed partial class Store
{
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
           !flow.Edges.Any(e=>e.From=="review" && e.To=="done" && e.Role==null))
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
