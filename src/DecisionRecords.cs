using System.Text.Json;
using System.Text.Json.Serialization;

record DecisionBook(string Kind,int Revision);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record DecisionCapture(Guid RequestId,int Revision,string Category,string Title,string Context,string? Question,
    string[] Options,string Answer,string Summary,string Consequences,string Proposer,Guid Decider,string Source,
    string SourceId,string RecordedBy,DateTimeOffset? DecidedAt,Guid[] Related,DecisionBook[] Documents,
    string[] Commits,string[] Tests,int? Supersedes=null,string? Thread=null);
record DecisionSnapshot(int Number,Guid Issue,int IssueNumber,Guid Recorder,string RecorderName,string DeciderName,
    DateTimeOffset RecordedAt,DecisionCapture Data,int[] RelatedNumbers,string Digest);
record DecisionReceipt(DateTimeOffset At,Guid Actor,string Name);
record DecisionPointer(int Number,string Title,string Summary,string Category);

sealed partial class Store
{
    static string RecordsKey(Guid project)=>$"decision-records/{project}";
    static string ByTicket(Guid project,Guid issue)=>$"{RecordsKey(project)}/issue/{issue}";

    DecisionSnapshot SnapshotAt(Guid project,int n)=>
        Load<DecisionSnapshot>($"{RecordsKey(project)}/{n}")??throw new Denied(404);

    static void CheckCapture(DecisionCapture d)
    {
        if(d.RequestId==Guid.Empty || d.Category is not ("architecture" or "requirements" or "ux" or
            "security" or "release" or "cost" or "delegation" or "deferred") ||
            !Filled(d.Title,160) || !Filled(d.Context,2000) || d.Question?.Length>3000 ||
            d.Options is not {Length:<=12} || d.Options.Any(x=>!Filled(x,500)) ||
            !Filled(d.Answer,4000) || !Filled(d.Summary,2000) || !Filled(d.Consequences,2000) ||
            !Filled(d.Proposer,120) || !Filled(d.RecordedBy,120) || !Filled(d.SourceId,500) ||
            d.Source is not ("chat" or "manual" or "t3") || d.Supersedes is <=0 ||
            (d.Source=="t3"? !Filled(d.Thread,180):d.Thread!=null) ||
            d.DecidedAt>DateTimeOffset.UtcNow || d.Related is not {Length:<=16} ||
            d.Related.Distinct().Count()!=d.Related.Length || d.Documents is not {Length:<=4} ||
            d.Documents.Any(x=>x==null||x.Revision<1) || d.Documents.DistinctBy(x=>x.Kind).Count()!=d.Documents.Length ||
            d.Commits is not {Length:<=16} || d.Commits.Any(x=>x is not {Length:40 or 64}||!x.All(char.IsAsciiHexDigit)) ||
            d.Tests is not {Length:<=16} || d.Tests.Any(x=>!Filled(x,240)))throw new Denied(400);
        string?[] parts=[d.Title,d.Context,d.Question,..d.Options,d.Answer,d.Summary,d.Consequences,
            d.Proposer,d.SourceId,d.RecordedBy,..d.Tests];
        foreach(var text in parts)
        {
            CheckPostText(text);
            if(UntrustedText.Inspect("record",text).Any(alert=>alert.Blocked))throw new Denied(422);
        }
    }

