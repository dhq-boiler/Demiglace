using System.Text.Json;
using System.Text.Json.Serialization;

record FlowNode(string Id,string Label,Guid? Approver=null,bool Terminal=false);
record FlowEdge(string From,string To,string? Label=null,string? Role=null,bool RequireReason=false);
record CompletionRoute(string From,string To);
record AiCompletion(int Revision,CompletionRoute[] Routes);
record ReviewSettings(int Revision,bool Enabled);
record FlowOrder(int Revision,int FlowRevision,string[] States);
record IssueFlow(int Revision,FlowNode[] Nodes,FlowEdge[] Edges,bool Explicit=false,
    [property: JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] AiCompletion? AiCompletion=null,
    [property: JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] ReviewSettings? ReviewStages=null,
    int OrderRevision=0)
{
    public FlowNode Node(string id)=>Nodes.Single(n=>n.Id==id);
    public bool End(string id)=>id=="done" || Node(id).Terminal;
    public bool Back(FlowEdge e)=>(e.From=="review" || Node(e.From).Approver!=null) &&
        !End(e.To) && e.To!="review" && Node(e.To).Approver==null;
    public string Action(FlowEdge e)
    {
        if(Back(e))return "return";
        if(Node(e.From).Approver!=null)return "authorize";
        if(End(e.From))return "reopen";
        if(e.To=="done")return "complete";
        if(e.To=="review")return "review";
        if(e.From=="open" && e.To=="working")return "start";
        return "go:"+e.To;
    }
    public string Permission(FlowEdge e)=>e.Role??(e.From=="review"||Node(e.From).Approver!=null||End(e.To)?"approve":"write");

    public FlowEdge? CompletionEdge(CompletionRoute route) =>
        Edges.SingleOrDefault(e=>e.From==route.From && e.To==route.To && e.From!="review" &&
            !End(e.From) && Node(e.From).Approver==null && !End(e.To) && Permission(e)=="write" && !e.RequireReason);

    // Older diagrams stored only forward edges. Materialize implicit transitions without rewriting history.
    public IssueFlow Expand()
    {
        if(Explicit)return this;
        List<FlowEdge> edges=[..Edges,new("review","done"),new("review","working"),new("done","working")];
        edges.AddRange(Nodes.Where(n=>n.Approver!=null).Select(n=>new FlowEdge(n.Id,"working")));
        return this with {Edges=edges.ToArray(),Explicit=true};
    }
}

sealed partial class Store
{
    static readonly string[] CoreStates=["open","working","review","done"];
    static string FlowPath(Guid project)=>$"issue-flow/{project}";
    static IssueFlow DefaultFlow()=>new IssueFlow(0,
        [new("open","未対応"),new("working","対応中"),new("review","確認待ち"),new("done","完了")],
        [new("open","working"),new("working","review")]);
    IssueFlow Flow(Guid project)=> (Load<IssueFlow>(FlowPath(project))??DefaultFlow()).Expand();

    public IssueFlow ReadFlow(Guid project,Guid actor)
    {
        var p=Find(project,actor);
        if(!p.Members[actor].Allows("manage") && !p.Members[actor].Allows("read") &&
           !p.Members[actor].Allows("audit"))throw new Denied(403);
        return Diagram(project) with { AiCompletion=CompletionFor(project),ReviewStages=StageSettings(project) };
    }

    // A visual edit must not invalidate a handoff, a published snapshot or a pending approval.
    static string OrderKey(Guid project)=>$"issue-flow-order/{project}";
    IssueFlow Diagram(Guid project)
    {
        var flow=Flow(project);
        var order=Load<FlowOrder>(OrderKey(project));
        if(order==null || order.FlowRevision!=flow.Revision)return flow;
        return flow with {OrderRevision=order.Revision,Nodes=order.States.Select(flow.Node).ToArray()};
    }

    // The diagram revision also pins the public workspace, handoffs and acceptance plans.
    static string CompletionKey(Guid project)=>$"issue-completion/{project}";
    AiCompletion? CompletionFor(Guid project)=>Load<AiCompletion>(CompletionKey(project));

