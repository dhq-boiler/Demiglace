using System.Text.Json;
using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record ServiceElement(string Name,string Version);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record ServiceSettings(string Service,string Environment,string Team,string Version,ServiceElement[] Components,
    int[] Dependencies,ServiceTarget Target,string? Register=null);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record ServiceChange(Guid RequestId,int Revision,ServiceSettings Settings,string Reason);
record ServiceEntry(int Number,int Revision,ServiceSettings Settings,string Actor,string Reason,DateTimeOffset At);
record ServicePointer(int Number,string Service,string Environment,string Team,string Version,int Revision);
record ServiceImpact(ServicePointer Service,int Via,int Distance);

sealed partial class Store
{
    static string ServiceRoot(Guid p)=>OpsRoot(p)+"/services";
    static string ServiceKey(Guid p,int n)=>$"{ServiceRoot(p)}/{n}";
    static ServicePointer PointAt(ServiceEntry row)=>new(row.Number,row.Settings.Service,row.Settings.Environment,
        row.Settings.Team,row.Settings.Version,row.Revision);
    ServiceEntry ServiceAt(Guid p,int n)=>n>0?Load<ServiceEntry>(ServiceKey(p,n))??throw new Denied(404):throw new Denied(400);
    ServiceEntry ReadEdition(Guid p,int n,int version)=>
        Load<ServiceEntry>($"{ServiceKey(p,n)}/editions/{version}")??throw new Denied(503);
    ServiceEntry[] DirectoryOf(Guid p)=>Enumerable.Range(1,Count(ServiceRoot(p))).Select(n=>ServiceAt(p,n)).ToArray();

    ServiceEntry? AsConfigured(Guid p,ServiceEntry latest,DateTimeOffset when)
    {
        if(latest.At<=when)return latest;
        int low=1,high=latest.Revision-1;
        ServiceEntry? found=null;
        while(low<=high)
        {
            var mid=low+(high-low)/2;
            var entry=ReadEdition(p,latest.Number,mid);
            if(entry.At>when)high=mid-1;
            else{found=entry;low=mid+1;}
        }
        return found;
    }

    static bool MatchesService(ServiceEntry entry,OperationsIncident incident)=>
        entry.Settings.Service==incident.Service && entry.Settings.Environment==incident.Environment;

    static ServiceImpact[] ImpactOf(ServiceEntry[] directory,int source)
    {
        List<ServiceImpact> result=[];
        HashSet<int> seen=[source];
        Queue<(int Number,int Depth)> queue=new();
        queue.Enqueue((source,0));
        while(queue.TryDequeue(out var step))
            foreach(var row in directory)
                if(row.Settings.Dependencies.Contains(step.Number) && seen.Add(row.Number))
                {
                    result.Add(new(PointAt(row),step.Number,step.Depth+1));
                    queue.Enqueue((row.Number,step.Depth+1));
                }
        return result.ToArray();
    }

    static string? ConfigurationLink(string? link)
    {
        if(link==null)return null;
        if(link.Length>256 || link.LastIndexOf('/') is not >7)throw new Denied(400);
        var index=link.LastIndexOf('/')+1;
        return OpsReferencePrefix(link[..index])+AlertIdentifier(link[index..]);
    }

    static ServiceSettings NormalizeService(ServiceSettings data)
    {
        if(data==null || data.Components==null || data.Components.Length is 0 or >32 || data.Components.Any(c=>c==null) ||
            data.Dependencies==null || data.Dependencies.Length>32 ||
            data.Dependencies.Distinct().Count()!=data.Dependencies.Length)throw new Denied(400);
        var components=data.Components.Select(c=>new ServiceElement(OpsText(c.Name,90,true),OpsText(c.Version,100,true))).ToArray();
        if(components.Any(c=>c.Name.Contains('=') || c.Version.Contains('=')) ||
            components.Select(c=>c.Name).Distinct(StringComparer.OrdinalIgnoreCase).Count()!=components.Length)
            throw new Denied(400);
        // Checking each field alone misses credentials split at the equals sign.
        foreach(var component in components)CheckPostText(component.Name+"="+component.Version);
        return new(OpsText(data.Service,90,true),OpsText(data.Environment,60,true),OpsText(data.Team,70,true),
            OpsText(data.Version,100,true),components,data.Dependencies.Order().ToArray(),
            ValidateTarget(data.Target),ConfigurationLink(data.Register));
    }

