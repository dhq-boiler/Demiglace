using System.Text.Json;
using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record HandoffNote(int Revision,string? From,string? To,int? Previous,string? Achieved,string? Artifact,
    string? Version,string? Outcome,string? Test,string? Remaining,string? Next,string? Pending,
    int? Decision,string? Section);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record HandoffEdit(Guid RequestId,int DraftVersion,HandoffNote? Note);
record HandoffDraft(int Version,HandoffNote? Note,Guid RequestId,string Digest);
record HandoffSection(string Key,string Kind,int Revision,int Source,int Chapter,int Line,string Heading);
record HandoffRecord(int Number,Guid Actor,string Author,DateTimeOffset At,HandoffNote Note,
    HandoffSection? Document,string Digest);

sealed partial class Store
{
    static string HandoffsKey(Guid p,Guid issue)=>$"handoffs/{p}/{issue}";
    static string MyHandoff(string path,Guid actor)=>$"{path}/draft/{actor}";
    HandoffRecord HandoffAt(string path,int n)=>n>0 ? Load<HandoffRecord>($"{path}/{n}")??throw new Denied(404)
        :throw new Denied(400);

    static void ValidateNote(HandoffNote n,bool final)
    {
        if(n.Revision<=0 || n.Previous<=0 || n.Decision<=0 || n.Section?.Length>128 ||
           n.From?.Length>161 || n.To?.Length>161 || n.From!=null && n.From==n.To ||
           n.Outcome is not (null or "pass" or "fail" or "untested") || final && n.Outcome==null)throw new Denied(400);
        void Field(string? text,int size,bool required=true)
        {
            if(final && required && !Filled(text,size) || text?.Length>size)throw new Denied(400);
            CheckPostText(text);
            if(UntrustedText.Inspect("handoff",text).Any(a=>a.Blocked))throw new Denied(422);
        }
        Field(n.Achieved,1500);
        Field(n.Artifact,180);
        Field(n.Version,120);
        Field(n.Test,1500);
        Field(n.Remaining,1500);
        Field(n.Next,1000);
        Field(n.Pending,1000,false);
    }

    static string[] HandoffLines(string body)=>body.ReplaceLineEndings("\n").Split('\n');
    static IEnumerable<(int Line,string Heading)> HandoffHeadings(string body)
    {
        var lines=HandoffLines(body);
        char fence='\0';
        int width=0;
        for(int i=0;i<lines.Length;i++)
        {
            var text=lines[i].Trim();
            if(text.Length==0)continue;
            int start=text.TakeWhile(c=>c==text[0]).Count();
            if(text[0] is '~' or '\x60' && start>=3)
            {
                if(fence=='\0'){fence=text[0];width=start;}
                else if(fence==text[0] && start>=width && start==text.Length)fence='\0';
                continue;
            }
            if(fence!='\0'||text[0]!='#'||start>6||start>=text.Length||!char.IsWhiteSpace(text[start]))continue;
            var name=text[start..].Trim();
            if(name.Length>0)yield return (i+1,name.Length>200?name[..199]+"…":name);
        }
    }

    string[] HandoffChapters(Guid p,DocumentVersion v) => v.Kind=="charter" ? [Charter(p,v.Source).Principles] :
        v.Git?ChaptersAt(p,v.Source,v.Kind).Select(c=>c.Body).ToArray():[SourceAt(p,v.Source,v.Kind)];

    IEnumerable<HandoffSection> HandoffSections(Guid p)
    {
        var charter=Count(CharterKey(p));
        foreach(var v in DocumentIndex(p).Current.Prepend(new DocumentVersion("charter",charter,charter)))
        {
            if(v.Revision<1)continue;
            var books=HandoffChapters(p,v);
            for(int chapter=0;chapter<books.Length;chapter++)
            {
                HandoffSection Section(int line,string heading)=>new($"{v.Kind}.{v.Revision}.{chapter+1}.{line}",
                    v.Kind,v.Revision,v.Source,chapter+1,line,heading);
                yield return Section(0,"");
                foreach(var (line,heading) in HandoffHeadings(books[chapter]))yield return Section(line,heading);
            }
        }
    }

    string HandoffDecisionState(Guid project,int n)
    {
        var key=$"{RecordsKey(project)}/{n}";
        return Count(key+"/next")>0?"superseded":Load<DecisionReceipt>(key+"/confirmation")==null?"unconfirmed":"confirmed";
    }

    object HandoffView(Guid project,Guid issue,HandoffRecord entry)
    {
        var n=entry.Note;
        var choice=n.Decision is int i?SnapshotAt(project,i):null;
        var document=entry.Document;
        return new {entry.Number,entry.Author,entry.At,entry.Note,entry.Digest,document,
            currentDocument=document==null || GuestSource(project,document.Kind).Revision==document.Revision,
            decision=choice?.Issue==issue?new {choice.Number,choice.Data.Title,choice.Data.Category,
                status=HandoffDecisionState(project,choice.Number)}:null};
    }

