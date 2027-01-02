using System.Security.Cryptography;
using System.Text;

record ClientRequest(string Name,string[] Scopes,int? Minutes,Guid? Batch=null,Guid? Run=null,
    Guid? Issue=null,string? Model=null,string? AgentName=null,bool NoExpiry=false);
record ClientKey(Guid Id,Guid Project,Guid Owner,string Account,string Name,string[] Scopes,
    DateTimeOffset Expires,Guid? Batch,Guid? Run,string Digest,string Credential,DateTimeOffset? Revoked=null,
    Guid? Issue=null,string? Model=null,string? AgentName=null,int? HandoffRevision=null,Guid? ModerationTerm=null,
    int? TriageRevision=null,Guid? McpGroup=null)
{
    [System.Text.Json.Serialization.JsonIgnore]
    public bool FeatureKey => McpGroup!=null && Scopes.Any(s=>s.Contains(':'));

    // Keep the stored deadline non-nullable so a missing legacy field still expires by default.
    public DateTimeOffset? Expiration()=>Expires==DateTimeOffset.MaxValue?null:Expires;

    public object Summary()=>FeatureKey
        ? new {Id, Name, Scopes, Expires=Expiration(), Batch, Run, Revoked, Issue, Model, AgentName, McpGroup,
            features = Scopes.Select(s=>McpFeature.ById[s.Split(':')[0]]).Select(f=>new {f.Id,f.Ja,f.En}).ToArray()}
        : McpGroup==null
        ? new {Id,Name,Scopes,Expires=Expiration(),Batch,Run,Revoked,Issue,Model,AgentName}
        : new {Id,Name,Scopes,Expires=Expiration(),Batch,Run,Revoked,Issue,Model,AgentName,McpGroup};
}
record ClientIds(List<Guid> Items);
record Principal(Human User,ClientKey Client);

sealed partial class Store
{
    static string ClientPath(Guid id)=>"client/"+id;
    static string ClientIndex(Guid project,Guid user)=>$"delegations/{project}/{user}";
    ClientKey Client(Guid id)=>Load<ClientKey>(ClientPath(id))??throw new Denied(401);
    ClientIds ClientList(Guid project,Guid user)=>Load<ClientIds>(ClientIndex(project,user))??new([]);

    public object IssueClient(Guid project,Human actor,ClientRequest input)
    {
        var key=Guid.NewGuid();
        var token=$"dg1.{key:N}.{Convert.ToHexString(RandomNumberGenerator.GetBytes(32))}";
        var client=CreateClient(project,actor,input,key,Hash(Encoding.UTF8.GetBytes(token)),null);
        return new {token,client=client.Summary()};
    }

