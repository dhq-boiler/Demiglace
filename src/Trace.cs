using System.Text.Json;
using System.Text.RegularExpressions;

record TraceRef(string Type,string Id);
record TraceNode(TraceRef Ref,string? Version=null,string? Label=null,Guid? File=null,string? Repository=null);
record TracePresentation(string Type,string Id,string Availability,string? Reason,DateTimeOffset? At,string? Version,string? Label);
record TraceEdge(Guid Id,TraceRef From,TraceRef To,string Relation,bool Manual,Guid? Actor,DateTimeOffset Created,
    string? Reason=null,DateTimeOffset? Removed=null,Guid? RemovedBy=null);
record LinkInput(TraceRef From,TraceRef To,string Relation);
record LinkedMinutes(List<string> Ids, bool Partial);
record UnlinkInput(string Reason);

sealed partial class Store
{
    static TraceRef RefOf(string type,Guid id)=>new(type,id.ToString());
    static TraceRef IssueRefOf(Guid id)=>RefOf("issue",id);
    static TraceRef BillRef(WorkScope m)=>new("requirement_version",$"{m.Requirement}.{m.Revision}");
    static string TracePath(Guid p,TraceRef node)=>$"trace/node/{p}/{node.Type}/{node.Id}";

    TraceRef IndexNode(Guid p,TraceRef node,string? version=null,string? label=null,Guid? file=null,string? repository=null)
    {
        Save(TracePath(p,node),new TraceNode(node,version,label,file,repository));
        return node;
    }

    static readonly HashSet<string> NodeKinds=["issue","requirement","requirement_version","order","wbs",
        "minutes","evidence","submission","test_plan","trial","verdict","improvement","audit_ref",
        "replay_run","recipe_version","video","regression","regression_result","release","release_approval","incident",
        "git_commit","git_pr","git_issue","ci_run","design_snapshot","minutes_snapshot","wbs_snapshot"];

    TraceNode TraceAt(Guid p,TraceRef? node)
    {
        if(node?.Type==null || node.Id==null || !NodeKinds.Contains(node.Type) ||
           !Regex.IsMatch(node.Id,@"\A[a-zA-Z0-9_.-]{1,161}\z"))throw new Denied(400);
        if(Load<TraceNode>(TracePath(p,node)) is {} entry)return entry;
        if(node.Type=="issue" && Guid.TryParseExact(node.Id,"D",out var id) && id.ToString()==node.Id)
        {
            var item=GetIssue(p,id);
            return new(node,item.Revision.ToString(),item.Fields.Title);
        }
        throw new Denied(404);
    }

    static string EdgeKey(Guid p,TraceRef from,TraceRef to,string rel)=>
        $"trace/pair/{p}/{Hash(JsonSerializer.SerializeToUtf8Bytes(new {from,to,rel}))}";

    TraceEdge Connect(Guid p,TraceRef from,TraceRef to,string relation,Guid? actor=null)
    {
        if(from==to)throw new Denied(400);
        var key=EdgeKey(p,from,to,relation);
        if(Load<GuidRef>(key) is {} previous &&
           Load<TraceEdge>($"trace/link/{p}/{previous.Id}") is {Removed:null} prior)
        {
            if(actor!=null)throw new Denied(409);
            return prior;
        }
        var edge=new TraceEdge(Guid.NewGuid(),from,to,relation,actor!=null,actor,DateTimeOffset.UtcNow);
        Save($"trace/link/{p}/{edge.Id}",edge);
        Save(key,new GuidRef(edge.Id));
        foreach(var (dir,node) in new[]{("out",from),("in",to)})
        {
            var path=$"trace/{dir}/{p}/{node.Type}/{node.Id}";
            int n=checked(Count(path)+1);
            Save($"{path}/{n}",new GuidRef(edge.Id));
            Save(path,new IssueCount(n));
        }
        if(actor!=null)Log(p,actor,"trace.link",edge.Id,relation);
        return edge;
    }

    public TraceEdge LinkTrace(Guid p,Human actor,LinkInput input)
    {
        Require(p,actor.Id,"manage");
        if(input.Relation is not ("related" or "documents" or "tests"))throw new Denied(400);
        TraceAt(p,input.From);
        TraceAt(p,input.To);
        return Connect(p,input.From,input.To,input.Relation,actor.Id);
    }

    public TraceEdge TraceLink(Guid p,Human actor,Guid id)
    {
        Require(p,actor.Id,"manage");
        return Load<TraceEdge>($"trace/link/{p}/{id}")??throw new Denied(404);
    }