    AiCompletion? SaveCompletion(Guid project,Guid actor,IssueFlow flow,AiCompletion? current)
    {
        var input=flow.AiCompletion;
        if((input?.Revision??0)!=(current?.Revision??0))throw new Denied(409);
        if(input==null)return current;
        if(input.Routes is not {Length:<=12} || input.Routes.Any(r=>r==null || flow.CompletionEdge(r)==null) ||
           input.Routes.DistinctBy(r=>r.From).Count()!=input.Routes.Length)throw new Denied(400);
        var routes=input.Routes.OrderBy(r=>r.From,StringComparer.Ordinal).ToArray();
        if(routes.SequenceEqual(current?.Routes??[]))return current;
        var next=new AiCompletion(checked(input.Revision+1),routes);
        var key=CompletionKey(project);
        Save(key,next);
        Save($"{key}/{next.Revision}",next);
        Log(project,actor,"workflow.ai-completion",project,$"v{next.Revision} "+Hash(JsonSerializer.SerializeToUtf8Bytes(next,JsonSerializerOptions.Web)));
        return next;
    }

    public IssueFlow SaveFlow(Guid project,Guid actor,IssueFlow input)
    {
        var p=Require(project,actor,"manage");
        var current=Diagram(project);
        if(current.Revision!=input.Revision || current.OrderRevision!=input.OrderRevision)throw new Denied(409);
        if(input.Nodes is not {Length:>=4 and <=12} || input.Edges is not {Length:>=2 and <=32} ||
            input.Nodes.Any(n=>n==null || n.Id==null || (!CoreStates.Contains(n.Id) &&
                !System.Text.RegularExpressions.Regex.IsMatch(n.Id,@"\As[0-9a-f]{12}\z")) ||
                string.IsNullOrWhiteSpace(n.Label) || n.Label.Length>24 || n.Label!=n.Label.Trim() ||
                n.Label.Any(char.IsControl) || n.Label=="すべて") ||
            input.Nodes.Select(n=>n.Label).Distinct(StringComparer.OrdinalIgnoreCase).Count()!=input.Nodes.Length)
            throw new Denied(400);
        var ids=input.Nodes.Select(n=>n.Id).ToHashSet();
        if(ids.Count!=input.Nodes.Length || CoreStates.Except(ids).Any() ||
            input.Nodes.Any(n=>n.Terminal && (CoreStates.Contains(n.Id)||n.Approver!=null)) ||
            input.Edges.Any(e=>e==null))throw new Denied(400);
        input=input.Expand();
        var gates=input.Nodes.Where(n=>n.Approver!=null).ToArray();
        var gateIds=gates.Select(n=>n.Id).ToHashSet();
        if(gates.Any(n=>CoreStates.Contains(n.Id)) || gates.Length!=gateIds.Count ||
           gates.Select(n=>n.Approver).Distinct().Count()!=gates.Length)throw new Denied(400);
        foreach(var e in input.Edges)
        {
            if(!ids.Contains(e.From)||!ids.Contains(e.To)||e.From==e.To||e.To=="open"||
               e.From=="open"&&e.To=="review"||e.To=="done"&&e.From!="review"||
               e.Label is {} label && (string.IsNullOrWhiteSpace(label)||label.Length>32||label.Trim()!=label||label.Any(char.IsControl))||
               e.Role is not (null or "approve" or "write" or "run"))throw new Denied(400);
            if(input.End(e.From) && (input.End(e.To)||gateIds.Contains(e.To)||e.To=="review") ||
               gateIds.Contains(e.From)&&input.End(e.To) || e.From=="review"&&gateIds.Contains(e.To) ||
               (gateIds.Contains(e.From)||e.From=="review")&&input.Permission(e)!="approve")
                throw new Denied(400);
        }
        if(input.Edges.GroupBy(e=>(e.From,Action:input.Action(e))).Any(g=>g.Count()>1) ||
           !input.Edges.Any(e=>e.To=="done") ||
           !input.Edges.Any(e=>e.From=="review"&&input.Back(e)))throw new Denied(400);
        var routes=input.Edges.Where(e=>!input.Back(e)&&!input.End(e.From)).ToArray();
        foreach(var node in gates)
        {
            if(!p.Members.TryGetValue(node.Approver!.Value,out var grant) || !grant.Allows("approve") ||
               Load<Human>("user/"+grant.Name) is not {Digest.Length:>0} user || user.Id!=node.Approver)
                throw new Denied(422);
            if(routes.Count(e=>e.From==node.Id)!=1 || !input.Edges.Any(e=>e.From==node.Id&&input.Back(e)))throw new Denied(400);
        }
        // Walk backwards so the graph, not the order of the submitted nodes, determines seniority.
        string target="review";
        for(int i=0;i<gates.Length;i++)
        {
            var incoming=routes.Where(e=>e.To==target).ToArray();
            if(incoming.Length!=1 || !gateIds.Remove(incoming[0].From))throw new Denied(400);
            target=incoming[0].From;
        }
        // Reopening a closed issue must never be the only route to a step.
        foreach(bool forward in new[]{true,false})
        {
            var seen=forward?new HashSet<string>{"open"}:ids.Where(input.End).ToHashSet();
            for(int pass=0;pass<ids.Count;pass++)
                foreach(var e in routes)
                    if(seen.Contains(forward?e.From:e.To))seen.Add(forward?e.To:e.From);
            if(ids.Any(id=>!seen.Contains(id)))throw new Denied(400);
        }
        if(TagTriageFor(project).State is {} triaged && (!ids.Contains(triaged) || input.End(triaged)))
            throw new Denied(409);
        var removed=current.Nodes.Where(n=>!ids.Contains(n.Id) ||
            n.Terminal!=input.Node(n.Id).Terminal || (n.Approver!=null)!=gates.Any(g=>g.Id==n.Id)).Select(n=>n.Id).ToHashSet();
        if(removed.Count>0)
        {
            var count=Count($"count/{project}");
            for(int page=0;page*PageSize<count;page++)
            {
                var items=Load<List<IssueRef>>($"refs/{project}/{page}")??throw new Denied(409);
                if(items.Any(i=>removed.Contains(i.Revision==0?GetIssue(project,i.Id).State:i.State)))
                    throw new Denied(409);
            }
        }
        var unchanged=input.Nodes.Length==current.Nodes.Length && input.Nodes.All(current.Nodes.Contains)
            && input.Edges.SequenceEqual(current.Edges);
        var stages=SaveReviewSettings(project,actor,input,unchanged);
        var completion=SaveCompletion(project,actor,input,CompletionFor(project));
        if(unchanged && !input.Nodes.SequenceEqual(current.Nodes))
        {
            var order=new FlowOrder(checked(current.OrderRevision+1),current.Revision,input.Nodes.Select(n=>n.Id).ToArray());
            Save(OrderKey(project),order);
            Log(project,actor,"workflow.order",project,$"v{current.Revision} order={order.Revision} {string.Join(",",order.States)}");
            return input with {OrderRevision=order.Revision,AiCompletion=completion,ReviewStages=stages};
        }
        if((input.AiCompletion!=null || input.ReviewStages!=null || stages!=null || current.OrderRevision>0) && unchanged)
            return current with {AiCompletion=completion,ReviewStages=stages};
        var next=input with {Revision=checked(input.Revision+1),AiCompletion=null,ReviewStages=null,OrderRevision=0};
        Save(FlowPath(project),next);
        ChangeList(project);
        Save($"{FlowPath(project)}/{next.Revision}",next);
        Log(project,actor,"workflow.save",project,$"v{next.Revision} "+Hash(JsonSerializer.SerializeToUtf8Bytes(next,JsonSerializerOptions.Web)));
        return next with {AiCompletion=completion,ReviewStages=stages};
    }

    bool LockedForApproval(Guid project,Issue item)
    {
        var flow=Flow(project);
        return flow.Nodes.Any(n=>n.Approver!=null && (item.State==n.Id || item.State=="review"));
    }

}
