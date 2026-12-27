using System.Text.Json;

record JournalHead(int Sequence,string Digest);
record JournalEvent(Guid Project,int Sequence,DateTimeOffset At,Guid? Actor,string Name,
    string Action,Guid Target,string Outcome,string Previous);
record JournalRow(JournalEvent Entry,string Digest);

sealed partial class Store
{
    JournalHead Head(Guid project)=>Load<JournalHead>($"journal/{project}")??new(0,"");
    static string Fingerprint(JournalEvent entry)=>Hash(JsonSerializer.SerializeToUtf8Bytes(entry,JsonSerializerOptions.Web));

    public void Log(Guid project,Guid? actor,string action,Guid target,string outcome="")
    {
        var head=Head(project);
        var name=actor is Guid id?Load<Project>($"project/{project}")?.Members.GetValueOrDefault(id)?.Name:null;
        var entry=new JournalEvent(project,checked(head.Sequence+1),DateTimeOffset.UtcNow,actor,
            name??(actor==null?"system":actor.ToString()!),action,target,outcome,head.Digest);
        var digest=Fingerprint(entry);
        Save($"journal/{project}/{entry.Sequence}",new JournalRow(entry,digest));
        Save($"journal/{project}",new JournalHead(entry.Sequence,digest));
    }

    public void Denial(Guid project,Human actor,string method,string route)
    {
        BeginAccess();
        if(Load<Project>($"project/{project}")?.Members.TryGetValue(actor.Id,out var grant)==true &&
            grant.Current && !grant.Pending)
            Log(project,actor.Id,"access.denied",project,method+" "+route);
        FinishAccess();
    }

    public object Journal(Guid project,Guid actor,int? before,bool export)
    {
        var p=Require(project,actor,"audit");
        var head=Head(project);
        if(before is <=0) throw new Denied(400);
        var end=before.HasValue?before.Value-1:head.Sequence;
        if(end<0 || end>head.Sequence) throw new Denied(400);
        List<JournalRow> rows;
        try
        {
            var verified=VerifiedJournal(project,head,end);
            rows=(export?verified:verified.Take(40)).ToList();
            if(export) VerifyInvoiceHistory(project,rows);
        }
        catch(JsonException) { throw new Denied(409); }
        var grants=Enumerable.Range(1,p.Revision).Select(n=>new {revision=n,
            record=Load<Audit>($"audit/{project}/{n}")??throw new Denied(409)}).Reverse().ToArray();
        if(export) Log(project,actor,"audit.export",project,$"through {head.Sequence}");
        return new {schema="demiglace.audit.v1",project,p.Name,generated=DateTimeOffset.UtcNow,
            head,rows,grants,next=end>rows.Count?(int?)(end-rows.Count+1):null};
    }

    IEnumerable<JournalRow> VerifiedJournal(Guid project,JournalHead head,int end,Guid? quote=null,bool simulationsOnly=false)
    {
        if(head.Sequence<0 || (head.Sequence==0 && head.Digest!="")) throw new Denied(409);
        JournalRow Read(int n)=>Load<JournalRow>($"journal/{project}/{n}")??throw new Denied(409);
        var expected=end==head.Sequence?head.Digest:Read(end+1).Entry.Previous;
        for(int n=end;n>0;n--)
        {
            var row=Read(n);
            if(row.Entry==null || row.Entry.Sequence!=n || row.Entry.Project!=project || row.Digest!=expected ||
                Fingerprint(row.Entry)!=expected || (n==1 && row.Entry.Previous!="")) throw new Denied(409);
            expected=row.Entry.Previous;
            if(simulationsOnly && row.Entry.Action!="cloud.simulate") continue;
            if(quote.HasValue && row.Entry.Target!=quote) continue;
            if(row.Entry.Action=="cloud.billing.compare") VerifyInvoiceEvent(row.Entry);
            yield return row;
            if(quote.HasValue && row.Entry.Action=="cloud.simulate") yield break;
        }
    }
}

static partial class AccessApi
{
    static void MapJournal(RouteGroupBuilder group)
    {
        group.MapGet("/{id:guid}/journal",(HttpContext c,Guid id,int? before)=>
            Results.Ok(Db(c).Journal(id,Actor(c).Id,before,false)));
        group.MapPost("/{id:guid}/journal/export",(HttpContext c,Guid id)=>
            Results.File(JsonSerializer.SerializeToUtf8Bytes(Db(c).Journal(id,Actor(c).Id,null,true),
                JsonSerializerOptions.Web),"application/json",$"audit-{id}.json"));
    }
}