    public void UnlinkTrace(Guid p,Human actor,Guid id,UnlinkInput input)
    {
        Require(p,actor.Id,"manage");
        if(!Filled(input.Reason,500))throw new Denied(400);
        var key=$"trace/link/{p}/{id}";
        var link=Load<TraceEdge>(key)??throw new Denied(404);
        if(!link.Manual || link.Removed!=null)throw new Denied(409);
        Save(key,link with {Removed=DateTimeOffset.UtcNow,RemovedBy=actor.Id,Reason=input.Reason});
        Log(p,actor.Id,"trace.unlink",id,link.Relation);
    }

    TracePresentation DescribeNode(Guid p,Grant grant,TraceNode node,bool delegated)
    {
        var (type,id)=node.Ref;
        var limited=grant.Allows("audit") || type=="audit_ref" ||
            (type=="requirement_version" && !grant.Allows("legislate")) ||
            (node.Repository!=null && !GitHubSettings.Read(p).Repositories.Contains(node.Repository,StringComparer.OrdinalIgnoreCase));
        if(type=="audit_ref")limited=!grant.Allows("audit");
        TracePresentation State(string availability,string? reason=null,DateTimeOffset? at=null)=>
            new(type,id,availability,reason,at,availability=="restricted"?null:node.Version,
                availability=="available"?node.Label:null);
        if(limited)return State("restricted");
        if(node.File is Guid file)
        {
            var meta=Load<Attachment>($"file/{p}/{file}");
            if(meta==null)return State("missing","metadata_missing");
            if(delegated || !grant.CanRead(meta.Kind))
            {
                if(delegated || !grant.Allows("manage") || meta.Kind is not ("judiciary" or "work"))
                    return State("restricted");
            }
            // Automatic reclamation records a deletion reason too. Preserve its cause after the sweep.
            if(meta.DeletedBy==null && meta.Expired)return State("expired","保存期限満了",meta.Expires);
            if(meta.DeleteReason!=null)return State("deleted",meta.DeleteReason,meta.DeletedAt);
            if(VerifiedCourtFile(p,file,meta.Kind,node.Version??"")==null)return State("missing","integrity_or_storage");
        }
        return State("available");
    }

    const int ScanLimit=800;
    TraceEdge? EdgeAt(Guid p,string path,int index)
    {
        var key=Load<GuidRef>($"{path}/{index}");
        if(key==null)return null;
        var edge=Load<TraceEdge>($"trace/link/{p}/{key.Id}");
        return edge?.Id==key.Id ? edge : null;
    }

    // Issue details should not traverse unrelated evidence or require a specific collaboration tool.
    LinkedMinutes? ReadLinkedMinutes(Guid project,Guid issue)
    {
        var target=IssueRefOf(issue);
        var path=$"trace/in/{project}/issue/{issue}";
        var count=Count(path);
        var partial=count>ScanLimit;
        var ids=new List<string>();
        for(int n=count;n>Math.Max(0,count-ScanLimit);n--)
        {
            var link=EdgeAt(project,path,n);
            if(link==null || link.To!=target){partial=true;continue;}
            if(link is not {Removed:null,Relation:"documents",From.Type:"minutes_snapshot"})continue;
            if(Load<TraceNode>(TracePath(project,link.From)) is not { } pin || pin.Ref!=link.From ||
               pin.File!=null || pin.Repository!=null || pin.Label+"."+pin.Version!=link.From.Id)
            {
                partial=true;
                continue;
            }
            ids.Add(link.From.Id);
        }
        return ids.Count==0 && !partial ? null : new(ids,partial);
    }

