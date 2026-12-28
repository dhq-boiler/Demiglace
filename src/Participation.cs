record JoinGate(int Revision,Guid? Code);
[System.Text.Json.Serialization.JsonUnmappedMemberHandling(System.Text.Json.Serialization.JsonUnmappedMemberHandling.Disallow)]
record JoinSwitch(int Revision,bool Open);
[System.Text.Json.Serialization.JsonUnmappedMemberHandling(System.Text.Json.Serialization.JsonUnmappedMemberHandling.Disallow)]
record JoinSubmission(Guid Code,string[] Roles,string Purpose);
[System.Text.Json.Serialization.JsonUnmappedMemberHandling(System.Text.Json.Serialization.JsonUnmappedMemberHandling.Disallow)]
record JoinDecision(int Revision,string Action,string Reason,string[]? Roles=null,string[]? Sensitive=null,DateTimeOffset? Until=null);
[System.Text.Json.Serialization.JsonUnmappedMemberHandling(System.Text.Json.Serialization.JsonUnmappedMemberHandling.Disallow)]
record JoinConfirmation(int Revision);
record JoinEvent(DateTimeOffset At,string Actor,string Action,string Reason);
record JoinOffer(Guid Owner,Guid Term,string[] Roles,string[] Sensitive,DateTimeOffset Until);
record Participation(Guid Id,Guid Project,Guid User,string Account,string[] Requested,string Purpose,
    int Gate,JoinEvent[] Events,string State="pending",JoinOffer? Offer=null);

sealed partial class Store
{
    static string JoinKey(Guid id)=>"join-request/"+id;
    static string JoinStamp(Guid project,Guid user)=>$"join-stamp/{project}/{user}";
    JoinGate Intake(Guid p)=>Load<JoinGate>("join-gate/"+p)??new(0,null);
    static string JoinIndex(Guid id,bool mine)=>mine?"join-user/"+id:"join-project/"+id;
    Participation Invitation(Guid id)=>Load<Participation>(JoinKey(id))??throw new Denied(404);
    static readonly string[] JoinRoles=[..Roles,"legislate","audit","pm","po"];

    public object SwitchIntake(Guid id,Human actor,JoinSwitch input)
    {
        Require(id,actor.Id,"po");
        var gate=Intake(id);
        if(gate.Revision!=input.Revision || input.Open==gate.Code.HasValue)throw new Denied(409);
        var next=new JoinGate(checked(gate.Revision+1),input.Open?Guid.NewGuid():null);
        if(next.Code is Guid code)Save("join-code/"+code,new GuidRef(id));
        Save("join-gate/"+id,next);
        Log(id,actor.Id,input.Open?"participation.open":"participation.close",id,"v"+next.Revision);
        return next;
    }

    static string[] Assignable(Grant g)=>JoinRoles.Where(role=>role switch {
        "audit"=>g.Allows("manage"),
        "po" or "pm"=>g.Allows("manage") && g.Allows(role),
        _=>g.Allows(role)
    }).ToArray();

    static bool WithinAuthority(Grant g,JoinOffer offer)=>offer.Until>DateTimeOffset.UtcNow &&
        (g.Until==null || offer.Until<=g.Until) && !offer.Roles.Except(Assignable(g)).Any() &&
        !offer.Sensitive.Except(g.Sensitive).Any();

    void SupersedeParticipation(Guid project,Guid user)
    {
        // Removing a separate invitation must not restore a previously approved request.
        if(Load<GuidRef>($"join-last/{project}/{user}") is not {} last)return;
        var request=Invitation(last.Id);
        if(request.State is "pending" or "approved")Save(JoinKey(request.Id),request with {State="invalid"});
    }