    public object Handoffs(Guid p,Guid id,Human actor,int? before,int? number)
    {
        var member=Require(p,actor.Id,"read").Members[actor.Id];
        var item=GetIssue(p,id);
        var path=HandoffsKey(p,id);
        int count=Count(path),end=before.HasValue?before.Value-1:count;
        if(before is <=0 || end>count || number!=null && before!=null)throw new Denied(400);
        bool write=member.Allows("write");
        var rows=new List<object>();
        if(number!=null)rows.Add(HandoffView(p,id,HandoffAt(path,number.Value)));
        else for(int i=Math.Max(1,end-19);i<=end;i++)rows.Add(HandoffView(p,id,HandoffAt(path,i)));
        return new {items=rows,total=count,next=number==null&&end>20?(int?)(end-19):null,write,item.Revision,
            threads=ReadLinkedMinutes(p,id)?.Ids??[],draft=write?Load<HandoffDraft>(MyHandoff(path,actor.Id)):null};
    }

    public object HandoffOptions(Guid p,Guid id,Human actor,int? after,string? filter)
    {
        Require(p,actor.Id,"write");
        GetIssue(p,id);
        if(after is <0 || filter?.Length>120)throw new Denied(400);
        var query=filter?.Trim()??"";
        var sections=HandoffSections(p).Where(s=>query.Length==0 || s.Heading.Contains(query,StringComparison.OrdinalIgnoreCase)
            || s.Kind.Contains(query,StringComparison.OrdinalIgnoreCase)).Skip(after??0).Take(81).ToArray();
        return new {items=sections.Take(80).ToArray(),next=sections.Length>80?(int?)((after??0)+80):null};
    }

    public object SaveHandoff(Guid p,Guid id,Human actor,HandoffEdit edit,bool final)
    {
        var grant=Require(p,actor.Id,"write").Members[actor.Id];
        var item=GetIssue(p,id);
        if(edit.RequestId==Guid.Empty || edit.DraftVersion<0)throw new Denied(400);
        var path=HandoffsKey(p,id);
        var draftKey=MyHandoff(path,actor.Id);
        var draft=Load<HandoffDraft>(draftKey);
        var version=draft?.Version??0;
        var retry=$"{path}/request/{edit.RequestId}";
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(new {p,id,author=actor.Id,edit,final}));
        if(final && Count(retry) is >0 and var saved)
        {
            var previous=HandoffAt(path,saved);
            if(previous.Digest!=digest)throw new Denied(409);
            return new {previous.Number,previous.Digest};
        }
        if(!final && draft?.RequestId==edit.RequestId)
        {
            if(draft.Digest!=digest)throw new Denied(409);
            return new {draft.Version};
        }
        if(edit.DraftVersion!=version)throw new Denied(409);
        var n=edit.Note;
        if(n!=null)
        {
            ValidateNote(n,final);
            if(item.Revision!=n.Revision)throw new Denied(409);
            var linked=ReadLinkedMinutes(p,id)?.Ids;
            if(n.From!=null && linked?.Contains(n.From)!=true || n.To!=null && linked?.Contains(n.To)!=true)
                throw new Denied(409);
            if(n.Previous is int prev && HandoffAt(path,prev).Note.To is string to && n.From!=to)
                throw new Denied(409);
            if(n.Decision is int decision && SnapshotAt(p,decision).Issue!=id)throw new Denied(404);
        }
        var section=n?.Section==null?null:HandoffSections(p).FirstOrDefault(s=>s.Key==n.Section)??throw new Denied(409);
        var nextVersion=checked(version+1);
        if(!final)
        {
            Save(draftKey,new HandoffDraft(nextVersion,n,edit.RequestId,digest));
            return new {version=nextVersion};
        }
        if(n==null)throw new Denied(400);
        var number=checked(Count(path)+1);
        var row=new HandoffRecord(number,actor.Id,grant.Caption(),DateTimeOffset.UtcNow,n,section,digest);
        Save($"{path}/{number}",row);
        Save(path,new IssueCount(number));
        Save(retry,new IssueCount(number));
        Save(draftKey,new HandoffDraft(nextVersion,null,Guid.Empty,""));
        Log(p,actor.Id,"handoff.record",id,$"number={number} revision={item.Revision} digest={digest}");
        return new {number,digest};
    }

    void AppendHandoffs(Guid p,Guid issue,List<TimelineEvent> rows)
    {
        var key=HandoffsKey(p,issue);
        var total=Count(key);
        for(int i=1;i<=total;i++)
        {
            var entry=HandoffAt(key,i);
            rows.Add(new(entry.At,"handoff",entry.Author,entry.Note.Artifact!,Handoff:i));
        }
    }
}

static partial class AccessApi
{
    static void MapHandoffs(RouteGroupBuilder issues)
    {
        var routes=issues.MapGroup("/{issue:guid}/handoffs");
        routes.MapGet("/",(HttpContext c,Guid id,Guid issue,int? before,int? number)=>
            Results.Ok(Db(c).Handoffs(id,issue,Actor(c),before,number)));
        routes.MapGet("/sections",(HttpContext c,Guid id,Guid issue,int? after,string? filter)=>
            Results.Ok(Db(c).HandoffOptions(id,issue,Actor(c),after,filter)));
        routes.MapPut("/draft",(HttpContext c,Guid id,Guid issue,HandoffEdit input)=>
            Results.Ok(Db(c).SaveHandoff(id,issue,Actor(c),input,false)));
        routes.MapPost("/",(HttpContext c,Guid id,Guid issue,HandoffEdit input)=>
            Results.Ok(Db(c).SaveHandoff(id,issue,Actor(c),input,true)));
    }
}
