using System.Text.Json;
using System.Text.Json.Serialization;

record StartingDecision(int Number,string Category,string Status,string? Summary,int? Replacement);
record StartingSection(string Kind,int Revision,int Chapter,int Line,string? Heading,bool Current,string? Excerpt,bool Partial,int Source,int TargetChapter,int HeadingNumber);
record StartingResult(int Number,int IssueVersion,int? Previous,string Artifact,string Version,string Achieved,
    string Outcome,string? Test,string Remaining,string Next,string? Pending,int? Decision,StartingSection? Document,
    bool Older,bool Conflict);
record StartingBrief(int Number,int Revision,string State,string[] Conditions,StartingResult[] Handoffs,
    StartingDecision[] Decisions,string[] Gaps);
record StartingShare(int Version,Guid Actor,Guid Term,string? Digest,DateTimeOffset Until,
    DateTimeOffset? ClaimedAt=null,string? Recipient=null);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record StartingEdit(int Version,string? Digest,bool Confirmed);

sealed partial class Store
{
    static string StartingPath(Guid project,Guid issue)=>$"starting-share/{project}/{issue}";
    StartingShare StartingPermission(Guid p,Guid id)=>Load<StartingShare>(StartingPath(p,id))??
        new(0,Guid.Empty,Guid.Empty,null,DateTimeOffset.MinValue);

    StartingSection StartingText(Guid p,HandoffSection s)
    {
        var doc=GuestSource(p,s.Kind);
        StartingSection missing=new(s.Kind,s.Revision,s.Chapter,s.Line,null,false,null,false,s.Source,0,0);
        if(doc.Revision!=s.Revision || doc.Source!=s.Source)return missing;
        var book=HandoffChapters(p,doc).ElementAtOrDefault(s.Chapter-1);
        if(book==null)return missing;
        var lines=HandoffLines(book);
        var index=s.Line==0?0:s.Line-1;
        if(index>=lines.Length)return missing;
        var headings=HandoffHeadings(book).ToArray();
        var end=headings.FirstOrDefault(h=>h.Line>index+1).Line;
        var section=string.Join('\n',lines[index..(end==0?lines.Length:end-1)]).Trim();
        bool partial=section.Length>600;
        if(partial)section=section[..(char.IsHighSurrogate(section[599])?599:600)];
        return new(s.Kind,s.Revision,s.Chapter,s.Line,s.Heading,true,section,partial,doc.Source,doc.Git?s.Chapter:0,
            headings.Count(h=>h.Line<=s.Line));
    }

