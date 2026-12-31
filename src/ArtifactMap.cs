using System.Text.Json;

record ArtifactPoint(string Key,string Kind,string Name,string? Version=null,string? Description=null,
    int? Issue=null,int? Record=null,int? Handoff=null,StartingSection? Document=null,string? Thread=null,
    string? Remaining=null,string? Next=null);
record ArtifactArrow(string From,string To,string Relation,DateTimeOffset At);

sealed partial class Store
{
    public object ArtifactMap(Guid p,Guid id,Human actor)
    {
        var grant=Require(p,actor.Id,"read").Members[actor.Id];
        var ticket=GetIssue(p,id);
        var root=$"issue:{ticket.Number}";
        var points=new Dictionary<string,ArtifactPoint>();
        var relations=new HashSet<ArtifactArrow>();
        var cache=new Dictionary<Guid,IssueRef>();
        var traceIds=new Dictionary<TraceRef,string?>();
        var papers=new Dictionary<string,StartingSection>();
        static string Token(string type,params string[] parts)=>type+":"+Hash(JsonSerializer.SerializeToUtf8Bytes(parts));
        string Node(ArtifactPoint n)
        {
            points.TryAdd(n.Key,n);
            return n.Key;
        }
        string Ticket(Guid issue)
        {
            if(!cache.TryGetValue(issue,out var value))cache[issue]=value=Summary(GetIssue(p,issue));
            return Node(new($"issue:{value.Number}","issue",$"#{value.Number} {value.Title}",
                "v"+value.Revision,Issue:value.Number));
        }
        static string Decision(int number)=>"record:"+number;
        static string Section(string kind,int revision)=>$"book:{kind}:{revision}";
        string Commit(string hash)=>Node(new("commit:"+hash.ToLowerInvariant(),"commit",hash.ToLowerInvariant()));
        string Thread(string code)=>Node(new(Token("thread",code),"thread",code,Thread:code));
        string Book(string kind,int revision)=>Node(new(Section(kind,revision),"document",kind,"v"+revision));
        static string H(int issue,int h)=>$"H:{issue}:{h}";
        void Link(string? from,string? to,string role,DateTimeOffset at)
        {
            if(from!=null && to!=null && from!=to)relations.Add(new(from,to,role,at));
        }

        // Project-local identities join shared artifacts without copying the source into a second index.
        cache[id]=Summary(ticket);
        Ticket(id);
        bool limited;
        var dc=Count(RecordsKey(p));
        for(int n=dc;n>Math.Max(0,dc-512);n--)
        {
            var a=SnapshotAt(p,n);
            var x=a.Data;
            var when=a.RecordedAt;
            var status=HandoffDecisionState(p,n);
            var choice=Node(new(Decision(n),"decision",$"#{n} {x.Title}",status,x.Summary,Record:n));
            foreach(var issue in x.Related.Prepend(a.Issue))Link(Ticket(issue),choice,"motivates",when);
            if(x.Supersedes is int old)Link(Decision(old),choice,"corrected",when);
            foreach(var hash in x.Commits)Link(choice,Commit(hash),"implements",when);
            foreach(var doc in x.Documents)Link(Book(doc.Kind,doc.Revision),choice,"informs",when);
            foreach(var test in x.Tests)
                Link(choice,Node(new(Token("check",n.ToString(),test),"test",test,Record:n)),"verified",when);
            if(x.Thread!=null)Link(Thread(x.Thread),choice,"records",when);
        }
        limited=dc>512;
        int inspected=0,rows=0;
        foreach(var item in GuestRefs(p).Prepend(Summary(ticket)).DistinctBy(x=>x.Id))
        {
            if(inspected++>=1000 || rows>=500){limited=true;break;}
            cache[item.Id]=item;
            var path=HandoffsKey(p,item.Id);
            for(int i=Count(path);i>=1;i--)
            {
                if(rows++>=500){limited=true;break;}
                var record=HandoffAt(path,i);
                var n=record.Note;
                var when=record.At;
                var work=Node(new(H(item.Number,i),"handoff",$"#{item.Number} · H{i}","v"+n.Revision,
                    n.Achieved,item.Number,Handoff:i,Remaining:n.Remaining,Next:n.Next));
                Link(Ticket(item.Id),work,"produces",when);
                var a=Node(new(Token("artifact",n.Artifact!,n.Version!),"artifact",n.Artifact!,n.Version));
                Link(work,a,"produces",when);
                if(n.Version!.Length is 40 or 64 && n.Version.All(char.IsAsciiHexDigit))
                    Link(Commit(n.Version),a,"produces",when);
                var test=Node(new(H(item.Number,i)+":test","test",$"#{item.Number} · H{i}",n.Outcome,n.Test,item.Number,Handoff:i));
                Link(a,test,"verified",when);
                if(n.Previous is int prev)Link(H(item.Number,prev),work,"continues",when);
                if(n.Decision is int decision)Link(Decision(decision),a,"implements",when);
                if(record.Document is {} doc)
                {
                    if(!papers.TryGetValue(doc.Key,out var section))papers.Add(doc.Key,section=StartingText(p,doc));
                    var anchor=Node(new("section:"+doc.Key,"section",doc.Heading.Length>0?doc.Heading:doc.Kind,
                        $"v{doc.Revision} · {doc.Chapter} L{doc.Line}",section.Excerpt,Document:section));
                    Link(Book(doc.Kind,doc.Revision),anchor,"contains",when);
                    Link(anchor,a,"defines",when);
                }
                if(n.From!=null)Link(Thread(n.From),work,"handsOff",when);
                if(n.To!=null)Link(work,Thread(n.To),"continues",when);
            }
        }

