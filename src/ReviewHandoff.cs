// The implementer belongs to the server's versioned issue, never to editable fields.
record ReviewTransfer(Guid Implementer,string? ImplementerAgent,string ImplementerName,Guid Coordinator,int WorkflowRevision);
record ReviewHandoffInput(int Revision,int WorkflowRevision);

sealed partial class Store
{
    static bool PmoEdge(HandoffEdge edge)=>edge.State=="working" && edge.To.StartsWith("ai:",StringComparison.Ordinal)
        && edge.To.EndsWith(":"+PmoAgent,StringComparison.Ordinal);

    void ValidateReviewHandoff(Project p,AssigneeFlow policy)
    {
        if(!policy.ReviewHandoff)
        {
            if(policy.StartReview)throw new Denied(422);
            return;
        }
        var routes=policy.Edges.Where(PmoEdge).ToArray();
        if(routes.Length==0)throw new Denied(422);
        foreach(var route in routes)
        {
            if(route.From=="" || route.From.EndsWith(":"+PmoAgent,StringComparison.Ordinal) ||
               policy.Edges.Count(e=>e.Type==route.Type && e.State==route.State && e.From==route.From)!=1 ||
               !PmoSponsor(p,Guid.Parse(route.To.Split(':')[1])))throw new Denied(422);
        }
    }

    static HandoffEdge? ReviewRoute(AssigneeFlow policy,Issue item)=>
        policy.ReviewHandoff?policy.Edges.SingleOrDefault(e=>PmoEdge(e) && e.Type==item.Fields.Type &&
            e.From==AssigneeKey(item.Fields)):null;

    bool ActiveImplementer(Project p,Guid owner,string? agent)=>
        CanOwnAgent(p,owner) && (agent==null || agent!=PmoAgent && Agents(p.Id).Items.Contains(new(owner,agent)));

    bool PmoImplemented(Project p,Issue item)
    {
        // Moving a PMO-implemented issue through an intermediate assignee cannot authorize self-acceptance.
        for(int i=item.Revision;i>=1;i--)
        {
            var version=Load<TimelineVersion>($"versions/{p.Id}/{item.Id}/{i}")??throw new Denied(409);
            if(version.item.State=="working" && version.item.Fields.AgentName==PmoAgent)return true;
        }
        return false;
    }

    bool CurrentTransfer(Project p,Issue item)
    {
        var transfer=item.ReviewTransfer;
        if(transfer==null)return item.Fields.AgentName!=PmoAgent && !PmoImplemented(p,item);
        var policy=Handoffs(p.Id);
        return item.Fields.AgentName==PmoAgent && item.Fields.Assignee==transfer.Coordinator &&
            policy.ReviewHandoff && policy.Revision==transfer.WorkflowRevision &&
            ActiveImplementer(p,transfer.Implementer,transfer.ImplementerAgent) &&
            PmoSponsor(p,transfer.Coordinator) &&
            HandoffTargets(p,policy,item.Fields.Type,"working",AssigneeKey(transfer.Implementer,transfer.ImplementerAgent))
                .Contains(AssigneeKey(item.Fields));
    }

    Issue TakeReview(Project p,Issue original,Issue next,AssigneeFlow policy,HandoffEdge route)
    {
        if(original.ReviewTransfer!=null || original.Fields.Assignee is not Guid owner ||
           !ActiveImplementer(p,owner,original.Fields.AgentName) || Control(p.Id).Stopped ||
           Governance(p.Id,original.Id)!=null || LockedForApproval(p.Id,original) ||
           LatestOrder(p.Id,original.Id)?.Running==true || JobFor(p.Id,original.Id)?.State=="started")
            throw new Denied(409);
        if(PmoImplemented(p,original))throw new Denied(403);
        var coordinator=Guid.Parse(route.To.Split(':')[1]);
        var transfer=new ReviewTransfer(owner,original.Fields.AgentName,p.Members[owner].Caption(),coordinator,policy.Revision);
        var moved=next with {ReviewTransfer=transfer,Fields=next.Fields with {Assignee=coordinator,AgentName=PmoAgent}};
        if(!CurrentTransfer(p,moved))throw new Denied(409);
        return moved;
    }

    Issue TransferOnTransition(Project p,Human actor,Issue old,Issue next)
    {
        if(old.ReviewTransfer is {} transfer)
        {
            if(next.State=="done")
            {
                if(actor.Id==transfer.Implementer || actor.Id==transfer.Coordinator)throw new Denied(403);
                return next;
            }
            if(next.State!="working" || !ActiveImplementer(p,transfer.Implementer,transfer.ImplementerAgent))
                throw new Denied(409);
            return next with {ReviewTransfer=null,Fields=next.Fields with {
                Assignee=transfer.Implementer,AgentName=transfer.ImplementerAgent}};
        }
        if(old.State!="working" || next.State!="review" || Governance(p.Id,old.Id)!=null)return next;
        var policy=Handoffs(p.Id);
        return ReviewRoute(policy,old) is {} route?TakeReview(p,old,next,policy,route):next;
    }

    public Issue TransferExistingReview(Guid project,Human actor,Guid id,ReviewHandoffInput input)
    {
        var p=Require(project,actor.Id,"manage");
        Require(project,actor.Id,"write");
        var old=GetIssue(project,id);
        var policy=Handoffs(project);
        if(input.WorkflowRevision!=policy.Revision || input.Revision!=old.Revision ||
           old.State!="review" || old.Resolution!=null || ReviewRoute(policy,old) is not {} route)
            throw new Denied(409);
        var root=ReviewRoot(project,id);
        var count=Count(root);
        if(count>0 && ReviewState(project,old,Count($"entries/{project}/{id}"),RequestAt(root,count)) is "pending" or "running")
            throw new Denied(409);
        var next=TakeReview(p,old,old with {Revision=checked(old.Revision+1)},policy,route);
        return PersistIssue(p,actor,old,next,"assigned","レビュー担当をPMOへ移管");
    }
}
