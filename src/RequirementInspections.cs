using System.Text.Json;

record InspectionInput(int Revision,int Latest,string Digest,string[] Sources);
record InspectionFinding(string Category,string Source,string Quote,string Test,string Question,string? AnswerSource,string? AnswerQuote);
record InspectionVote(Guid RequestId,int Index,string Choice,string Reason);
record InspectionChoice(Guid Actor,string Choice,string Reason,DateTimeOffset At);
record InspectionRun(Guid Id,int Number,Guid Author,int Revision,DateTimeOffset Created,string Digest,string? Commit,
    string[] Sources,InspectionReference[] References,IssueAgent Agent,int Directory,int Control,int Membership,InspectionFinding[]? Findings=null,
    Dictionary<int,InspectionChoice>? Choices=null,string? Failure=null);
record InspectionReference(string Id,string Kind,string Chapter,int Revision);
record InspectionText(string Id,string Kind,string Chapter,int Revision,string Text);

sealed partial class Store
{
    static string InspectionPath(Guid p,Guid i)=>$"inspections/{p}/{i}";
    static string TextDigest(InspectionText[] inputs,string? commit)=>
        Hash(JsonSerializer.SerializeToUtf8Bytes(new {inputs,commit}));
    InspectionRun InspectionAt(Guid p,Guid i,int n)=>Load<InspectionRun>($"{InspectionPath(p,i)}/{n}")??throw new Denied(404);
    IssueAgent? Inspector(Guid p)=>Agents(p).Policies?.SingleOrDefault(r=>r.Permissions.Contains("inspect"))?.Agent;
    (InspectionText[] Inputs,string? Commit,string? Block) InspectionSources(Project p,Issue item)
    {
        var head=DocumentIndex(p.Id);
        var commit=head.Git?.IntegratedCommit;
        var list=new List<InspectionText>{new("issue","issue",$"#{item.Number}",item.Revision,
            string.Join("\n",new[]{item.Fields.Title,item.Fields.Body,item.Fields.Expected}.Where(x=>!string.IsNullOrWhiteSpace(x))))};
        foreach(var v in head.Current.Where(x=>x.Revision>0))
        {
            var chapters=v.Git?ChaptersAt(p.Id,v.Source,v.Kind):[new GitChapter(v.Kind,SourceAt(p.Id,v.Source,v.Kind))];
            foreach(var c in chapters)list.Add(new($"d{list.Count}",v.Kind,c.Path,v.Revision,c.Body));
        }
        string? block=!IssueTransferAllowed(p.Id,item)?"外部AIへの送信は未承認":Control(p.Id).Stopped?"緊急停止中":
            head.Git!=null && !GitComparison(ReadGit(p.Id),head.Git).Integrated?"Gitの現行版を取得・照合してください":
            list.Count==1?"参照できる承認済み文書がありません":
            Inspector(p.Id) is not {} a || !p.Members.TryGetValue(a.Owner,out var grant) || !grant.Allows("read")?
                "要件確認専用AIが未設定または失効":null;
        return (list.ToArray(),commit,block);
    }

    bool InspectionCurrent(Project p,Issue issue,InspectionRun run,string digest)=>
        run.Revision==issue.Revision && run.Digest==digest && run.Directory==Agents(p.Id).Revision &&
        run.Control==AiControl(p.Id,issue.Id).Revision && IssueTransferAllowed(p.Id,issue) && run.Membership==p.Revision && Inspector(p.Id)==run.Agent &&
        p.Members.TryGetValue(run.Author,out var grant) && grant.Allows("write");

    public object InspectionView(Guid id,Guid issue,Human user,int? number=null)
    {
        var p=Require(id,user.Id,"read");
        var item=GetIssue(id,issue);
        var latest=Count(InspectionPath(id,issue));
        var (texts,commit,block)=InspectionSources(p,item);
        var digest=TextDigest(texts,commit);
        var run=number!=null || latest>0?InspectionAt(id,issue,number??latest):null;
        bool active=run!=null && run.Number==latest && InspectionCurrent(p,item,run,digest);
        var status=run==null?(block==null?"none":"unknown"):!active?"stale":block!=null || run.Failure!=null?"unknown":
            run.Findings!=null?"answered":run.Created.AddHours(1)<=DateTimeOffset.UtcNow?"expired":"pending";
        return new {item.Revision,latest,texts,commit,block,digest,run,status,agent=Inspector(id)?.Name,
            write=p.Members[user.Id].Allows("write")};
    }