    public object TraceGraph(Guid p,Guid actor,TraceRef start,string direction,int depth,bool delegated=false)
    {
        var grant=Find(p,actor).Members[actor];
        if(!grant.Allows("read") && !grant.Allows("audit"))throw new Denied(403);
        if(depth is <1 or >4 || direction is not ("in" or "out" or "both"))throw new Denied(400);
        var nodes=new Dictionary<TraceRef,object>();
        var links=new Dictionary<Guid,object>();
        var queue=new Queue<(TraceRef Node,int Level)>();
        void Add(TraceRef node,int level)
        {
            nodes.Add(node,DescribeNode(p,grant,TraceAt(p,node),delegated));
            queue.Enqueue((node,level));
        }
        Add(start,0);
        int scanned=0;
        bool truncated=false, directTruncated=false;
        while(!truncated && queue.TryDequeue(out var step))
        {
            foreach(var dir in direction=="both"?new[]{"out","in"}:new[]{direction})
            {
                var path=$"trace/{dir}/{p}/{step.Node.Type}/{step.Node.Id}";
                for(int n=Count(path);n>0;n--)
                {
                    if(++scanned>ScanLimit){truncated=true;break;}
                    var edge=EdgeAt(p,path,n)??throw new Denied(409);
                    var id=edge.Id;
                    if(edge.Removed!=null || links.ContainsKey(id))continue;
                    var next=dir=="out"?edge.To:edge.From;
                    if(step.Level==depth && !nodes.ContainsKey(next)){truncated=true;break;}
                    if(!nodes.ContainsKey(next))
                    {
                        if(nodes.Count>=200){truncated=true;break;}
                        Add(next,step.Level+1);
                    }
                    links.Add(id,new {id,edge.From,edge.To,edge.Relation});
                }
                if(truncated)break;
            }
            // Indirect neighbors can exceed the depth limit even when the direct list is complete.
            if(step.Level==0)directTruncated=truncated;
        }
        return new {nodes=nodes.Values.ToArray(),links=links.Values.ToArray(),truncated,directTruncated};
    }

    void TraceAudit(Guid p,TraceRef source)
    {
        var head=Head(p);
        var audit=IndexNode(p,new("audit_ref",head.Sequence.ToString()),head.Digest);
        Connect(p,source,audit,"recorded");
    }

    void TraceBill(Guid p,Bill bill)
    {
        var root=IndexNode(p,RefOf("requirement",bill.Id));
        var version=IndexNode(p,new("requirement_version",$"{bill.Id}.{bill.Revision}"),BillDigest(p,bill),bill.Text.Title);
        Connect(p,root,version,"version");
        if(bill.Revision>1 && Load<TraceNode>(TracePath(p,new("requirement_version",$"{bill.Id}.{bill.Revision-1}"))) is {} old)
            Connect(p,old.Ref,version,"amended");
        foreach(var issue in bill.Text.Issues)Connect(p,version,IssueRefOf(issue),"specifies");
        TraceAudit(p,version);
    }

    void TraceOrder(WorkOrder order)
    {
        var p=order.Project;
        var node=IndexNode(p,RefOf("order",order.Id),order.Version.ToString(),order.State);
        Connect(p,IssueRefOf(order.Issue),node,"delegates");
        Connect(p,IndexNode(p,new("wbs",order.Plan.Wbs)),node,"plans");
        foreach(var mandate in order.Mandates)
        {
            var version=IndexNode(p,BillRef(mandate),mandate.Digest,ReadBill(p,mandate.Requirement).Text.Title);
            Connect(p,version,node,"authorizes");
        }
        if(order.Submission is {} delivery)
        {
            Save($"trace/submission/{p}/{delivery.ArtifactDigest}",new GuidRef(order.Issue));
            Connect(p,node,IndexNode(p,new("submission",delivery.ArtifactDigest),delivery.ArtifactDigest,
                file:delivery.File),"produces");
        }
        TraceAudit(p,node);
    }

    void TraceReplay(Guid p,Guid issue,Guid run,int version)
    {
        var recipe=Published(RecipeKey(p,issue),version);
        var replay=IndexNode(p,RefOf("replay_run",run),version.ToString());
        var source=IndexNode(p,new("recipe_version",$"{issue}.{version}"),recipe.Digest,recipe.Recipe.Environment.BuildHash);
        Connect(p,IssueRefOf(issue),replay,"replays");
        Connect(p,source,replay,"executed_as");
    }
}

static partial class AccessApi
{
    static void MapTrace(RouteGroupBuilder group)
    {
        var routes=group.MapGroup("/{id:guid}/trace");
        MapSources(routes);
        routes.MapGet("/{type}/{node}",(HttpContext c,Guid id,string type,string node,string? direction,int? depth)=>
            Results.Ok(Db(c).TraceGraph(id,Actor(c).Id,new(type,node),direction??"both",depth??1)));
        routes.MapGet("/links/{link:guid}",(HttpContext c,Guid id,Guid link)=>Results.Ok(Db(c).TraceLink(id,Actor(c),link)));
        routes.MapPost("/links",(HttpContext c,Guid id,LinkInput input)=>Results.Ok(Db(c).LinkTrace(id,Actor(c),input)));
        routes.MapPost("/links/{link:guid}/unlink",(HttpContext c,Guid id,Guid link,UnlinkInput input)=>{
            Db(c).UnlinkTrace(id,Actor(c),link,input);
            return Results.NoContent();
        });
    }
}
