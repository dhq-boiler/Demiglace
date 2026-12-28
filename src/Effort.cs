record EffortEdit(int Number,int Revision,string Phase,DateTimeOffset Start,int Minutes,string Reason,
    string[] Events,string? Improve=null,string? Next=null);
record EffortEntry(Guid Issue,Guid Actor,EffortEdit Data);
record EffortSpan(Guid Issue,Guid Actor,string Phase,DateTimeOffset Start,DateTimeOffset End,string[] Events);

sealed partial class Store
{
    static readonly string[] EffortPhases=["research","setup","review","rework","handover","ai","waiting"];
    static string EffortPath(Guid id)=>$"effort/{id}";
    EffortEntry EffortAt(Guid id,int n)=>Load<EffortEntry>($"{EffortPath(id)}/{n}")??throw new Denied(404);

    static double Covered(IEnumerable<EffortSpan> spans)
    {
        double total=0;
        var end=DateTimeOffset.MinValue;
        foreach(var s in spans.OrderBy(x=>x.Start))
        {
            if(s.End<=end)continue;
            total+=(s.End-(s.Start>end?s.Start:end)).TotalMinutes;
            end=s.End;
        }
        return total;
    }
    static bool HumanEffort(EffortSpan row)=>row.Phase is not ("ai" or "waiting");
    static double MinutesFor(IEnumerable<EffortSpan> rows)=>rows.GroupBy(r=>r.Actor).Sum(g=>Covered(g));
    static object EffortTotals(EffortSpan[] spans)
    {
        double? Total(Func<EffortSpan,bool> filter,bool human=false){
            var rows=spans.Where(filter).ToArray();
            return rows.Length==0?null:human?MinutesFor(rows):Covered(rows);
        }
        return new {human=Total(HumanEffort,true),ai=Total(s=>s.Phase=="ai"),waiting=Total(s=>s.Phase=="waiting"),elapsed=Total(_=>true)};
    }

    object EffortReport(Guid id,EffortSpan[] rows,DateTimeOffset? from,DateTimeOffset? until,string? type)
    {
        var cohort=new HashSet<Guid>();
        int count=Count($"count/{id}");
        for(int page=0;page*PageSize<count;page++)
            foreach(var item in Load<List<IssueRef>>($"refs/{id}/{page}")??[])
                if(type==null||item.Type==type)cohort.Add(item.Id);
        var spans=rows.Where(s=>cohort.Contains(s.Issue)).ToArray();
        var phases=EffortPhases.Select(phase=>{
            var values=spans.Where(s=>s.Phase==phase).GroupBy(s=>s.Issue)
                .Select(g=>HumanEffort(g.First())?MinutesFor(g):Covered(g)).Order().ToArray();
            int n=values.Length;
            double? median=n==0?null:(values[(n-1)/2]+values[n/2])/2;
            return new {phase,median,samples=n,missing=cohort.Count-n};
        }).ToArray();
        int Events(string kind)=>spans.Where(s=>s.Events.Contains(kind)).Select(s=>s.Issue).Distinct().Count();
        return new {from,until,type,phases,issues=cohort.Count,missing=cohort.Count-spans.Select(s=>s.Issue).Distinct().Count(),
            totals=EffortTotals(spans),returned=Events("returned"),recurrence=Events("recurrence"),falsePass=Events("falsePass")};
    }

    public object EffortView(Guid id,Guid issue,Human user,DateTimeOffset? from=null,DateTimeOffset? until=null,string? type=null)
    {
        var p=Require(id,user.Id,"read");
        GetIssue(id,issue);
        bool manage=p.Members[user.Id].Allows("manage");
        if(type is not (null or "feature" or "improvement" or "task" or "bug") || from>=until)throw new Denied(400);
        if(!manage && (from!=null||until!=null||type!=null))throw new Denied(403);
        var mine=new List<EffortEdit>();
        var rows=new List<EffortSpan>();
        int n=Count(EffortPath(id));
        for(int i=1;i<=n;i++)
        {
            var e=EffortAt(id,i);
            if(!manage && e.Issue!=issue)continue;
            var entry=e.Data;
            if(e.Issue==issue && e.Actor==user.Id)mine.Add(entry);
            var start=entry.Start;
            var end=start.AddMinutes(entry.Minutes);
            if(start>=until || end<from || end==from && entry.Minutes!=0)continue;
            rows.Add(new(e.Issue,e.Actor,entry.Phase,start<from?from.Value:start,end>until?until.Value:end,entry.Events));
        }
        var spans=rows.ToArray();
        return new {mine=mine.OrderBy(x=>x.Start),write=p.Members[user.Id].Allows("write"),
            totals=EffortTotals(spans.Where(s=>s.Issue==issue).ToArray()),
            report=manage?EffortReport(id,spans,from,until,type):null};
    }

    public object WriteEffort(Guid id,Guid issue,Human user,EffortEdit input)
    {
        Require(id,user.Id,"write");
        GetIssue(id,issue);
        if(!EffortPhases.Contains(input.Phase)||input.Minutes is <0 or >1440 || !Filled(input.Reason,500)||
            input.Start<DateTimeOffset.UnixEpoch || input.Start>DateTimeOffset.UtcNow ||
            input.Start.Ticks%TimeSpan.TicksPerMinute!=0 || input.Start.AddMinutes(input.Minutes)>DateTimeOffset.UtcNow ||
            input.Improve?.Length>300||input.Next?.Length>300||input.Events is not {Length:<=3} ||
            input.Events.Distinct().Count()!=input.Events.Length ||
            input.Events.Any(e=>e is not ("returned" or "recurrence" or "falsePass")))throw new Denied(400);
        var path=EffortPath(id);
        int n=input.Number;
        if(n!=0){
            var old=EffortAt(id,n);
            if(old.Issue!=issue||old.Actor!=user.Id)throw new Denied(404);
            if(input.Revision!=old.Data.Revision)throw new Denied(409);
        }else{
            if(input.Revision!=0)throw new Denied(409);
            n=checked(Count(path)+1);
        }
        var data=input with {Number=n,Revision=checked(input.Revision+1),Start=input.Start.ToUniversalTime()};
        Save($"{path}/{n}",new EffortEntry(issue,user.Id,data));
        if(input.Number==0)Save(path,new IssueCount(n));
        Log(id,user.Id,"effort.record",issue,$"{n} v{data.Revision}");
        return EffortView(id,issue,user);
    }
}
