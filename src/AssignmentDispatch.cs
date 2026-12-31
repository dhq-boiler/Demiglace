record RoutingTable(int Revision,IssueAgent? Pmo,Dictionary<string,IssueAgent> Targets);
record RoutingEdit(int Revision,int Directory,IssueAgent? Pmo,Dictionary<string,IssueAgent> Targets);
record AssignmentJob(Guid Id,Guid Issue,int Revision,IssueAgent Target,PolicyStamp Stamp,int Routes,int Flow,
    string State,string Reason,Guid? Client=null,DateTimeOffset? Until=null,int HandoffRevision=0,string? ContextDigest=null);
record AssignmentApproval(int Revision,int Routes,PolicyStamp Stamp);
record AssignmentQueue(List<Guid> Pending);

sealed partial class Store
{
    static string RoutingKey(Guid project)=>$"dispatch/{project}/routes";
    static string AssignmentKey(Guid project,Guid issue)=>$"dispatch/{project}/latest/{issue}";
    RoutingTable RoutesFor(Guid project)=>Load<RoutingTable>(RoutingKey(project))??new(0,null,new());
    AssignmentQueue Waiting(Guid project)=>Load<AssignmentQueue>($"dispatch/{project}/queue")??new([]);
    AssignmentJob? JobFor(Guid project,Guid issue)=>Load<AssignmentJob>(AssignmentKey(project,issue));
    bool AgentAllowed(Project p,IssueAgent agent,bool pmo=false)=>
        CanOwnAgent(p,agent.Owner) && Agents(p.Id).Policies?.Any(r=>r.Agent==agent &&
            (pmo?r.Agent.Name=="demiglace-pmo" && r.Permissions.Length==0:
                r.Agent.Name!="demiglace-pmo" && r.Permissions.Contains("dispatch")))==true;

    public object AssignmentRoutes(Guid id,Human actor,RoutingEdit? input=null)
    {
        var p=Require(id,actor.Id,"manage");
        var routes=RoutesFor(id);
        var directory=Agents(id);
        if(input!=null)
        {
            if(routes.Revision!=input.Revision || directory.Revision!=input.Directory)throw new Denied(409);
            if(input.Targets==null || input.Targets.Keys.Except(["feature","bug","task","improvement"]).Any() ||
                input.Targets.Values.Any(x=>x==null || !AgentAllowed(p,x)) ||
                input.Pmo!=null && !AgentAllowed(p,input.Pmo,true))throw new Denied(400);
            routes=new(checked(routes.Revision+1),input.Pmo,input.Targets);
            Save(RoutingKey(id),routes);
            Log(id,actor.Id,"dispatch.configure",id,$"v{routes.Revision}");
        }
        return new {routes,directory=directory.Revision,
            coordinators=directory.Items.Where(a=>AgentAllowed(p,a,true)).ToArray(),
            candidates=directory.Items.Where(a=>AgentAllowed(p,a)).ToArray()};
    }

    void StoreJob(Guid id,AssignmentJob job,Guid actor)
    {
        var queue=Waiting(id);
        queue.Pending.Remove(job.Issue);
        if(job.State is "queued" or "approved")
        {
            if(queue.Pending.Count>=256)job=job with {State="held",Reason="受付上限。担当者が確認してください"};
            else queue.Pending.Add(job.Issue);
        }
        Save($"dispatch/{id}/queue",queue);
        Save(AssignmentKey(id,job.Issue),job);
        Remember(id,job.Issue,actor,job.State,job.Reason,job.Revision,job.Id);
    }

    static int DispatchHandoffRevision(AssigneeFlow policy,string type)=>
        policy.Edges.Any(e=>e.Type==type)?policy.Revision:0;

    PolicyStamp AssignmentStamp(Project p,Guid issue) =>
        CurrentStamp(p,issue) with { Control=AiControl(p.Id,issue).Revision };

