using System.Text.Json;

record HandoffEdge(string Type,string State,string From,string To);
record HandoffMove(string Type,string State,string From,string NextState,string To);
record AssigneeFlow(int Revision,int FlowRevision,int Directory,HandoffEdge[] Edges,
    bool ReviewHandoff=false,bool StartReview=false,HandoffMove[]? Moves=null);
record HandoffMember(string Key,string Name,bool Agent,string[] States,bool CanPass);

sealed partial class Store
{
    static string HandoffPath(Guid id)=>$"assignee-flow/{id}";
    AssigneeFlow Handoffs(Guid id)=>Load<AssigneeFlow>(HandoffPath(id))??new(0,0,0,[]);
    static string AssigneeKey(Guid? owner,string? agent)=>owner==null?"":agent==null?$"{owner:D}":$"ai:{owner:D}:{agent}";
    static string AssigneeKey(IssueFields fields)=>AssigneeKey(fields.Assignee,fields.AgentName);

    static bool HandoffStage(IssueFlow flow,FlowNode node)=>!flow.End(node.Id) && node.Approver==null &&
        !(node.Id=="review" && flow.Nodes.Any(n=>n.Approver!=null));

    Dictionary<string,HandoffMember> HandoffMembers(Project p,IssueFlow flow,IssueAgents agents)
    {
        var result=new Dictionary<string,HandoffMember>();
        var stages=flow.Nodes.Where(n=>HandoffStage(flow,n)).Select(n=>n.Id).ToArray();
        foreach(var (id,g) in p.Members)
        {
            if(!g.Allows("read") || Load<Human>("user/"+g.Name) is not {Digest.Length:>0} h || h.Id!=id)continue;
            var states=stages.Where(s=>flow.Edges.Any(e=>e.From==s && g.Allows(flow.Permission(e)))).ToArray();
            var key=AssigneeKey(id,null);
            result[key]=new(key,g.Caption(),false,states,false);
            if(!g.Allows("write"))continue;
            foreach(var a in agents.Items.Where(x=>x.Owner==id))
            {
                var rule=agents.Policies?.Find(r=>r.Agent==a);
                var k=AssigneeKey(id,a.Name);
                result[k]=new(k,a.Name+"（"+g.Caption()+"）",true,stages,rule?.Permissions.Contains("handoff")==true);
            }
        }
        return result;
    }

    public object AssigneeWorkflow(Guid id,Human actor,AssigneeFlow? input=null)
    {
        var p=Find(id,actor.Id);
        var manage=p.Members[actor.Id].Allows("manage");
        var flow=ReadFlow(id,actor.Id);
        var agents=Agents(id);
        var members=HandoffMembers(p,flow,agents);
        var moveTargets=manage?MoveTargets(p,flow,agents,members):null;
        var current=Handoffs(id);
        current=current with {Moves=current.Moves??[]};
        if(input!=null)
        {
            if(!manage)throw new Denied(403);
            if(input.Revision!=current.Revision || input.FlowRevision!=flow.Revision || input.Directory!=agents.Revision)
                throw new Denied(409);
            if(input.Edges is not {Length:<=128} || input.Edges.Distinct().Count()!=input.Edges.Length)throw new Denied(400);
            foreach(var e in input.Edges)
            {
                if(e==null || e.Type is not ("bug" or "feature" or "improvement" or "task") ||
                    !flow.Nodes.Any(n=>n.Id==e.State && HandoffStage(flow,n)) ||
                    e.From==null || e.To==null || e.From==e.To)throw new Denied(400);
                if(e.From!="" && !members.ContainsKey(e.From) ||
                    e.To!="" && (!members.TryGetValue(e.To,out var m) || !m.States.Contains(e.State)))
                    throw new Denied(422);
            }
            // Clients predating transition assignments only replace same-state handoffs.
            input=input with {Moves=input.Moves??current.Moves};
            ValidateReviewHandoff(p,input);
            ValidateMoves(flow,input,members,moveTargets!);
            current=input with {Revision=checked(input.Revision+1)};
            Save(HandoffPath(id),current);
            ChangeList(id);
            Save($"{HandoffPath(id)}/{current.Revision}",current);
            Log(id,actor.Id,"assignee-flow.save",id,$"v{current.Revision} "+Hash(JsonSerializer.SerializeToUtf8Bytes(current)));
        }
        var used=current.Edges.SelectMany(e=>new[]{e.From,e.To})
            .Concat(current.Moves!.SelectMany(e=>new[]{e.From,e.To})).ToHashSet();
        var routes=RoutesFor(id);
        var dispatch=routes.Targets.Where(pair=>used.Contains(AssigneeKey(pair.Value.Owner,pair.Value.Name)) && AgentAllowed(p,pair.Value))
            .ToDictionary(pair=>pair.Key,pair=>AssigneeKey(pair.Value.Owner,pair.Value.Name));
        var pmo=routes.Pmo is {} coordinator && AgentAllowed(p,coordinator,true)?AssigneeKey(coordinator.Owner,coordinator.Name):null;
        var approvers=flow.Nodes.Where(n=>n.Approver!=null).ToDictionary(n=>n.Id,n=>
            p.Members.TryGetValue(n.Approver!.Value,out var g) && g.Allows("approve") &&
            members.TryGetValue(AssigneeKey(n.Approver,null),out var member)?member.Name:null);
        return new {current,requirement=AssignmentRule(id),manage,flowRevision=flow.Revision,directory=agents.Revision,dispatch,approvers,moveTargets,
            coordinator=pmo!=null && used.Contains(pmo)?pmo:null,
            stale=(current.Edges.Length!=0 || current.Moves!.Length!=0) &&
                (current.FlowRevision!=flow.Revision || current.Directory!=agents.Revision),
            stages=flow.Nodes.Where(n=>HandoffStage(flow,n)).Select(n=>n.Id).ToArray(),
            members=members.Values.Where(m=>manage || used.Contains(m.Key)).ToArray()};
    }

