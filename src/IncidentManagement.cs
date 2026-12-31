using System.Text.Json;
using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record IncidentNotice(Guid RequestId, string Service, string Environment, string Severity, string Scope,
    string Impact, DateTimeOffset Detected, DateTimeOffset? Occurred, Guid Owner, string? Version, string Basis, Guid? Evidence=null);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record IncidentChange(Guid RequestId, int Revision, string Action, string Basis, Guid? Owner=null, Guid? Evidence=null);
record OperationsIncident(int Number, Guid Id, string Service, string Environment, string Severity, string Scope,
    string Impact, DateTimeOffset Detected, DateTimeOffset? Occurred, Guid Owner, string Assignee, string? Version,
    Guid? Release, string State, bool FollowUp, int Revision, DateTimeOffset At);
record OperationsEvent(int Revision, string Action, string State, Guid Actor, string Author, DateTimeOffset At,
    string Assignee, string Basis, Guid? Evidence);
record OperationsReceipt(string Digest, int Number);
record OperationsPerson(Guid Id, string Name);

sealed partial class Store
{
    static string OpsRoot(Guid p)=>$"operations/{p}";
    static string IncidentRoot(Guid p)=>OpsRoot(p)+"/incidents";
    static string IncidentKey(Guid p,int n)=>$"{IncidentRoot(p)}/{n}";
    OperationsIncident IncidentAt(Guid p,int n)=>n>0?Load<OperationsIncident>(IncidentKey(p,n))??throw new Denied(404):throw new Denied(400);
    OperationsEvent IncidentStep(Guid p,int n,int r)=>Load<OperationsEvent>($"{IncidentKey(p,n)}/history/{r}")??throw new Denied(503);
    IEnumerable<OperationsIncident> IncidentsOf(Guid p)
    {
        for(int n=Count(IncidentRoot(p));n>0;n--)yield return IncidentAt(p,n);
    }

    static string OpsText(string? value,int length=700,bool name=false)
    {
        if(string.IsNullOrWhiteSpace(value) || value.Length>length || value.Any(c=>char.IsControl(c) &&
            (name || c is not ('\n' or '\r' or '\t')) || char.GetUnicodeCategory(c)==System.Globalization.UnicodeCategory.Format))
            throw new Denied(400);
        CheckGuestText(value);
        if(UntrustedText.Inspect("operations",value).Any(x=>x.Blocked))throw new Denied(422);
        return value.Trim();
    }

    OperationsPerson? Operator(Project project,Guid id)
    {
        if(!project.Members.TryGetValue(id,out var m) || !m.Allows("write") ||
            Load<Human>("user/"+m.Name) is not {Digest.Length:>0} person || person.Id!=id)return null;
        return new(id,m.Caption());
    }

    OperationsPerson[] Operators(Project project)=>project.Members.Keys.Select(id=>Operator(project,id))
        .OfType<OperationsPerson>().OrderBy(x=>x.Name,StringComparer.OrdinalIgnoreCase).ToArray();

    static bool MayRespond(Grant g,Guid actor,OperationsIncident item) =>
        g.Allows("write") && (actor==item.Owner || g.Allows("manage"));

    static string[] NextActions(OperationsIncident item)=>item.State switch
    {
        "reported"=>["respond","assign","note"],
        "active"=>["mitigate","confirm","assign","note"],
        "mitigated"=>["confirm","relapse","assign","note"],
        "restored" when item.FollowUp=>["settle","relapse","assign","note"],
        "restored"=>["relapse","assign","note"],
        _=>[]
    };

    public object ListIncidents(Guid id,Human user)
    {
        var project=Require(id,user.Id,"read");
        var g=project.Members[user.Id];
        return new {write=g.Allows("write"),viewer=user.Id,manage=g.Allows("manage"),
            operators=g.Allows("write")?Operators(project):[],items=IncidentsOf(id).Select(x=>WithWork(id,x)).Select(x=>new {
                x.Number,x.Service,x.Environment,x.Severity,x.State,x.Detected,x.Scope,x.FollowUp,
                x.Assignee,mine=x.Owner==user.Id,x.At,x.Revision,assigned=Operator(project,x.Owner)!=null
            }).ToArray()};
    }