    ClientKey CreateClient(Guid project,Human actor,ClientRequest input,Guid key,string digest,Guid? group)
    {
        bool features=group!=null && input.Scopes.Any(s=>s?.Contains(':')==true);
        var grant=features?McpOwner(project,actor.Id):Require(project,actor.Id,"read").Members[actor.Id];
        if(AiControl(project).Stopped)throw new Denied(409);
        if(features)
        {
            if(!ValidName(input.Name??"") || !McpFeature.Valid(input.Scopes) ||
                (input.NoExpiry ? input.Minutes!=null : input.Minutes is null or <1 or >1440)) throw new Denied(400);
            if(!McpFeature.Valid(input.Scopes,grant) || input.AgentName!=null ||
                Agents(project).Policies?.Any(r=>r.Agent==new IssueAgent(actor.Id,input.Name!))==true)
                throw new Denied(403);
            return SaveClient(project,actor,input,key,digest,group,grant,null,null,null);
        }
        if(!ValidName(input.Name??"") ||
            input.Scopes is not {Length:>0 and <=3} ||
            input.Scopes.Except(["read","run","evidence","observe","govern","impact","explain","inspect","translate","dispatch","handoff","moderate","triage"]).Any() ||
            input.Scopes.Distinct().Count()!=input.Scopes.Length) throw new Denied(400);
        bool govern=input.Scopes.Contains("govern");
        var rule=Agents(project).Policies?.Find(r=>r.Agent==new IssueAgent(actor.Id,input.Name!));
        if(input.NoExpiry)
        {
            if(input.Minutes!=null || input.AgentName!=null || rule!=null ||
                input.Scopes.Any(s=>s is not ("read" or "run" or "evidence")))
                throw new Denied(400);
        }
        else if(input.Minutes is null or <1 or >1440)throw new Denied(400);
        Guid? moderation=null;
        int? triageRevision=null;
        if(input.Scopes.Contains("triage"))
        {
            if(rule==null || input.AgentName!=input.Name || !grant.Allows("write"))throw new Denied(403);
            if(input.Scopes.Length!=1 || input.Batch!=null || input.Run!=null ||
                input.Model!=null || input.Issue is not Guid target)throw new Denied(400);
            triageRevision=RequireTriageIssue(project,actor.Id,rule.Agent.Name,target,out _,out _);
        }
        else if(input.Scopes.Contains("moderate"))
        {
            if(input.AgentName!=input.Name || input.Scopes.Length!=1 || input.Batch!=null || input.Run!=null)
                throw new Denied(403);
            moderation=ModeratorTerm(Require(project,actor.Id,"read"),actor.Id,input.AgentName)??throw new Denied(403);
        }
        else if(input.AgentName!=null || rule!=null)
        {
            if(rule==null || input.AgentName!=input.Name || (govern
                ? !rule.Permissions.Any(x=>x is "builder" or "supervisor" or "judge")
                : input.Scopes.Except(rule.Permissions).Any()))throw new Denied(403);
        }
        var handoff=input.Scopes.Contains("handoff");
        if(!govern && (!handoff && triageRevision==null && input.Issue!=null || input.Model!=null))throw new Denied(400);
        int? handoffRevision=null;
        if(handoff)
        {
            if(rule==null || input.AgentName==null || !grant.Allows("write"))throw new Denied(403);
            if(input.Scopes.Length!=1 || input.Batch!=null || input.Run!=null || input.Issue is not Guid target)throw new Denied(400);
            var p=Require(project,actor.Id,"write");
            var item=AssignedForHandoff(p,rule.Agent,target);
            var policy=Handoffs(project);
            if(!policy.Edges.Any(e=>e.Type==item.Fields.Type && e.From==AssigneeKey(item.Fields)))throw new Denied(409);
            handoffRevision=policy.Revision;
        }
        else if(govern)
        {
            if(input.Scopes.Length!=1 || input.Batch!=null || input.Run!=null || input.Issue is not Guid issue ||
                !System.Text.RegularExpressions.Regex.IsMatch(input.Model??"", @"\A[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,79}\z"))
                throw new Denied(400);
            if(!grant.Allows("write") && !grant.Allows("approve")) throw new Denied(403);
            GetIssue(project,issue);
        }
        else if(input.Scopes.Any(x=>x is "impact" or "explain" or "inspect" or "translate" or "dispatch"))
        {
            if(rule==null || input.AgentName==null)throw new Denied(403);
            if(input.Scopes.Length!=1 || input.Batch!=null || input.Run!=null)throw new Denied(400);
        }
        else if(input.Scopes.Contains("observe"))
        {
            if(input.Scopes.Length!=1 || input.Batch==null || input.Run==null) throw new Denied(400);
            var b=Batch(input.Batch.Value);
            if(b.Project!=project || b.Runs.All(r=>r.Id!=input.Run)) throw new Denied(404);
        }
        else if(moderation==null && triageRevision==null && (input.Batch!=null || input.Run!=null || !input.Scopes.Contains("read"))) throw new Denied(400);
        if((input.Scopes.Contains("run") && !grant.Allows("run")) ||
           (input.Scopes.Contains("evidence") && !grant.Allows("write"))) throw new Denied(403);
        return SaveClient(project,actor,input,key,digest,group,grant,handoffRevision,moderation,triageRevision);
    }

    ClientKey SaveClient(Guid project,Human actor,ClientRequest input,Guid key,string digest,Guid? group,
        Grant grant,int? handoffRevision,Guid? moderation,int? triageRevision)
    {
        var expires=input.NoExpiry?DateTimeOffset.MaxValue:DateTimeOffset.UtcNow.AddMinutes(input.Minutes.GetValueOrDefault());
        if(grant.Until is {} until && expires>until) expires=until;
        var ids=ClientList(project,actor.Id);
        ids.Items.RemoveAll(id=>!Effective(Client(id),actor));
        if(ids.Items.Count>=16) throw new Denied(409);
        var client=new ClientKey(key,project,actor.Id,actor.Name,input.Name!,input.Scopes,expires,
            input.Batch,input.Run,digest,actor.Digest,Issue:input.Issue,Model:input.Model,AgentName:input.AgentName,HandoffRevision:handoffRevision,ModerationTerm:moderation,TriageRevision:triageRevision,McpGroup:group);
        ids.Items.Add(key);
        Save(ClientPath(key),client);
        Save(ClientIndex(project,actor.Id),ids);
        Log(project,actor.Id,"client.issue",key,$"{client.Name} {string.Join(',',client.Scopes)} {client.Expiration()?.ToString("O")??"no-expiry"} {input.Run}");
        return client;
    }

