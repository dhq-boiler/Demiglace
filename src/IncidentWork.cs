using System.Text.Json;
using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record WorkConnection(Guid RequestId,int Revision,string Action,string Role,string Reason,Guid? Issue=null,
    int? IssueRevision=null,string? Title=null,string? TargetVersion=null,string? Conditions=null,
    string? Audience=null,int? GuestRevision=null);
record IncidentLink(int Incident,Guid Issue,int Number,string Role,string Action,string Reason,string? Conditions,
    int Step,DateTimeOffset At,string Author,Guid Trace);
record WorkLinks(IncidentLink[] Current);

sealed partial class Store
{
    static string WorkLinkKey(Guid p,int n)=>IncidentKey(p,n)+"/work";
    static string WorkIssueKey(Guid p,Guid issue)=>OpsRoot(p)+"/work/"+issue;
    IncidentLink[] ActiveWork(string key)=>Load<WorkLinks>(key)?.Current??[];
    IncidentLink[] WorkHistory(string key)=>Enumerable.Range(1,Count(key+"/history"))
        .Select(i=>Load<IncidentLink>(key+"/history/"+i)??throw new Denied(503)).ToArray();

    void ApplyWorkLink(string key,IncidentLink link)
    {
        var previous=ActiveWork(key);
        var items=previous.Where(r=>r.Incident!=link.Incident || r.Issue!=link.Issue || r.Role!=link.Role).ToList();
        if(link.Action!="remove")items.Add(link);
        if(items.Count>64)throw new Denied(409);
        // Full reasons live in individual history entries to keep the index below a single-value limit.
        var next=Count(key+"/history")+1;
        Save(key+"/history/"+next,link);
        Save(key+"/history",new IssueCount(next));
        Save(key,new WorkLinks(items.Select(x=>x with {Reason="",Conditions=null}).ToArray()));
    }

    bool OpenWork(Guid p,int n)
    {
        var links=ActiveWork(WorkLinkKey(p,n));
        if(links.Length==0)return false;
        var flow=Flow(p);
        return links.Any(r=>!flow.End(GetIssue(p,r.Issue).State));
    }

    OperationsIncident WithWork(Guid p,OperationsIncident x)=>x.State=="restored" && !x.FollowUp && OpenWork(p,x.Number)?
        x with {FollowUp=true}:x;

    object WorkCard(Project project,Issue item)
    {
        var p=project.Id;
        var f=item.Fields;
        var flow=Flow(p);
        var root=ReviewRoot(p,item.Id);
        var count=Count(root);
        var check=count==0?null:RequestAt(root,count);
        var status=check==null?"none":ReviewState(p,item,Count($"entries/{p}/{item.Id}"),check);
        return new {item.Id,item.Number,item.Revision,f.Title,f.TargetVersion,f.RemainingHours,f.EstimateHours,
            item.State,end=flow.End(item.State),label=flow.Node(item.State).Label,
            assignee=f.AgentName??(f.Assignee is Guid person?project.Members.GetValueOrDefault(person)?.Caption():null),
            implementer=item.ReviewTransfer?.ImplementerAgent,
            review=status,outcome=check?.Response?.Outcome,verifiedRevision=check?.Revision};
    }

    public object IncidentWork(Guid p,Human actor,int number,int? lookup)
    {
        var project=Require(p,actor.Id,"read");
        var item=IncidentAt(p,number);
        var g=project.Members[actor.Id];
        if(lookup is int n)
        {
            if(n<=0 || n>Count($"count/{p}"))throw new Denied(404);
            var reference=Load<List<IssueRef>>($"refs/{p}/{(n-1)/PageSize}")?.SingleOrDefault(r=>r.Number==n)??throw new Denied(404);
            return WorkCard(project,GetIssue(p,reference.Id));
        }
        var book=IsGuestProject(p)?GuestAt(p):null;
        var live=GuestLive(project,book);
        var path=WorkLinkKey(p,number);
        var history=WorkHistory(path);
        var links=ActiveWork(path);
        return new {item.Revision,canEdit=MayRespond(g,actor.Id,item),live,
            canPublish=live&&GuestWriter(project,actor.Id,book),guestRevision=book?.Revision,
            items=links.Select(x=>new {x.Role,work=WorkCard(project,GetIssue(p,x.Issue)),
                conditions=history.Single(h=>h.Step==x.Step).Conditions}).ToArray(),history};
    }