    string? DispatchBlock(Project p,Issue item,AssignmentJob job)
    {
        var id=p.Id;
        if(!IssueTransferAllowed(id,item))return "外部AIへの送信は未承認";
        if(Control(id).Stopped)return "緊急停止中";
        if(job.Stamp!=AssignmentStamp(p,item.Id) || job.Routes!=RoutesFor(id).Revision ||
            job.Flow!=Flow(id).Revision || job.HandoffRevision!=DispatchHandoffRevision(Handoffs(id),item.Fields.Type) ||
            item.Revision!=job.Revision)return "課題・権限・設定の変更。再確認が必要";
        if(!AgentAllowed(p,job.Target) || item.Fields.Assignee!=job.Target.Owner ||
            item.Fields.AgentName!=job.Target.Name)return "担当または実行権限が無効";
        if(item.State!=(job.State=="started"?"working":"open") || item.Resolution!=null ||
            Governance(id,item.Id)!=null || LatestOrder(id,item.Id)?.Running==true ||
            RequirementIndex(ImpactKey(id,item.Id)).Items.Count!=0)return "専用の委託・審議経路または既存作業を確認";
        var edge=Flow(id).Edges.SingleOrDefault(e=>e.From=="open" && e.To=="working");
        if(edge==null || edge.RequireReason || edge.Role is not (null or "write"))return "通常の開始操作に追加条件あり";
        if(item.Fields.Dependencies?.Any(dep=>GetIssue(id,dep).Resolution==null)==true)return "先行課題が未解決";
        if(UntrustedText.Unsafe(item.Fields.Title,item.Fields.Body,item.Fields.Expected))
            return "操作指示の疑い。引き継ぎとAIへの送信を中止。人が課題を確認してください";
        var mode=Decision(Policy(id,null),Policy(id,item.Id),"dispatch");
        if(mode==2 || mode==1 && job.State is not ("approved" or "started"))return mode==2?"自動着手を禁止":"人の承認待ち";
        if(job.Until<=DateTimeOffset.UtcNow)return "期限切れ。結果を照合し自動再試行は保留";
        return null;
    }

    Issue DispatchAssignment(Project p,Human actor,Issue? previous,Issue item,bool manual=false)
    {
        var id=p.Id;
        var routes=RoutesFor(id);
        var prior=JobFor(id,item.Id);
        if(prior is {State:"queued" or "approved" or "started"} && !manual)
            StoreJob(id,prior with {State="held",Reason="課題改版。旧版の受付・回答を失効"},actor.Id);
        if(item.State!="open" || item.Fields.Assignee is not Guid owner || item.Fields.AgentName is not {} name ||
            !manual && previous?.Fields.Assignee==owner && previous.Fields.AgentName==name)return item;
        var assigned=new IssueAgent(owner,name);
        if(manual && (prior?.State is "queued" or "approved" or "started" or "reported" ||
            prior?.Client!=null))throw new Denied(409);
        if(routes.Revision==0)return item;
        var type=item.Fields.Type;
        var pmo=assigned==routes.Pmo;
        var target=routes.Targets.GetValueOrDefault(type);
        bool allowed=target!=null && AgentAllowed(p,target) &&
            (pmo?AgentAllowed(p,assigned,true):target==assigned);
        var handoffs=Handoffs(id);
        if(allowed && pmo && handoffs.Edges.Any(e=>e.Type==type))
            allowed=HandoffTargets(p,handoffs,type,item.State,AssigneeKey(item.Fields)).Contains(AssigneeKey(target!.Owner,target.Name));
        var job=new AssignmentJob(Guid.NewGuid(),item.Id,item.Revision,assigned,AssignmentStamp(p,item.Id),
            routes.Revision,Flow(id).Revision,"queued","担当AIの取得待ち",HandoffRevision:DispatchHandoffRevision(handoffs,type));
        string? block=!allowed?"この種別の担当先または自動着手権限が未設定":
            DispatchBlock(p,item with {Fields=item.Fields with {Assignee=target!.Owner,AgentName=target.Name}},
                job with {Target=target,State=manual?"approved":"queued"});
        if(block!=null)
        {
            StoreJob(id,job with {State="held",Reason=block},actor.Id);
            return item;
        }
        if(pmo)
        {
            var next=item with {Revision=checked(item.Revision+1),
                Fields=item.Fields with {Assignee=target!.Owner,AgentName=target.Name}};
            item=PersistIssue(p,null,item,next,"assigned",$"PMOの担当表 v{routes.Revision} / {type}");
            Remember(id,item.Id,owner,"handoff",$"PMO → {target.Name}（{type}）",item.Revision);
        }
        StoreJob(id,job with {Target=target!,Revision=item.Revision,State=manual?"approved":"queued"},actor.Id);
        return item;
    }