    public object Clients(Guid project,Human actor)
    {
        McpOwner(project,actor.Id);
        return ClientList(project,actor.Id).Items.Select(Client)
            .Where(c=>Effective(c,actor)).Select(c=>c.Summary()).ToArray();
    }

    static bool Effective(ClientKey c,Human user)=>c.Owner==user.Id && c.Revoked==null &&
        c.Expires>DateTimeOffset.UtcNow && user.Digest.Length>0 && c.Credential==user.Digest;

    public void RevokeClient(Guid project,Human actor,Guid id)
    {
        McpOwner(project,actor.Id);
        if(!ClientList(project,actor.Id).Items.Contains(id)) throw new Denied(404);
        Invalidate(Client(id),actor.Id);
    }

    void Invalidate(ClientKey c,Guid? actor)
    {
        if(c.Revoked!=null) return;
        Save(ClientPath(c.Id),c with {Revoked=DateTimeOffset.UtcNow});
        Log(c.Project,actor,"client.revoke",c.Id,c.Name);
    }

    void InvalidateClients(Guid project,Guid user,Guid actor)
    {
        foreach(var id in ClientList(project,user).Items) Invalidate(Client(id),actor);
        Save(ClientIndex(project,user),new ClientIds([]));
    }

    public void ResetClients()
    {
        BeginAccess();
        Save(MonitorEpoch,new GuidRef(Guid.NewGuid()));
        foreach(var key in Keys("client").ToArray())
            Invalidate(Load<ClientKey>(key)!,null);
        FinishAccess();
    }

    public Principal VerifyClient(string header)
    {
        if(!header.StartsWith("Bearer dg1.",StringComparison.OrdinalIgnoreCase)) throw new Denied(401);
        var token=header[7..];
        var parts=token.Split('.');
        if(parts.Length!=3 || !Guid.TryParseExact(parts[1],"N",out var key)) throw new Denied(401);
        var c=Client(key);
        if(c.McpGroup!=null || !CryptographicOperations.FixedTimeEquals(Convert.FromHexString(c.Digest),
                SHA256.HashData(Encoding.UTF8.GetBytes(token)))) throw new Denied(401);
        var user=Load<Human>("user/"+c.Account);
        if(user==null || !Effective(c,user)) throw new Denied(401);
        Require(c.Project,user.Id,"read");
        if(AiControl(c.Project).Stopped)throw new Denied(403);
        return new(user,c);
    }
}

static partial class AccessApi
{
    static void MapDelegation(RouteGroupBuilder group)
    {
        group.MapGet("/{id:guid}/automation",(HttpContext c,Guid id)=>Results.Ok(Db(c).ReadControl(id,Actor(c))));
        group.MapPost("/{id:guid}/automation",(HttpContext c,Guid id,AutomationChange change)=>
            Results.Ok(Db(c).ChangeControl(id,Actor(c),change)));
        var routes=group.MapGroup("/{id:guid}/clients");
        routes.MapGet("/mcp-permissions",(HttpContext c,Guid id)=>Results.Ok(Db(c).McpPermissionOptions(id,Actor(c))));
        routes.MapPost("/mcp-permissions",(HttpContext c,Guid id,System.Text.Json.JsonElement input)=>
            Results.Ok(Db(c).IssueMcpPermissions(id,Actor(c),input)));
        routes.MapGet("/mcp-projects",(HttpContext c,Guid id)=>Results.Ok(Db(c).McpProjects(id,Actor(c))));
        routes.MapPost("/mcp-projects",(HttpContext c,Guid id,McpProjectRequest input)=>
            Results.Ok(Db(c).IssueMcpGroup(id,Actor(c),input)));
        routes.MapDelete("/{client:guid}/mcp-group",(HttpContext c,Guid id,Guid client)=>{
            Db(c).RevokeMcpGroup(id,Actor(c),client);
            return Results.NoContent();
        });
        routes.MapGet("/",(HttpContext c,Guid id)=>Results.Ok(Db(c).Clients(id,Actor(c))));
        routes.MapPost("/",(HttpContext c,Guid id,ClientRequest body)=>Results.Ok(Db(c).IssueClient(id,Actor(c),body)));
        routes.MapDelete("/{client:guid}",(HttpContext c,Guid id,Guid client)=>{
            Db(c).RevokeClient(id,Actor(c),client);
            return Results.NoContent();
        });
    }
}
