using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record AlertRegistration(Guid RequestId,string Name,string Service,string Environment,string Prefix,Guid Owner);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record AlertControl(int Revision,string Action,Guid? Owner=null);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record AlertSignal(string Service,string Environment,DateTimeOffset Detected,string Severity,string EventId,
    string Reference,string Signal,string Kind);
record AlertSource(int Number,Guid Id,string Name,string Service,string Environment,string Prefix,Guid Owner,
    Guid Issuer,Guid Term,Guid Epoch,string Digest,int Revision,bool Enabled);
record AlertEvent(int Source,int Revision,string Action,string Author,DateTimeOffset At,
    AlertSignal? Event=null,int? Incident=null,bool Delayed=false,bool Reordered=false);
record AlertStation(DateTimeOffset Latest,int? Incident,DateTimeOffset? Firing);
record AlertProof(string Digest,AlertEvent Entry);
record AlertEndpoint;

sealed partial class Store
{
    const string MonitorEpoch="monitor-epoch";
    static string AlertRoot(Guid p)=>OpsRoot(p)+"/alerts";
    static string AlertKey(Guid p,int source)=>$"{AlertRoot(p)}/{source}";
    static string AlertTrail(Guid p,int? incident)=>incident==null?AlertRoot(p)+"/trail":IncidentKey(p,incident.Value)+"/alerts";
    static bool CanIssueMonitor(Grant? g)=>g!=null && g.Allows("manage") && g.Allows("write");
    Guid LiveAlertEpoch()=>Load<GuidRef>(MonitorEpoch)?.Id??Guid.Empty;
    bool ValidSource(Project p,AlertSource source)=>source.Epoch==LiveAlertEpoch() &&
        source.Term==TermFor(p.Id,source.Issuer,"monitor") &&
        CanIssueMonitor(p.Members.GetValueOrDefault(source.Issuer)) &&
        Operator(p,source.Issuer)!=null && Operator(p,source.Owner)!=null;

    static string OpsReferencePrefix(string input)
    {
        if(string.IsNullOrEmpty(input) || input.Length>192 ||
           !Regex.IsMatch(input,@"\Ahttps://[a-z0-9][a-z0-9.-]+[a-z0-9]/(?:[A-Za-z0-9_-]{1,48}/){0,6}\z",RegexOptions.NonBacktracking) ||
           !Uri.TryCreate(input,UriKind.Absolute,out var u) || u.HostNameType!=UriHostNameType.Dns ||
           u.AbsoluteUri!=input || !u.Host.Contains('.') || u.Host.Split('.').Any(x=>x.Length is 0 or >63 ||
               x.StartsWith('-') || x.EndsWith('-') || x.StartsWith("xn--")))throw new Denied(400);
        CheckPostText(input);
        return input;
    }

    static string AlertIdentifier(string value)
    {
        if(value==null || !Regex.IsMatch(value,@"\A[A-Za-z0-9][A-Za-z0-9_-]{0,63}\z",RegexOptions.NonBacktracking) ||
            Regex.IsMatch(value,@"[0-9A-Fa-f]{48}",RegexOptions.NonBacktracking))throw new Denied(400);
        CheckPostText(value);
        return value;
    }

    void AppendAlert(Guid p,AlertEvent entry)
    {
        void Add(string key)
        {
            var n=checked(Count(key)+1);
            Save($"{key}/{n}",entry);
            Save(key,new IssueCount(n));
        }
        Add(AlertTrail(p,null));
        if(entry.Incident is int incident)Add(AlertTrail(p,incident));
    }

    public object Alerts(Guid id,Human user,int? incident,int? before)
    {
        var project=Require(id,user.Id,"read");
        if(incident is int n)IncidentAt(id,n);
        var manage=CanIssueMonitor(project.Members[user.Id]);
        var sources=Enumerable.Range(1,Count(AlertRoot(id))).Select(s=>
        {
            var source=Load<AlertSource>(AlertKey(id,s))??throw new Denied(503);
            return new {source.Number,source.Name,source.Service,source.Environment,source.Prefix,
                source.Revision,source.Enabled,valid=ValidSource(project,source),
                owner=Operator(project,source.Owner)?.Name};
        }).ToArray();
        var trail=AlertTrail(id,incident);
        var count=Count(trail);
        if(before is <=0 || before>count)throw new Denied(400);
        var end=before-1??count;
        var first=Math.Max(1,end-39);
        var entries=Enumerable.Range(first,end-first+1).Select(i=>Load<AlertEvent>($"{trail}/{i}")??throw new Denied(503)).ToArray();
        return new {sources,entries,before=first>1?(int?)first:null,manage,operators=manage?Operators(project):[]};
    }