    string ParticipationState(Project p,Participation request)
    {
        var current=p.Members.GetValueOrDefault(request.User);
        if(request.State=="joined")
            return current is {Pending:false,Current:true} && Load<GuidRef>(JoinStamp(p.Id,request.User))?.Id==request.Id
                ?"joined":"ended";
        if(request.State is not ("pending" or "approved"))return request.State;
        if(current?.Current==true || Intake(p.Id).Revision!=request.Gate ||
            Load<Human>("user/"+request.Account) is not {Digest.Length:>0} h || h.Id!=request.User)return "invalid";
        if(request.Offer is {} offer)
        {
            if(offer.Until<=DateTimeOffset.UtcNow)return "expired";
            if(!DocumentReviewer(p,offer.Owner,"po") || TermFor(p.Id,offer.Owner,"access-owner")!=offer.Term ||
                !WithinAuthority(p.Members[offer.Owner],offer))return "invalid";
        }
        return request.State;
    }

    object ParticipationView(Project p,Participation r,bool mine)
    {
        var state=ParticipationState(p,r);
        var grant=r.Offer;
        return new {r.Id,r.Account,r.Requested,r.Purpose,r.Events,state,revision=r.Events.Length,
            project=mine && state is ("approved" or "joined")?p.Name:null,
            offer=grant==null?null:new {grant.Roles,grant.Sensitive,grant.Until}};
    }

    public object ParticipationList(Human actor,Guid? project,int offset)
    {
        if(offset<0)throw new Denied(400);
        var p=project is Guid id?Require(id,actor.Id,"po"):null;
        var source=Load<List<Guid>>(JoinIndex(project??actor.Id,p==null))??[];
        var rows=source.AsEnumerable().Reverse().Skip(offset).Take(25).Select(key=>{
            var r=Invitation(key);
            if(p!=null?r.Project!=p.Id:r.User!=actor.Id)throw new Denied(404);
            return ParticipationView(p??Load<Project>("project/"+r.Project)!,r,p==null);
        }).ToArray();
        var grant=p?.Members[actor.Id];
        return new {items=rows,more=source.Count-offset>rows.Length,gate=p==null?null:Intake(p.Id),
            roles=grant==null?JoinRoles:Assignable(grant),sensitive=grant?.Sensitive,until=grant?.Until};
    }

    public object ApplyToJoin(Human actor,JoinSubmission input)
    {
        var project=Load<GuidRef>("join-code/"+input.Code)?.Id??throw new Denied(404);
        var gate=Intake(project);
        if(gate.Code!=input.Code)throw new Denied(404);
        var p=Load<Project>("project/"+project)??throw new Denied(404);
        if(p.Members.GetValueOrDefault(actor.Id)?.Current==true)throw new Denied(409);
        if(input.Roles is not {Length:>0 and <=9} || input.Roles.Distinct().Count()!=input.Roles.Length ||
            input.Roles.Except(JoinRoles).Any() || input.Roles.Contains("audit") && input.Roles.Length!=1 ||
            string.IsNullOrWhiteSpace(input.Purpose) || input.Purpose.Length>500)throw new Denied(400);
        var key=$"join-last/{project}/{actor.Id}";
        if(Load<GuidRef>(key) is {} prior && ParticipationState(p,Invitation(prior.Id)) is "pending" or "approved")
            throw new Denied(409);
        var r=new Participation(Guid.NewGuid(),project,actor.Id,actor.Name,input.Roles,input.Purpose.Trim(),gate.Revision,
            [new(DateTimeOffset.UtcNow,actor.Name,"pending","")]);
        foreach(var index in new[]{JoinIndex(project,false),JoinIndex(actor.Id,true)})
        {
            var ids=Load<List<Guid>>(index)??[];
            if(ids.Count>=4096)throw new Denied(409);
            ids.Add(r.Id);
            Save(index,ids);
        }
        Save(key,new GuidRef(r.Id));
        Save(JoinKey(r.Id),r);
        Log(project,actor.Id,"participation.pending",r.Id);
        return ParticipationView(p,r,true);
    }