    public object ReadIncident(Guid id,int number,Human user)
    {
        var project=Require(id,user.Id,"read");
        var g=project.Members[user.Id];
        var item=WithWork(id,IncidentAt(id,number));
        var may=MayRespond(g,user.Id,item);
        var steps=Enumerable.Range(1,item.Revision).Select(r=>{
            var e=IncidentStep(id,number,r);
            return new {e.Revision,e.Action,e.State,e.Author,e.At,e.Assignee,e.Basis,
                file=OpsFile(id,e.Evidence,g,false),
                canAnalyze=OpsFile(id,e.Evidence,g,false) is Guid fid && Meta(id,fid) is {Kind:"log",Bytes:<=65536}};
        }).ToArray();
        var release=item.Release is Guid key?Load<ReleaseRef>($"trace/release/{id}/{key}"):null;
        return new {item,steps,actions=may?NextActions(item).Where(a=>a!="settle"||!OpenWork(id,number)).ToArray():[],operators=may?Operators(project):[],
            assigned=Operator(project,item.Owner)!=null,write=g.Allows("write"),
            published=release==null?null:new {release.Tag,release.At,issue=GetIssue(id,release.Issue).Number}};
    }

    Guid? OpsFile(Guid p, Guid? key, Grant grant,bool write)
    {
        if(key==null)return null;
        var meta=Load<Attachment>($"file/{p}/{key}");
        if(meta!=null && meta.Kind is "normal" or "file" or "log" or "video" &&
            grant.CanRead(meta.Kind) && meta.DeleteReason==null && !meta.Expired && meta.DeletedAt==null)return key;
        if(write)throw new Denied(404);
        return null;
    }

    void SaveIncident(Guid p, OperationsIncident item, Human user, string action,string basis,Guid? evidence)
    {
        var path=IncidentKey(p,item.Number);
        Save(path,item);
        Save($"{path}/history/{item.Revision}",new OperationsEvent(item.Revision,action,item.State,
            user.Id,user.Name,item.At,item.Assignee,basis,evidence));
        Log(p,user.Id,"operations."+action,item.Id,$"INC-{item.Number} v{item.Revision}");
    }

    public object OpenIncident(Guid id, Human user, IncidentNotice input)
    {
        var project=Require(id,user.Id,"write");
        if(input.RequestId==Guid.Empty)throw new Denied(400);
        var receipt=$"{OpsRoot(id)}/new/{user.Id}/{input.RequestId}";
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(input));
        if(Load<OperationsReceipt>(receipt) is {} old)
        {
            if(old.Digest!=digest)throw new Denied(409);
            return ReadIncident(id,old.Number,user);
        }
        var item=NewIncident(project,user,input);
        Save(receipt,new OperationsReceipt(digest,item.Number));
        return ReadIncident(id,item.Number,user);
    }

    OperationsIncident NewIncident(Project project,Human user,IncidentNotice input)
    {
        var p=project.Id;
        var now=DateTimeOffset.UtcNow;
        if(input.Severity is not ("critical" or "major" or "minor") ||
            input.Detected==default || input.Detected>now.AddMinutes(1) ||
            input.Occurred>input.Detected || input.Occurred==DateTimeOffset.MinValue)throw new Denied(400);
        var person=Operator(project,input.Owner)??throw new Denied(409);
        var version=input.Version==null?null:OpsText(input.Version,100,true);
        var release=version!=null && RefToken(version)?Load<GuidRef>($"trace/tag/{p}/{version}")?.Id:null;
        var n=checked(Count(IncidentRoot(p))+1);
        var item=new OperationsIncident(n,Guid.NewGuid(),OpsText(input.Service,90,true),OpsText(input.Environment,60,true),
            input.Severity,OpsText(input.Scope),OpsText(input.Impact),input.Detected.ToUniversalTime(),
            input.Occurred?.ToUniversalTime(),person.Id,person.Name,version,release,"reported",true,1,now);
        SaveIncident(p,item,user,"detect",OpsText(input.Basis),input.Evidence==null?null:OpsFile(p,input.Evidence,project.Members[user.Id],true));
        Save(IncidentRoot(p),new IssueCount(n));
        var node=IndexNode(p,RefOf("incident",item.Id),release==null?null:version,$"INC-{n}");
        if(release is Guid rid)Connect(p,RefOf("release",rid),node,"incident");
        return item;
    }

    public object ChangeIncident(Guid id,int number,Human user,IncidentChange input)
    {
        var project=Require(id,user.Id,"write");
        var grant=project.Members[user.Id];
        var item=WithWork(id,IncidentAt(id,number));
        if(input.RequestId==Guid.Empty || input.Owner.HasValue!=(input.Action=="assign"))throw new Denied(400);
        var receipt=$"{IncidentKey(id,number)}/edit/{user.Id}/{input.RequestId}";
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(input));
        if(Load<OperationsReceipt>(receipt) is {} old)
        {
            if(old.Digest!=digest)throw new Denied(409);
            return ReadIncident(id,number,user);
        }
        if(!MayRespond(grant,user.Id,item))throw new Denied(403);
        if(item.Revision!=input.Revision || !NextActions(item).Contains(input.Action) ||
            input.Action=="settle" && OpenWork(id,number))throw new Denied(409);
        if(input.Owner is Guid owner)
        {
            var next=Operator(project,owner)??throw new Denied(409);
            if(next.Id==item.Owner)throw new Denied(409);
            item=item with {Owner=next.Id,Assignee=next.Name};
        }
        var state=input.Action switch {
            "respond" or "relapse"=>"active","mitigate"=>"mitigated","confirm"=>"restored",_=>item.State};
        item=item with {State=state,FollowUp=input.Action=="relapse" || item.FollowUp && input.Action!="settle",
            Revision=checked(item.Revision+1),At=DateTimeOffset.UtcNow};
        SaveIncident(id,item,user,input.Action,OpsText(input.Basis),OpsFile(id,input.Evidence,grant,true));
        Save(receipt,new OperationsReceipt(digest,item.Number));
        return ReadIncident(id,number,user);
    }
}