    static string MonitorSecret()=>"dm1."+Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
    object ApplySource(Guid id,Human user,AlertSource source,string action,string? token)
    {
        Save(AlertKey(id,source.Number),source);
        AppendAlert(id,new AlertEvent(source.Number,source.Revision,action,user.Name,DateTimeOffset.UtcNow));
        Log(id,user.Id,"monitor."+action,source.Id,$"source {source.Number} v{source.Revision}");
        return new {source.Number,source.Revision,token};
    }

    public object RegisterMonitor(Guid id,Human user,AlertRegistration input)
    {
        var p=Require(id,user.Id,"manage");
        if(!CanIssueMonitor(p.Members[user.Id]))throw new Denied(403);
        if(input.RequestId==Guid.Empty)throw new Denied(400);
        var name=OpsText(input.Name,70,true);
        var service=OpsText(input.Service,90,true);
        var environment=OpsText(input.Environment,60,true);
        var prefix=OpsReferencePrefix(input.Prefix);
        var root=AlertRoot(id);
        var receipt=$"{root}/new/{user.Id}/{input.RequestId}";
        var number=checked(Count(root)+1);
        if(number>48 || Operator(p,input.Owner)==null || Load<GuidRef>(receipt)!=null)throw new Denied(409);
        for(int i=1;i<number;i++)
        {
            var old=Load<AlertSource>(AlertKey(id,i))??throw new Denied(503);
            if(old.Name==name && old.Service==service && old.Environment==environment)throw new Denied(409);
        }
        var token=MonitorSecret();
        var source=new AlertSource(number,Guid.NewGuid(),name,service,environment,prefix,input.Owner,user.Id,
            TermFor(id,user.Id,"monitor"),LiveAlertEpoch(),Hash(Encoding.ASCII.GetBytes(token)),1,true);
        Save(root,new IssueCount(number));
        Save(receipt,new GuidRef(source.Id));
        return ApplySource(id,user,source,"register",token);
    }

    public object ControlMonitor(Guid id,Human user,int number,AlertControl input)
    {
        var p=Require(id,user.Id,"manage");
        if(!CanIssueMonitor(p.Members[user.Id]))throw new Denied(403);
        var source=Load<AlertSource>(AlertKey(id,number))??throw new Denied(404);
        if(input.Revision!=source.Revision)throw new Denied(409);
        if((input.Action=="rotate")!=input.Owner.HasValue)throw new Denied(400);
        string? token=null;
        if(input.Action=="rotate")
        {
            if(Operator(p,input.Owner!.Value)==null)throw new Denied(409);
            token=MonitorSecret();
            source=source with {Digest=Hash(Encoding.ASCII.GetBytes(token)),Issuer=user.Id,Owner=input.Owner.Value,
                Term=TermFor(id,user.Id,"monitor"),Epoch=LiveAlertEpoch()};
        }
        else if(input.Action=="pause" && source.Enabled)source=source with {Enabled=false};
        else if(input.Action=="resume" && !source.Enabled && ValidSource(p,source))source=source with {Enabled=true};
        else throw new Denied(409);
        return ApplySource(id,user,source with {Revision=checked(source.Revision+1)},input.Action,token);
    }

    public void AuthenticateMonitor(HttpContext context)
    {
        var request=context.Request;
        var header=request.Headers.Authorization.ToString();
        if(!request.IsHttps || request.Headers.ContainsKey("Origin") || request.QueryString.HasValue ||
            request.Headers.ContainsKey("Cookie") || request.Headers.ContainsKey("Session") ||
            !Regex.IsMatch(header,@"\ABearer dm1\.[A-F0-9]{64}\z",RegexOptions.NonBacktracking) ||
            !Guid.TryParse(request.RouteValues["id"]?.ToString(),out var p) ||
            !int.TryParse(request.RouteValues["source"]?.ToString(),out var number))throw new Denied(401);
        var source=Load<AlertSource>(AlertKey(p,number))??throw new Denied(401);
        if(!CryptographicOperations.FixedTimeEquals(Convert.FromHexString(source.Digest),
            SHA256.HashData(Encoding.ASCII.GetBytes(header[7..]))))throw new Denied(401);
        var project=Load<Project>("project/"+p)??throw new Denied(403);
        if(!source.Enabled || !ValidSource(project,source))throw new Denied(403);
        context.Items[typeof(AlertSource)]=source;
    }