    public object AssignmentStatus(Guid id,Guid issue,Human actor,AssignmentApproval? confirm=null)
    {
        var p=Require(id,actor.Id,"read");
        var item=GetIssue(id,issue);
        if(confirm!=null)
        {
            Require(id,actor.Id,"manage");
            Require(id,actor.Id,"approve");
            if(confirm.Revision!=item.Revision || confirm.Routes!=RoutesFor(id).Revision || confirm.Routes==0 ||
                confirm.Stamp!=AssignmentStamp(p,issue))throw new Denied(409);
            item=DispatchAssignment(p,actor,null,item,true);
        }
        var job=JobFor(id,issue);
        var block=job is {State:"queued" or "approved" or "started"}?DispatchBlock(p,item,job):null;
        var waiting=block==null && job is {State:"queued" or "approved"} && WaitingForInitialTags(id,item,"working");
        return new {item.Revision,stamp=AssignmentStamp(p,issue),routes=RoutesFor(id).Revision,state=block!=null?"held":job?.State??"none",
            reason=waiting?"初回のタグ付け待ち":block??job?.Reason,
            name=item.Fields.AgentName,job?.Until,
            canStart=p.Members[actor.Id].Allows("manage") && p.Members[actor.Id].Allows("approve") &&
                item.State=="open" && item.Fields.AgentName!=null && (job==null || job.State=="held" && job.Client==null)};
    }

    object TakeAssignment(Principal principal)
    {
        var (user,key)=principal;
        var p=Require(key.Project,user.Id,"write");
        var agent=new IssueAgent(user.Id,key.Name);
        if(key.Name!=key.AgentName || !AgentAllowed(p,agent))throw new Denied(403);
        foreach(var id in Waiting(p.Id).Pending)
        {
            var job=JobFor(p.Id,id);
            if(job==null || job.Target!=agent || job.State is not ("queued" or "approved"))continue;
            var item=GetIssue(p.Id,id);
            if(DispatchBlock(p,item,job) is {} reason)
            {
                StoreJob(p.Id,job with {State="held",Reason=reason},user.Id);
                continue;
            }
            // Keep this job queued without blocking other issues the agent can start now.
            if(WaitingForInitialTags(p.Id,item,"working"))continue;
            var packet=AssignmentBrief(p,item,job,claim:true);
            var started=Move(p.Id,user,id,new(item.Revision,"start",FlowRevision:job.Flow));
            if(started.Fields.Assignee!=agent.Owner || started.Fields.AgentName!=agent.Name)throw AssignmentBlocked();
            var until=DateTimeOffset.UtcNow.AddMinutes(10);
            var next=job with {Revision=started.Revision,State="started",Reason=key.Name+" が着手",
                Client=key.Id,Until=until<key.Expires?until:key.Expires,ContextDigest=packet.Pin};
            StoreJob(p.Id,next,user.Id);
            if(packet.Data!=null)
                return new {available=true,requestId=job.Id,issue=id,next.Revision,next.Until,item.Number,
                    item.Fields.Type,item.Fields.Title,item.Fields.Body,item.Fields.Expected,context=packet.Data};
            return new {available=true,requestId=job.Id,issue=id,next.Revision,next.Until,item.Number,
                item.Fields.Type,item.Fields.Title,item.Fields.Body,item.Fields.Expected};
        }
        return new {available=false};
    }

    object ReportAssignment(Principal principal,Guid issue,Guid request,string text)
    {
        var (user,key)=principal;
        var p=Require(key.Project,user.Id,"write");
        var item=GetIssue(p.Id,issue);
        if(JobFor(p.Id,issue) is not {State:"started"} job || job.Id!=request || job.Client!=key.Id ||
            DispatchBlock(p,item,job)!=null)throw new Denied(409);
        if(job.ContextDigest!=null)
        {
            // The claim consumes exactly one revision. Check the sources as they stood immediately before that move.
            var prior=item with {Revision=item.Revision-1,State="open"};
            if(AssignmentBrief(p,prior,job).Pin!=job.ContextDigest)throw new Denied(409);
        }
        if(!Filled(text,3000))throw new Denied(400);
        UntrustedText.RequireSafe(text);
        var receipt=Comment(p.Id,user,issue,new($"【担当AIの着手報告】{key.Name} ／ v{item.Revision}\n{text}"));
        StoreJob(p.Id,job with {State="reported",Reason=key.Name+" が着手報告を登録"},user.Id);
        return new {receipt};
    }
}