    static bool OrdinaryMove(IssueFlow flow,string from,string to)=>
        from!="review" && flow.Edges.Any(e=>e.From==from && e.To==to) &&
        HandoffStage(flow,flow.Node(from)) && HandoffStage(flow,flow.Node(to));

    Dictionary<string,string[]> MoveTargets(Project p,IssueFlow flow,IssueAgents agents,Dictionary<string,HandoffMember> members)
    {
        var triage=TagTriageFor(p.Id);
        var triagers=triage.Enabled?TagTriagers(p,agents).Select(t=>t.Key).Intersect(triage.Targets).ToHashSet():[];
        bool Eligible(string state,HandoffMember member)
        {
            if(!member.States.Contains(state) || member.Key.EndsWith(":"+PmoAgent,StringComparison.Ordinal))return false;
            if(state=="working")return !(triage.Enabled && triage.Targets.Contains(member.Key)) &&
                (member.Agent || p.Members[Guid.Parse(member.Key)].Allows("write"));
            return !triage.Enabled || state!=triage.State || triagers.Contains(member.Key);
        }
        return flow.Edges.Where(e=>OrdinaryMove(flow,e.From,e.To)).Select(e=>e.To).Distinct()
            .ToDictionary(s=>s,s=>members.Values.Where(m=>Eligible(s,m)).Select(m=>m.Key).ToArray());
    }

    static void ValidateMoves(IssueFlow flow,AssigneeFlow table,Dictionary<string,HandoffMember> members,
        Dictionary<string,string[]> targets)
    {
        var moves=table.Moves!;
        if(moves.Length>128 || moves.Any(x=>x==null) ||
            moves.DistinctBy(x=>(x.Type,x.State,x.From,x.NextState)).Count()!=moves.Length)throw new Denied(400);
        foreach(var route in moves)
        {
            if(route.Type is not ("bug" or "feature" or "improvement" or "task") ||
                route.From==null || string.IsNullOrEmpty(route.To) || route.From==route.To ||
                !OrdinaryMove(flow,route.State,route.NextState))throw new Denied(400);
            if(route.From!="" && !members.ContainsKey(route.From) || !targets[route.NextState].Contains(route.To) ||
                route.NextState=="review" && route.State=="working" && table.ReviewHandoff &&
                table.Edges.Any(e=>PmoEdge(e) && e.Type==route.Type && e.From==route.From))throw new Denied(422);
        }
    }

    Issue ApplyMoveAssignment(Project p,Human actor,Issue old,Issue next,AssigneeFlow table,HandoffMove route)
    {
        var flow=Flow(p.Id);
        var agents=Agents(p.Id);
        if(table.FlowRevision!=flow.Revision || table.Directory!=agents.Revision ||
            !OrdinaryMove(flow,old.State,next.State))throw new Denied(409);
        if(old.Fields.Assignee!=null && !ActiveAssignee(p,old.Fields) ||
            !MoveTargets(p,flow,agents,HandoffMembers(p,flow,agents))[next.State].Contains(route.To) || Control(p.Id).Stopped ||
            Governance(p.Id,old.Id)!=null || LockedForApproval(p.Id,old) ||
            LatestOrder(p.Id,old.Id)?.Running==true || JobFor(p.Id,old.Id)?.State=="started")throw AssignmentBlocked();
        var parts=route.To.Split(':');
        var fields=next.Fields with {Assignee=Guid.Parse(parts.Length==1?parts[0]:parts[1]),
            AgentName=parts.Length==1?null:parts[2]};
        Log(p.Id,actor.Id,"issue.auto-assign",next.Id,
            $"v{next.Revision} {old.State} -> {next.State} handoff={table.Revision} from={route.From} to={route.To}");
        return next with {Fields=fields};
    }