    public object ReceiveAlert(Guid id,AlertSource source,AlertSignal input)
    {
        var now=DateTimeOffset.UtcNow;
        if(input.Service!=source.Service || input.Environment!=source.Environment ||
            input.Kind is not ("firing" or "recovered" or "unavailable") ||
            input.Severity is not ("critical" or "major" or "minor") || input.Detected==default ||
            input.Detected>now.AddMinutes(1) || input.Reference==null ||
            !input.Reference.StartsWith(source.Prefix,StringComparison.Ordinal))throw new Denied(400);
        AlertIdentifier(input.Reference[source.Prefix.Length..]);
        AlertIdentifier(input.Signal);
        AlertIdentifier(input.EventId);
        input=input with {Detected=input.Detected.ToUniversalTime()};
        var path=AlertKey(id,source.Number);
        var receipt=path+"/events/"+Hash(Encoding.UTF8.GetBytes(input.EventId));
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(input));
        static object Result(AlertEvent e,bool duplicate)=>new {e.Action,e.Incident,e.Delayed,e.Reordered,duplicate};
        if(Load<AlertProof>(receipt) is {} old)
        {
            if(old.Digest!=digest)throw new Denied(409);
            return Result(old.Entry,true);
        }
        var stream=path+"/signal/"+Hash(Encoding.UTF8.GetBytes(input.Signal));
        var cursor=Load<AlertStation>(stream);
        var incident=cursor?.Incident;
        var firing=cursor?.Firing;
        var reordered=cursor!=null && input.Detected<cursor.Latest;
        var action=input.Kind;
        var actor=new Human(source.Id,"monitor-"+source.Number,"");
        if(input.Kind=="firing")
        {
            // A recovery signal does not carry a responder's authority to close an incident.
            DateTimeOffset? confirmed=null;
            if(incident is int n && IncidentAt(id,n) is {State:"restored"} prior)
                for(int r=prior.Revision;r>0;r--)
                {
                    var step=IncidentStep(id,n,r);
                    if(step.Action=="confirm"){confirmed=step.At;break;}
                }
            if(reordered || input.Detected<=confirmed)action="historical";
            else
            {
                if(incident==null || confirmed!=null || input.Detected-firing>TimeSpan.FromMinutes(5))
                {
                    var project=Load<Project>("project/"+id)??throw new Denied(404);
                    var item=NewIncident(project,actor,new IncidentNotice(Guid.NewGuid(),source.Service,
                        source.Environment,input.Severity,source.Name+" / "+source.Service,
                        "監視通知・影響は要確認 / Impact unconfirmed",input.Detected,null,source.Owner,null,
                        $"Monitor {source.Number} · {input.Signal}"));
                    incident=item.Number;
                    action=confirmed==null?"opened":"recurrence";
                }
                else action="grouped";
                firing=input.Detected;
            }
        }
        // A late observation from an earlier episode must not become evidence for the newest incident.
        var related=incident is int current && reordered && input.Detected<IncidentAt(id,current).Detected?null:incident;
        var entry=new AlertEvent(source.Number,source.Revision,action,actor.Name,now,input,related,
            now-input.Detected>TimeSpan.FromMinutes(15),reordered);
        Save(receipt,new AlertProof(digest,entry));
        AppendAlert(id,entry);
        if(!reordered)Save(stream,new AlertStation(input.Detected,incident,firing));
        Log(id,source.Id,"monitor."+action,source.Id,$"source {source.Number} v{source.Revision}");
        return Result(entry,false);
    }
}

static partial class AccessApi
{
    static void MapMonitor(RouteGroupBuilder routes)
    {
        routes.MapGet("/alerts",(HttpContext c,Guid id,int? incident,int? before)=>
            Results.Ok(Db(c).Alerts(id,Actor(c),incident,before)));
        routes.MapPost("/alerts",(HttpContext c,Guid id,AlertRegistration input)=>
            Results.Ok(Db(c).RegisterMonitor(id,Actor(c),input)));
        routes.MapPost("/alerts/{source:int}",(HttpContext c,Guid id,int source,AlertControl input)=>
            Results.Ok(Db(c).ControlMonitor(id,Actor(c),source,input)));
        routes.MapPost("/alerts/{source:int}/events",(HttpContext c,Guid id,AlertSignal input)=>
            Results.Ok(Db(c).ReceiveAlert(id,(AlertSource)c.Items[typeof(AlertSource)]!,input)))
            .WithMetadata(new AlertEndpoint()).WithMetadata(new Microsoft.AspNetCore.Mvc.RequestSizeLimitAttribute(4096));
    }
}