    public object AskInspection(Guid id,Guid issue,Human user,InspectionInput input)
    {
        var p=Require(id,user.Id,"write");
        var item=GetIssue(id,issue);
        var path=InspectionPath(id,issue);
        var (texts,commit,block)=InspectionSources(p,item);
        if(input.Revision!=item.Revision || item.Resolution!=null || input.Latest!=Count(path) ||
            block!=null || input.Digest!=TextDigest(texts,commit))throw new Denied(409);
        if(input.Sources is not {Length:>=2 and <=32} || !input.Sources.Contains("issue") ||
            texts.Count(t=>input.Sources.Contains(t.Id))!=input.Sources.Length)throw new Denied(400);
        var selected=texts.Where(t=>input.Sources.Contains(t.Id)).ToArray();
        if(selected.Sum(t=>t.Text.Length)>160000)throw new Denied(413);
        foreach(var t in selected)UntrustedText.RequireSafe(t.Chapter,t.Text);
        if(input.Latest>0 && InspectionAt(id,issue,input.Latest) is {Findings:null,Failure:null} old &&
            old.Created.AddHours(1)>DateTimeOffset.UtcNow && InspectionCurrent(p,item,old,input.Digest))throw new Denied(409);
        var run=new InspectionRun(Guid.NewGuid(),checked(input.Latest+1),user.Id,item.Revision,DateTimeOffset.UtcNow,
            input.Digest,commit,input.Sources,selected.Select(t=>new InspectionReference(t.Id,t.Kind,t.Chapter,t.Revision)).ToArray(),
            Inspector(id)!,Agents(id).Revision,AiControl(id,item.Id).Revision,p.Revision);
        Save(path,new IssueCount(run.Number));
        Save($"{path}/{run.Number}",run);
        Log(id,user.Id,"inspection.request",issue,$"{run.Id} v{item.Revision}");
        return InspectionView(id,issue,user);
    }

    object InspectAssigned(ClientKey client,Guid issue,Guid request,JsonElement? answer=null)
    {
        var id=client.Project;
        var p=Require(id,client.Owner,"read");
        var item=GetIssue(id,issue);
        var path=InspectionPath(id,issue);
        var run=InspectionAt(id,issue,Count(path));
        if(run.Agent!=new IssueAgent(client.Owner,client.AgentName!))throw new Denied(403);
        var (texts,commit,block)=InspectionSources(p,item);
        if(block!=null || run.Id!=request || run.Findings!=null || run.Failure!=null ||
           run.Created.AddHours(1)<=DateTimeOffset.UtcNow || !InspectionCurrent(p,item,run,TextDigest(texts,commit)))
            throw new Denied(409);
        var sources=texts.Where(t=>run.Sources.Contains(t.Id)).ToArray();
        foreach(var t in sources)UntrustedText.RequireSafe(t.Chapter,t.Text);
        if(answer==null)return new {requestId=request,issue,sources};
        if(!answer.Value.TryGetProperty("findings",out var rows) || rows.ValueKind!=JsonValueKind.Array ||
            rows.GetArrayLength()>10)throw new Denied(400);
        if(answer.Value.TryGetProperty("failed",out var failure) && failure.ValueKind is not (JsonValueKind.True or JsonValueKind.False))throw new Denied(400);
        bool failed=failure.ValueKind==JsonValueKind.True;
        if(failed && rows.GetArrayLength()!=0)throw new Denied(400);
        var findings=new List<InspectionFinding>();
        bool Cited(string? key,string? quote)=>Filled(quote,400) &&
            sources.Any(t=>t.Id==key && t.Text.Contains(quote!,StringComparison.Ordinal));
        foreach(var row in rows.EnumerateArray())
        {
            InspectionFinding f;
            try{f=row.Deserialize<InspectionFinding>(JsonSerializerOptions.Web)??throw new Denied(400);}
            catch(JsonException){throw new Denied(400);}
            if(f.Category is not ("conflict" or "ambiguous" or "missing") || !Cited(f.Source,f.Quote) ||
                !Filled(f.Test,500) || !Filled(f.Question,500) || findings.Contains(f) ||
                (f.AnswerSource!=null || f.AnswerQuote!=null) &&
                (f.AnswerSource=="issue" || !Cited(f.AnswerSource,f.AnswerQuote)))throw new Denied(400);
            UntrustedText.RequireSafe(f.Test,f.Question);
            findings.Add(f);
        }
        Save($"{path}/{run.Number}",run with {Findings=failed?null:findings.ToArray(),Failure=failed?"分析失敗":null});
        Log(id,client.Owner,"inspection.answer",issue,$"{request} {client.Id} count={findings.Count} failed={failed}");
        return new {requestId=request,received=true};
    }

    public object DecideInspection(Guid id,Guid issue,Human user,InspectionVote vote)
    {
        var p=Require(id,user.Id,"write");
        var item=GetIssue(id,issue);
        var path=InspectionPath(id,issue);
        var run=InspectionAt(id,issue,Count(path));
        var (texts,commit,block)=InspectionSources(p,item);
        if(block!=null || run.Id!=vote.RequestId || !InspectionCurrent(p,item,run,TextDigest(texts,commit)) ||
            run.Findings==null || run.Choices?.GetValueOrDefault(vote.Index)?.Choice is "adopt" or "dismiss")throw new Denied(409);
        if(vote.Index<0 || vote.Index>=run.Findings.Length || vote.Choice is not ("adopt" or "dismiss" or "hold") ||
            !Filled(vote.Reason,500))throw new Denied(400);
        var choices=run.Choices??new();
        choices[vote.Index]=new(user.Id,vote.Choice,vote.Reason.Trim(),DateTimeOffset.UtcNow);
        Save($"{path}/{run.Number}",run with {Choices=choices});
        Log(id,user.Id,"inspection."+vote.Choice,issue,$"{run.Id} {vote.Index}");
        return InspectionView(id,issue,user);
    }
}