        // A restricted trace neighbor cannot act as a bridge between two visible artifacts.
        string? Visible(TraceRef key)
        {
            if(traceIds.TryGetValue(key,out var cached))return cached;
            var source=TraceAt(p,key);
            if(DescribeNode(p,grant,source,false).Availability!="available")return traceIds[key]=null;
            return traceIds[key]=key.Type switch {
                "issue"=>Ticket(Guid.Parse(key.Id)),
                "git_commit" when source.Version is {Length:40 or 64} sha && sha.All(char.IsAsciiHexDigit)=>Commit(sha),
                "minutes_snapshot" when key.Id.StartsWith("t3-v2.",StringComparison.Ordinal)=>Thread(key.Id),
                _=>Node(new(Token("trace",key.Type,key.Id),key.Type,source.Label??key.Id,source.Version))
            };
        }
        var todo=new Queue<(TraceRef Id,int Depth)>();
        var seen=new HashSet<TraceRef>();
        todo.Enqueue((IssueRefOf(id),0));
        int processed=0;
        while(todo.TryDequeue(out var step))
        {
            if(!seen.Add(step.Id))continue;
            if(processed++>=100){limited=true;break;}
            if(Visible(step.Id)==null)continue;
            foreach(var direction in new[]{"in","out"})
            {
                var path=$"trace/{direction}/{p}/{step.Id.Type}/{step.Id.Id}";
                for(int i=Count(path);i>0;i--)
                {
                    var edge=EdgeAt(p,path,i);
                    if(edge==null || edge.Removed!=null)continue;
                    var adjacent=edge.From==step.Id?edge.To:edge.From;
                    var neighbor=Visible(adjacent);
                    if(neighbor==null)continue;
                    Link(Visible(edge.From),Visible(edge.To),edge.Relation,edge.Created);
                    if(step.Depth<3 && !seen.Contains(adjacent))todo.Enqueue((adjacent,step.Depth+1));
                }
            }
        }

        var valid=relations.Where(x=>points.ContainsKey(x.From)&&points.ContainsKey(x.To)).ToArray();
        var outgoing=valid.ToLookup(x=>x.From);
        var incoming=valid.ToLookup(x=>x.To);
        var connected=new HashSet<string>{root};
        var queue=new Queue<string>();
        queue.Enqueue(root);
        while(queue.TryDequeue(out var here))
        {
            foreach(var adjacent in outgoing[here].Select(x=>x.To).Concat(incoming[here].Select(x=>x.From)))
                if(connected.Add(adjacent))queue.Enqueue(adjacent);
        }
        return new {root,limited,nodes=connected.Select(k=>points[k]).ToArray(),
            links=valid.Where(e=>connected.Contains(e.From)&&connected.Contains(e.To)).OrderBy(e=>e.At).ToArray()};
    }
}

static partial class AccessApi
{
    static void MapArtifactMap(RouteGroupBuilder issues)=>
        issues.MapGet("/{issue:guid}/artifacts",(HttpContext c,Guid id,Guid issue)=>Results.Ok(Db(c).ArtifactMap(id,issue,Actor(c))));
}