    StartingBrief StartBrief(Guid p,Issue item)
    {
        var id=item.Id;
        var gaps=new HashSet<string>();
        var conditions=(item.Fields.Body??"").Split('\n').Select(x=>x.Trim())
            .Where(x=>x.StartsWith("- [ ] ")||x.StartsWith("- [x] ",StringComparison.OrdinalIgnoreCase))
            .Select(x=>x[6..].Trim()).Where(x=>x.Length!=0).Take(25).ToList();
        if(conditions.Count==0&&!string.IsNullOrWhiteSpace(item.Fields.Expected))conditions.Add(item.Fields.Expected);
        if(conditions.Count==0)gaps.Add("criteria");
        if(conditions.Count>24 || conditions.Any(x=>x.Length>600))gaps.Add("moreCriteria");
        var path=HandoffsKey(p,id);
        var total=Count(path);
        if(total==0)gaps.Add("handoff");
        if(total>4)gaps.Add("moreHandoffs");
        var input=Enumerable.Range(Math.Max(1,total-3),Math.Min(4,total)).Select(i=>HandoffAt(path,i)).ToArray();
        var history=new List<StartingResult>();
        var decisions=new SortedDictionary<int,StartingDecision>();
        var versions=new Dictionary<string,string>(StringComparer.Ordinal);
        foreach(var r in input)versions[r.Note.Artifact!]=r.Note.Version!;
        void DecisionAt(int number)
        {
            if(decisions.ContainsKey(number))return;
            var d=SnapshotAt(p,number);
            // A related issue does not grant permission to export the other issue's decisions.
            if(d.Issue!=id)return;
            var state=HandoffDecisionState(p,number);
            int next=Count($"{RecordsKey(p)}/{number}/next");
            decisions[number]=new(number,d.Data.Category,state,state=="confirmed"?d.Data.Summary:null,next>0?next:null);
        }
        foreach(var r in input)
        {
            var n=r.Note;
            if(n.Decision is int choice)DecisionAt(choice);
            var doc=r.Document==null?null:StartingText(p,r.Document);
            bool older=n.Version!=versions[n.Artifact!];
            bool conflict=!older&&input.Any(x=>x.Note.Artifact==n.Artifact&&x.Note.Version==n.Version &&
                (n.Outcome,x.Note.Outcome) is ("pass","fail") or ("fail","pass"));
            if(conflict)gaps.Add("conflict");
            if(older)gaps.Add("oldTest");
            if(!older&&n.Pending!=null)gaps.Add("pending");
            if(doc?.Current==false)gaps.Add("oldDocument");
            if(doc?.Partial==true)gaps.Add("excerpt");
            if(n.Outcome=="fail"&&!older)gaps.Add("failed");
            if(!older&&n.Revision!=item.Revision)gaps.Add("issueChanged");
            history.Add(new(r.Number,n.Revision,n.Previous,n.Artifact!,n.Version!,n.Achieved!,n.Outcome!,
                older?null:n.Test,n.Remaining!,n.Next!,n.Pending,n.Decision,doc,older,conflict));
        }
        if(input.GroupBy(x=>x.Note.Previous).Any(g=>g.Key!=null && g.Count()>1))gaps.Add("branches");
        if(!history.Any(h=>h.Document?.Current==true))gaps.Add("document");
        if(!history.Any(h=>!h.Older&&h.Outcome is ("pass" or "fail")))gaps.Add("tests");
        var index=ByTicket(p,id);
        int count=Count(index);
        for(int i=count;i>Math.Max(count-8,0);i--)DecisionAt(Count($"{index}/{i}"));
        foreach(var replacement in decisions.Values.Where(d=>d.Replacement!=null).Select(d=>d.Replacement!.Value).ToArray())
            DecisionAt(replacement);
        if(count>8)gaps.Add("moreDecisions");
        if(decisions.Values.Any(d=>d.Status=="superseded"))gaps.Add("corrected");
        if(decisions.Values.Any(d=>d.Status=="unconfirmed"))gaps.Add("unconfirmed");
        if(!decisions.Values.Any(d=>d.Status=="confirmed"))gaps.Add("decision");
        return new(item.Number,item.Revision,item.State,conditions.Take(24).Where(x=>x.Length<=600).ToArray(),
            history.ToArray(),decisions.Values.ToArray(),gaps.Order(StringComparer.Ordinal).ToArray());
    }

    static bool SafeStart(StartingBrief b,Issue item)
    {
        var parts=new List<string>{item.Fields.Title,item.Fields.Body??"",item.Fields.Expected??""};
        foreach(var h in b.Handoffs)
            parts.AddRange([h.Artifact,h.Version,h.Achieved,h.Test??"",h.Remaining,h.Next,h.Pending??"",
                h.Document?.Heading??"",h.Document?.Excerpt??""]);
        foreach(var d in b.Decisions)if(d.Summary!=null)parts.Add(d.Summary);
        return SafeAutomaticText(parts.Where(x=>x.Length>0).ToArray());
    }

    string StartingDigest(Project p,Issue i,AssignmentJob j,StartingBrief b)=>Hash(JsonSerializer.SerializeToUtf8Bytes(
        new {project=p.Id,issue=i.Id,assignment=j.Id,j.Target,j.Stamp,rule=AiPolicy(p.Id).Revision,source=GuestInput(i),brief=b}));