    string[] HandoffTargets(Project p,AssigneeFlow policy,string type,string state,string from)
    {
        var flow=Flow(p.Id);
        var agents=Agents(p.Id);
        if(policy.FlowRevision!=flow.Revision || policy.Directory!=agents.Revision)return [];
        var members=HandoffMembers(p,flow,agents);
        return policy.Edges.Where(e=>e.Type==type && e.State==state && e.From==from &&
            (e.To=="" || members.TryGetValue(e.To,out var m) && m.States.Contains(state))).Select(e=>e.To).ToArray();
    }

    void EndHandoffKeys(Guid project,Issue old,Guid? actor)
    {
        if(old.Fields.AgentName==null || old.Fields.Assignee is not Guid owner)return;
        foreach(var id in ClientList(project,owner).Items)
        {
            var key=Client(id);
            if(key.Issue==old.Id && key.Scopes.Contains("handoff"))Invalidate(key,actor);
        }
    }

    void CheckAssigneeEdit(Project p,Issue? old,IssueFields next,int? revision)
    {
        var from=old==null?"":AssigneeKey(old.Fields);
        var to=AssigneeKey(next);
        if(old!=null && old.State!="open" && to=="" && AssignmentRule(p.Id).Enabled)throw AssignmentBlocked();
        if(old?.ReviewTransfer!=null && (from!=to || old.Fields.Type!=next.Type))throw new Denied(409);
        if(from==to && (old==null || old.Fields.Type==next.Type || from==""))return;
        var policy=Handoffs(p.Id);
        if(revision!=null && revision!=policy.Revision)throw new Denied(409);
        var before=old!=null && policy.Edges.Any(e=>e.Type==old.Fields.Type);
        var after=policy.Edges.Any(e=>e.Type==next.Type);
        if(!after && (!before || from==""))return;
        if(revision!=policy.Revision)throw new Denied(409);
        if(old!=null && old.Fields.Type!=next.Type && from!="")throw new Denied(409);
        if(!HandoffTargets(p,policy,next.Type,old?.State??"open",from).Contains(to))throw new Denied(422);
    }

    Issue AssignedForHandoff(Project p,IssueAgent agent,Guid id)
    {
        var item=GetIssue(p.Id,id);
        if(item.Fields.Assignee!=agent.Owner || item.Fields.AgentName!=agent.Name ||
            !CanOwnAgent(p,agent.Owner) || Agents(p.Id).Policies?.Any(r=>r.Agent==agent && r.Permissions.Contains("handoff"))!=true)
            throw new Denied(403);
        if(Control(p.Id).Stopped || item.Resolution!=null || Governance(p.Id,id)!=null || LockedForApproval(p.Id,item) ||
            RequirementIndex(ImpactKey(p.Id,id)).Items.Count!=0 || LatestOrder(p.Id,id)?.Running==true ||
            JobFor(p.Id,id)?.State=="started")throw new Denied(409);
        UntrustedText.RequireSafe(item.Fields.Title,item.Fields.Body,item.Fields.Expected);
        return item;
    }

    object AgentHandoff(Principal principal,Guid issue,int? revision=null,int? workflow=null,string? target=null,string? reason=null)
    {
        var key=principal.Client;
        if(key.Issue!=issue || key.AgentName==null)throw new Denied(403);
        var p=Require(key.Project,key.Owner,"write");
        var agent=new IssueAgent(key.Owner,key.AgentName);
        var item=AssignedForHandoff(p,agent,issue);
        var policy=Handoffs(p.Id);
        if(key.HandoffRevision!=policy.Revision)throw new Denied(409);
        var from=AssigneeKey(item.Fields);
        var choices=HandoffTargets(p,policy,item.Fields.Type,item.State,from).Where(to=>to!="").ToArray();
        if(target==null)return new {issue,item.Revision,workflow=policy.Revision,item.State,choices};
        if(revision!=item.Revision || workflow!=policy.Revision)throw new Denied(409);
        if(!choices.Contains(target))throw new Denied(403);
        UntrustedText.RequireSafe(reason);
        var parts=target.Split(':');
        var (owner,name)=parts.Length==1?(Guid.Parse(target),(string?)null):(Guid.Parse(parts[1]),parts[2]);
        var next=item with {Revision=checked(item.Revision+1),Fields=item.Fields with {Assignee=owner,AgentName=name}};
        var note=$"AI {agent.Name} ／ 担当者ワークフロー 第{policy.Revision}版 ／ {reason}";
        var saved=PersistIssue(p,principal.User,item,next,"assigned",note);
        Remember(p.Id,issue,key.Owner,"handoff",note,saved.Revision);
        var result=DispatchAssignment(p,principal.User,item,saved);
        return new {issue,result.Revision,result.State,assignee=AssigneeKey(result.Fields)};
    }
}