    public object WorkIncidents(Guid p,Human actor,Guid issue)
    {
        Require(p,actor.Id,"read");
        GetIssue(p,issue);
        var path=WorkIssueKey(p,issue);
        var history=WorkHistory(path);
        return new {history,items=ActiveWork(path).Select(x=>{
            var row=WithWork(p,IncidentAt(p,x.Incident));
            return new {x.Role,row.Number,row.Service,row.Environment,row.Version,row.State,row.FollowUp,
                row.Detected,row.Assignee,conditions=history.Single(h=>h.Incident==x.Incident && h.Step==x.Step).Conditions};
        }).ToArray()};
    }

    public object UpdateWorkLinks(Guid p,Human actor,int number,WorkConnection input)
    {
        var project=Require(p,actor.Id,"write");
        var item=IncidentAt(p,number);
        if(!MayRespond(project.Members[actor.Id],actor.Id,item))throw new Denied(403);
        if(input.RequestId==Guid.Empty || input.Role is not ("investigate" or "correct") ||
            input.Action is not ("create" or "link" or "remove"))throw new Denied(400);
        var path=WorkLinkKey(p,number);
        var receipt=path+"/"+actor.Id+"/"+input.RequestId;
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(input));
        if(Load<OperationsReceipt>(receipt) is {} prior)
        {
            if(prior.Digest!=digest)throw new Denied(409);
            return new {prior.Number,repeated=true};
        }
        if(item.Revision!=input.Revision)throw new Denied(409);
        var reason=OpsText(input.Reason,500);
        var conditions=string.IsNullOrWhiteSpace(input.Conditions)?null:OpsText(input.Conditions,1200);
        Issue issue;
        if(input.Action=="create")
        {
            if(input.Issue.HasValue || input.IssueRevision.HasValue || input.Audience is not ("public" or "project"))
                throw new Denied(400);
            var title=OpsText(input.Title,160,true);
            var target=string.IsNullOrWhiteSpace(input.TargetVersion)?null:OpsText(input.TargetVersion,100,true);
            // Operational details stay in the incident even when the issue is published or sent for triage.
            issue=SaveIssue(p,actor,null,new IssueEdit(new IssueFields(title,input.Role=="correct"?"bug":"task",
                TargetVersion:target),Audience:input.Audience,GuestRevision:input.GuestRevision));
        }
        else
        {
            if(input.Issue is not Guid id || input.Title!=null || input.Audience!=null ||
                input.TargetVersion!=null || input.GuestRevision!=null || input.Action=="remove" && conditions!=null)
                throw new Denied(400);
            issue=GetIssue(p,id);
            if(issue.Revision!=input.IssueRevision)throw new Denied(409);
        }
        var old=ActiveWork(path).SingleOrDefault(x=>x.Issue==issue.Id && x.Role==input.Role);
        if((old!=null)!=(input.Action=="remove"))throw new Denied(409);
        var now=DateTimeOffset.UtcNow;
        Guid trace;
        if(old!=null)
        {
            var key=$"trace/link/{p}/{old.Trace}";
            var edge=Load<TraceEdge>(key)??throw new Denied(409);
            if(edge.Removed!=null || edge.Manual || edge.From!=RefOf("incident",item.Id) ||
                edge.To!=IssueRefOf(issue.Id) || edge.Relation!=input.Role)throw new Denied(409);
            Save(key,edge with {Removed=now,RemovedBy=actor.Id,Reason=reason});
            trace=edge.Id;
        }
        else trace=Connect(p,RefOf("incident",item.Id),IssueRefOf(issue.Id),input.Role).Id;
        var step=checked(item.Revision+1);
        var link=new IncidentLink(number,issue.Id,issue.Number,input.Role,input.Action,reason,conditions,step,now,actor.Name,trace);
        ApplyWorkLink(path,link);
        ApplyWorkLink(WorkIssueKey(p,issue.Id),link);
        SaveIncident(p,item with {At=now,Revision=step,FollowUp=true},actor,"work-"+input.Action,
            "#"+issue.Number+" · "+reason,null);
        Save(receipt,new OperationsReceipt(digest,issue.Number));
        return new {issue.Number,repeated=false};
    }
}