static partial class AccessApi
{
    static void MapOperations(RouteGroupBuilder group)
    {
        var routes=group.MapGroup("/{id:guid}/operations");
        MapMonitor(routes);
        MapServices(routes);
        routes.MapPost("/incidents/{number:int}/analysis",(HttpContext c,Guid id,int number,IncidentQuery input)=>
            Results.Ok(Db(c).IncidentInsights(id,Actor(c),number,input)));
        routes.MapPost("/incidents/{number:int}/analysis/decisions",(HttpContext c,Guid id,int number,PreventionVote input)=>
            Results.Ok(Db(c).DecidePrevention(id,Actor(c),number,input)));
        routes.MapGet("/changes",(HttpContext c,Guid id)=>Results.Ok(Db(c).DeploymentList(id,Actor(c))));
        routes.MapGet("/changes/source/{issue:int}",(HttpContext c,Guid id,int issue,string? version)=>
            Results.Ok(Db(c).DeploymentSources(id,Actor(c),issue,version)));
        routes.MapGet("/changes/{number:int}",(HttpContext c,Guid id,int number)=>
            Results.Ok(Db(c).DeploymentDetail(id,Actor(c),number)));
        routes.MapPost("/changes",(HttpContext c,Guid id,OpsDeploymentInput input)=>
            Results.Ok(Db(c).RecordDeployment(id,Actor(c),0,input)));
        routes.MapPost("/changes/{number:int:min(1)}",(HttpContext c,Guid id,int number,OpsDeploymentInput input)=>
            Results.Ok(Db(c).RecordDeployment(id,Actor(c),number,input)));
        routes.MapGet("/incidents/{number:int}/work",(HttpContext c,Guid id,int number,int? lookup)=>
            Results.Ok(Db(c).IncidentWork(id,Actor(c),number,lookup)));
        routes.MapPost("/incidents/{number:int}/work",(HttpContext c,Guid id,int number,WorkConnection input)=>
            Results.Ok(Db(c).UpdateWorkLinks(id,Actor(c),number,input)));
        routes.MapGet("/issues/{issue:guid}",(HttpContext c,Guid id,Guid issue)=>
            Results.Ok(Db(c).WorkIncidents(id,Actor(c),issue)));
        routes.MapGet("/manuals",(HttpContext c,Guid id,int? incident)=>Results.Ok(Db(c).ReadManuals(id,Actor(c),incident)));
        routes.MapPost("/manuals/approve",(HttpContext c,Guid id,ManualConsent input)=>Results.Ok(Db(c).ConfirmManuals(id,Actor(c),input)));
        routes.MapPost("/incidents/{number:int}/manuals",(HttpContext c,Guid id,int number,ManualUse input)=>
            Results.Ok(Db(c).CiteManual(id,Actor(c),number,input)));
        routes.MapGet("/incidents/{number:int}/manuals/{step:int}",(HttpContext c,Guid id,int number,int step)=>
            Results.Ok(Db(c).ReadManualAt(id,Actor(c),number,step)));
        routes.MapGet("/incidents",(HttpContext c,Guid id)=>Results.Ok(Db(c).ListIncidents(id,Actor(c))));
        routes.MapPost("/incidents",(HttpContext c,Guid id,IncidentNotice input)=>Results.Ok(Db(c).OpenIncident(id,Actor(c),input)));
        routes.MapGet("/incidents/{number:int}",(HttpContext c,Guid id,int number)=>Results.Ok(Db(c).ReadIncident(id,number,Actor(c))));
        routes.MapPost("/incidents/{number:int}",(HttpContext c,Guid id,int number,IncidentChange input)=>
            Results.Ok(Db(c).ChangeIncident(id,number,Actor(c),input)));
    }
}