    public object CaptureDecision(Guid project,Guid issue,Human actor,DecisionCapture input)
    {
        var p=Require(project,actor.Id,"write");
        var item=GetIssue(project,issue);
        var root=RecordsKey(project);
        var retry=$"{root}/request/{input.RequestId}";
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(new {project,issue,actor.Id,input}));
        if(Count(retry) is >0 and var prior)
        {
            var saved=SnapshotAt(project,prior);
            if(saved.Digest!=digest)throw new Denied(409);
            return new {saved.Number,saved.Digest};
        }
        CheckCapture(input);
        if(item.Revision!=input.Revision)throw new Denied(409);
        if(!DocumentReviewer(p,input.Decider,"read"))throw new Denied(404);
        if(input.Related.Contains(issue))throw new Denied(400);
        var related=input.Related.Select(id=>GetIssue(project,id).Number).ToArray();
        var current=DocumentIndex(project).Current;
        foreach(var doc in input.Documents)
        {
            var last=doc.Kind=="charter"?Count(CharterKey(project)):current.SingleOrDefault(b=>b.Kind==doc.Kind)?.Revision;
            if(last==null || doc.Revision>last)throw new Denied(404);
        }
        if(input.Supersedes is int old)
        {
            var earlier=SnapshotAt(project,old);
            if(earlier.Issue!=issue || Count($"{root}/{old}/next")!=0)throw new Denied(409);
            if(actor.Id!=earlier.Recorder && actor.Id!=earlier.Data.Decider &&
                !p.Members[actor.Id].Allows("manage"))throw new Denied(403);
        }
        var number=checked(Count(root)+1);
        if(input.Thread is string thread)
        {
            if(!thread.StartsWith("t3-v2.",StringComparison.Ordinal) ||
                ReadLinkedMinutes(project,issue)?.Ids.Contains(thread)!=true)throw new Denied(409);
            var source=$"{root}/source/"+Hash(JsonSerializer.SerializeToUtf8Bytes(new {thread,input.SourceId}));
            if(Count(source)!=0)throw new Denied(409);
            Save(source,new IssueCount(number));
        }
        var record=new DecisionSnapshot(number,issue,item.Number,actor.Id,p.Members[actor.Id].Caption(),
            p.Members[input.Decider].Caption(),DateTimeOffset.UtcNow,input,related,digest);
        Save($"{root}/{number}",record);
        Save(root,new IssueCount(number));
        Save(retry,new IssueCount(number));
        if(input.Supersedes is int previous)Save($"{root}/{previous}/next",new IssueCount(number));
        foreach(var ticket in input.Related.Prepend(issue))
        {
            var path=ByTicket(project,ticket);
            var index=checked(Count(path)+1);
            Save($"{path}/{index}",new IssueCount(number));
            Save(path,new IssueCount(index));
        }
        Log(project,actor.Id,"decision.record",issue,$"record={number} digest={digest}");
        return new {number,digest};
    }

    public void ConfirmDecisionRecord(Guid project,Human actor,int number)
    {
        var p=Require(project,actor.Id,"read");
        var row=SnapshotAt(project,number);
        if(actor.Id!=row.Data.Decider)throw new Denied(403);
        var key=$"{RecordsKey(project)}/{number}";
        if(Count(key+"/next")!=0 || Load<DecisionReceipt>(key+"/confirmation")!=null)throw new Denied(409);
        Save(key+"/confirmation",new DecisionReceipt(DateTimeOffset.UtcNow,actor.Id,p.Members[actor.Id].Caption()));
        Log(project,actor.Id,"decision.confirm",row.Issue,$"record={number} digest={row.Digest}");
    }

    public object ReadDecisionRecords(Guid project,Human actor,Guid? issue,int? before,int? number)
    {
        var p=Require(project,actor.Id,"read");
        var root=RecordsKey(project);
        var path=issue is Guid id?ByTicket(project,id):root;
        int total=Count(path),end=(before-1)??total;
        if(before is <=0 || end>total || number is <=0 || (number!=null&&(before!=null||issue!=null)))
            throw new Denied(400);
        var items=new List<object>();
        for(int i=number??end;i>0&&items.Count<20;i--)
        {
            var row=SnapshotAt(project,issue==null?i:Count($"{path}/{i}"));
            var key=$"{root}/{row.Number}";
            var receipt=Load<DecisionReceipt>(key+"/confirmation");
            var next=Count(key+"/next");
            var grant=p.Members[actor.Id];
            items.Add(new {row.Number,row.Issue,row.IssueNumber,row.Recorder,row.RecorderName,row.DeciderName,
                row.RecordedAt,row.Data,row.RelatedNumbers,row.Digest,confirmedAt=receipt?.At,confirmedBy=receipt?.Name,
                supersededBy=next>0?(int?)next:null,canConfirm=receipt==null&&next==0&&row.Data.Decider==actor.Id,
                canCorrect=next==0&&grant.Allows("write")&&(actor.Id==row.Recorder||actor.Id==row.Data.Decider||grant.Allows("manage"))});
            if(number!=null)break;
        }
        return new {items,total,next=number==null&&end>items.Count?(int?)(end-items.Count+1):null};
    }

    // Ordinary comments also feed publication, exports and review checks. Only member timelines get these pointers.
    void AppendDecisionRecords(Guid project,Guid issue,List<TimelineEvent> rows)
    {
        var path=ByTicket(project,issue);
        int count=Count(path);
        for(int i=1;i<=count;i++)
        {
            var row=SnapshotAt(project,Count($"{path}/{i}"));
            var pointer=new DecisionPointer(row.Number,row.Data.Title,row.Data.Summary,row.Data.Category);
            rows.Add(new(row.RecordedAt,"decisionRecord",row.RecorderName,row.Data.Title,Record:pointer));
            if(Load<DecisionReceipt>($"{RecordsKey(project)}/{row.Number}/confirmation") is {} receipt)
                rows.Add(new(receipt.At,"decisionConfirmation",receipt.Name,row.Data.Title,Record:pointer));
        }
    }
}

static partial class AccessApi
{
    static void MapDecisionRecords(RouteGroupBuilder group)
    {
        group.MapGet("/{id:guid}/decision-records",(HttpContext c,Guid id,Guid? issue,int? before,int? number)=>
            Results.Ok(Db(c).ReadDecisionRecords(id,Actor(c),issue,before,number)));
        group.MapPost("/{id:guid}/issues/{issue:guid}/decision-records",(HttpContext c,Guid id,Guid issue,DecisionCapture input)=>
            Results.Ok(Db(c).CaptureDecision(id,issue,Actor(c),input)));
        group.MapPost("/{id:guid}/decision-records/{number:int}/confirm",(HttpContext c,Guid id,int number)=>{
            if(!c.Request.Headers.Authorization.ToString().StartsWith("Session ",StringComparison.Ordinal))throw new Denied(403);
            Db(c).ConfirmDecisionRecord(id,Actor(c),number);
            return Results.NoContent();
        });
    }
}