    bool StartingValid(Project p,StartingShare share,string? digest)=>
        digest!=null && share.Digest==digest && share.Until>DateTimeOffset.UtcNow &&
        IsGuestOwner(p,share.Actor) && share.Term==TermFor(p.Id,share.Actor,"access-owner");

    public object WorkContext(Guid project,Guid id,Human actor,StartingEdit? edit)
    {
        var p=Require(project,actor.Id,"read");
        var item=GetIssue(project,id);
        var brief=StartBrief(project,item);
        var share=StartingPermission(project,id);
        var owner=IsGuestOwner(p,actor.Id);
        var job=JobFor(project,id);
        var canSend=job is {State:"queued" or "approved"} && DispatchBlock(p,item,job)==null &&
            DocumentReviewer(p,job.Target.Owner,"read") && SafeStart(brief,item);
        var digest=canSend?StartingDigest(p,item,job!,brief):null;
        if(edit!=null)
        {
            if(!owner)throw new Denied(403);
            if(edit.Version!=share.Version || !edit.Confirmed || edit.Digest!=null && edit.Digest!=digest)
                throw new Denied(409);
            share=new(checked(share.Version+1),actor.Id,TermFor(project,actor.Id,"access-owner"),
                edit.Digest,edit.Digest==null?DateTimeOffset.MinValue:DateTimeOffset.UtcNow.AddHours(8));
            Save(StartingPath(project,id),share);
            Log(project,actor.Id,edit.Digest==null?"context.revoke":"context.authorize",id,
                $"v{share.Version} issue v{item.Revision} {edit.Digest}");
        }
        return new {brief,item.Fields.Title,item.Fields.Body,item.Fields.Expected,item.Fields.RemainingHours,
            share=owner?new {share.Version,share.Until,share.ClaimedAt,share.Recipient,
                allowed=share.ClaimedAt==null && StartingValid(p,share,digest),digest,
                assigned=job?.Target.Name,canRevoke=share.Digest!=null}:null};
    }

    (StartingBrief? Data,string? Pin) AssignmentBrief(Project p,Issue item,AssignmentJob job,bool claim=false)
    {
        var share=StartingPermission(p.Id,item.Id);
        if(share.Digest==null || !DocumentReviewer(p,job.Target.Owner,"read") ||
            !IssueTransferAllowed(p.Id,item) || AiControl(p.Id,item.Id).Stopped)return (null,null);
        var brief=StartBrief(p.Id,item);
        var digest=StartingDigest(p,item,job,brief);
        if(!StartingValid(p,share,digest) || !SafeStart(brief,item))return (null,null);
        if(claim)
        {
            // Retain the digest so that a later report can still be checked after one delivery.
            if(share.ClaimedAt!=null)return (null,null);
            var receipt=share with {ClaimedAt=DateTimeOffset.UtcNow,Recipient=job.Target.Name};
            Save(StartingPath(p.Id,item.Id),receipt);
            Log(p.Id,job.Target.Owner,"context.claimed",item.Id,$"v{share.Version} issue v{item.Revision} {job.Target.Name}");
        }
        return (brief,digest);
    }
}

static partial class AccessApi
{
    static void MapWorkContext(RouteGroupBuilder issues)
    {
        var root=issues.MapGroup("/{issue:guid}/work-context");
        root.MapGet("/",(HttpContext c,Guid id,Guid issue)=>Results.Ok(Db(c).WorkContext(id,issue,Actor(c),null)));
        root.MapPost("/",(HttpContext c,Guid id,Guid issue,StartingEdit edit)=>{
            if(!c.Request.Headers.Authorization.ToString().StartsWith("Session ",StringComparison.Ordinal))throw new Denied(403);
            return Results.Ok(Db(c).WorkContext(id,issue,Actor(c),edit));
        });
    }
}