    public object ChangeService(Guid p,Human user,int? number,ServiceChange input)
    {
        var project=Require(p,user.Id,"manage");
        if(!project.Members[user.Id].Allows("write"))throw new Denied(403);
        if(input.RequestId==Guid.Empty)throw new Denied(400);
        var receipt=$"{ServiceRoot(p)}/change/{user.Id}/{input.RequestId}";
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(new {number,input}));
        if(Load<OperationsReceipt>(receipt) is {} previous)
        {
            if(previous.Digest!=digest)throw new Denied(409);
            return new {previous.Number,repeated=true};
        }
        var settings=NormalizeService(input.Settings);
        var reason=OpsText(input.Reason,400);
        var directory=DirectoryOf(p);
        var next=number??(directory.Length+1);
        var at=DateTimeOffset.UtcNow;
        if(number.HasValue)
        {
            var current=ServiceAt(p,next);
            if(input.Revision!=current.Revision || current.At>=at || current.Settings.Service!=settings.Service ||
                current.Settings.Environment!=settings.Environment)throw new Denied(409);
        }
        else
        {
            if(directory.Length>=128 || input.Revision!=0 ||
                directory.Any(x=>x.Settings.Service==settings.Service && x.Settings.Environment==settings.Environment))
                throw new Denied(409);
            Save(ServiceRoot(p),new IssueCount(next));
        }
        if(settings.Dependencies.Any(n=>n==next || !directory.Any(x=>x.Number==n)))throw new Denied(409);
        var entry=new ServiceEntry(next,checked(input.Revision+1),settings,user.Name,reason,at);
        var path=ServiceKey(p,next);
        Save(path,entry);
        Save($"{path}/editions/{entry.Revision}",entry);
        Save(receipt,new OperationsReceipt(digest,next));
        Log(p,user.Id,"operations.service",p,$"SVC-{next} v{entry.Revision}");
        return new {entry.Number,entry.Revision,repeated=false};
    }

    static DateTimeOffset ServiceInstant(OperationsIncident incident)=>incident.Occurred??incident.Detected;

    public object ServiceList(Guid p,Human user)
    {
        var project=Require(p,user.Id,"read");
        var g=project.Members[user.Id];
        var now=DateTimeOffset.UtcNow;
        var items=IncidentsOf(p).GroupBy(x=>(x.Service,x.Environment)).ToDictionary(x=>x.Key,x=>x.ToArray());
        var directory=DirectoryOf(p);
        var summaries=directory.Select(entry=>
        {
            var label=PointAt(entry);
            var jobs=ListRoutines(p,entry.Number,now);
            var events=items.GetValueOrDefault((label.Service,label.Environment))??[];
            var active=events.Count(x=>x.State!="restored");
            var problems=events.Where(x=>x.Detected>=now.AddDays(-30) || x.State!="restored")
                .Select(item=>MeasureService(p,item,AsConfigured(p,entry,ServiceInstant(item)),now))
                .Count(m=>m.Response.State is "overdue" or "breach" or "unknown" ||
                          m.Restore.State is "overdue" or "breach" or "unknown");
            return new {label,active,problems,tasks=jobs.Where(x=>x.State!="retired").Select(x=>new {
                x.Job.Name,x.Job.Assignee,x.State,x.Due,x.Late,x.LastResult,mine=x.Job.Owner==user.Id,
                assigned=Operator(project,x.Job.Owner)!=null}).ToArray()};
        }).ToArray();
        return new {summaries,at=now,manage=g.Allows("manage") && g.Allows("write")};
    }

    public object ServiceDetails(Guid p,int number,Human user)
    {
        var project=Require(p,user.Id,"read");
        var grant=project.Members[user.Id];
        var manage=grant.Allows("manage") && grant.Allows("write");
        var service=ServiceAt(p,number);
        var now=DateTimeOffset.UtcNow;
        var directory=DirectoryOf(p);
        var incidents=IncidentsOf(p).Where(x=>MatchesService(service,x)).Reverse().Select(item=>
            MeasureService(p,item,AsConfigured(p,service,ServiceInstant(item)),now)).ToArray();
        var jobs=ListRoutines(p,number,now).Select(x=>RoutineView(project,user,grant,number,x)).ToArray();
        return new {service,directory=directory.Select(PointAt).ToArray(),manage,
            operators=manage?Operators(project):[],at=now,impact=ImpactOf(directory,number),jobs,incidents,
            history=Enumerable.Range(1,service.Revision).Select(i=>ReadEdition(p,number,i)).ToArray()};
    }

    public object IncidentServices(Guid p,int number,Human user)
    {
        Require(p,user.Id,"read");
        var item=IncidentAt(p,number);
        var when=ServiceInstant(item);
        var directory=DirectoryOf(p);
        var current=directory.SingleOrDefault(x=>MatchesService(x,item));
        var snapshot=directory.Select(x=>AsConfigured(p,x,when)).OfType<ServiceEntry>().ToArray();
        var entry=snapshot.SingleOrDefault(x=>MatchesService(x,item));
        var measured=MeasureService(p,item,entry,DateTimeOffset.UtcNow);
        return new {when,byDetection=item.Occurred==null,entry,current=current==null?null:PointAt(current),
            measured,dependencies=entry==null?[]:snapshot.Where(x=>entry.Settings.Dependencies.Contains(x.Number))
                .Select(PointAt).ToArray(),impact=entry==null?[]:ImpactOf(snapshot,entry.Number)};
    }
}

static partial class AccessApi
{
    static void MapServices(RouteGroupBuilder routes)
    {
        routes.MapGet("/services",(HttpContext c,Guid id)=>Results.Ok(Db(c).ServiceList(id,Actor(c))));
        routes.MapPost("/services",(HttpContext c,Guid id,ServiceChange input)=>
            Results.Ok(Db(c).ChangeService(id,Actor(c),null,input)));
        routes.MapGet("/services/{number:int}",(HttpContext c,Guid id,int number)=>
            Results.Ok(Db(c).ServiceDetails(id,number,Actor(c))));
        routes.MapPost("/services/{number:int}",(HttpContext c,Guid id,int number,ServiceChange input)=>
            Results.Ok(Db(c).ChangeService(id,Actor(c),number,input)));
        routes.MapPost("/services/{number:int}/routines",(HttpContext c,Guid id,int number,RoutineSetup input)=>
            Results.Ok(Db(c).ScheduleRoutine(id,number,Actor(c),input)));
        routes.MapPost("/services/{number:int}/routines/{job:int}",(HttpContext c,Guid id,int number,int job,RoutineUpdate input)=>
            Results.Ok(Db(c).ReportRoutine(id,number,job,Actor(c),input)));
        routes.MapGet("/incidents/{number:int}/services",(HttpContext c,Guid id,int number)=>
            Results.Ok(Db(c).IncidentServices(id,number,Actor(c))));
    }
}