    public object DecideParticipation(Human actor,Guid request,int revision,string action,Guid? project=null,JoinDecision? edit=null)
    {
        var p=project is Guid id?Require(id,actor.Id,"po"):null;
        var r=Invitation(request);
        if(p!=null?r.Project!=p.Id:r.User!=actor.Id)throw new Denied(404);
        p??=Load<Project>("project/"+r.Project)??throw new Denied(404);
        if(edit!=null && actor.Id==r.User)throw new Denied(403);
        if(revision!=r.Events.Length)throw new Denied(409);
        var state=ParticipationState(p,r);
        var reason=edit?.Reason?.Trim()??"";
        if(edit!=null && (reason.Length is 0 or >500 || action is not ("approved" or "returned" or "rejected" or "revoked")))
            throw new Denied(400);
        switch(action)
        {
            case "approved" when state=="pending" && edit!=null:
                if(edit.Roles is not {Length:>0 and <=9} || edit.Roles.Distinct().Count()!=edit.Roles.Length ||
                    edit.Sensitive is not {Length:<=3} || edit.Sensitive.Distinct().Count()!=edit.Sensitive.Length ||
                    edit.Roles.Contains("audit") && (edit.Roles.Length!=1 || edit.Sensitive.Length!=0) ||
                    edit.Sensitive.Length>0 && !edit.Roles.Intersect(["read","write","run","approve"]).Any() ||
                    edit.Until is not {} until || until<=DateTimeOffset.UtcNow)throw new Denied(400);
                var offer=new JoinOffer(actor.Id,TermFor(p.Id,actor.Id,"access-owner"),edit.Roles,edit.Sensitive,until.ToUniversalTime());
                if(edit.Roles.Except(r.Requested).Any() || !WithinAuthority(p.Members[actor.Id],offer))throw new Denied(403);
                r=r with {Offer=offer};
                break;
            case "returned" or "rejected" when state=="pending" && edit!=null:
            case "withdrawn" when state is "pending" or "approved" && edit==null:
            case "revoked" when state=="approved" && edit!=null:
                break;
            case "joined" when state=="approved" && edit==null:
                var a=r.Offer!;
                Record(p,actor.Id,r.User,"accept",new Grant(actor.Name,a.Roles,a.Sensitive,a.Until,false));
                Save(JoinStamp(p.Id,r.User),new GuidRef(r.Id));
                break;
            case "revoked" when state=="joined" && edit!=null:
                Record(p,actor.Id,r.User,"revoke",null);
                break;
            default: throw new Denied(409);
        }
        r=r with {State=action,Events=[..r.Events,new JoinEvent(DateTimeOffset.UtcNow,actor.Name,action,reason)]};
        Save(JoinKey(r.Id),r);
        Log(p.Id,actor.Id,"participation."+action,r.Id,reason);
        return ParticipationView(p,r,project==null);
    }
}

static partial class AccessApi
{
    static void MapParticipation(RouteGroupBuilder group)
    {
        group.MapGet("/join-requests",(HttpContext c,int offset=0)=>Results.Ok(Db(c).ParticipationList(Actor(c),null,offset)));
        group.MapPost("/join-requests",(HttpContext c,JoinSubmission input)=>Results.Ok(Db(c).ApplyToJoin(Actor(c),input)));
        foreach(var operation in new[]{"withdrawn","joined"})
            group.MapPost("/join-requests/{request:guid}/"+operation,(HttpContext c,Guid request,JoinConfirmation input)=>
                Results.Ok(Db(c).DecideParticipation(Actor(c),request,input.Revision,operation)));
        group.MapGet("/{id:guid}/join-requests",(HttpContext c,Guid id,int offset=0)=>Results.Ok(Db(c).ParticipationList(Actor(c),id,offset)));
        group.MapPut("/{id:guid}/join-gate",(HttpContext c,Guid id,JoinSwitch input)=>Results.Ok(Db(c).SwitchIntake(id,Actor(c),input)));
        group.MapPost("/{id:guid}/join-requests/{request:guid}",(HttpContext c,Guid id,Guid request,JoinDecision edit)=>
            Results.Ok(Db(c).DecideParticipation(Actor(c),request,edit.Revision,edit.Action,id,edit)));
    }
}
