using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record McpProjectGrant(Guid Project,string[] Scopes);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record McpProjectRequest(string Name,int? Minutes,McpProjectGrant[] Projects,bool NoExpiry=false);
record McpGroup(string Account,string Digest,Guid[] Clients);
record McpTarget(ClientKey Key,string Name);
record McpAccess(Human User,McpTarget[] Targets)
{
    public Principal Select(ref JsonElement input)
    {
        if(!input.TryGetProperty("project",out var field) || field.ValueKind!=JsonValueKind.String ||
            !field.TryGetGuid(out var project) || project==Guid.Empty)throw new Denied(400);
        var target=Targets.SingleOrDefault(x=>x.Key.Project==project)??throw new Denied(404);
        // A single-project operation still rejects arbitrary routing fields.
        input=JsonSerializer.SerializeToElement(input.EnumerateObject().Where(p=>p.Name!="project")
            .ToDictionary(p=>p.Name,p=>p.Value));
        return new(User,target.Key);
    }
}

sealed partial class Store
{
    static string McpPath(Guid group)=>"mcp-group/"+group;

    static string[] McpScopes(Grant grant)
    {
        var scopes=new List<string>{"read"};
        if(grant.Allows("run"))scopes.Add("run");
        if(grant.Allows("write"))scopes.Add("evidence");
        return scopes.ToArray();
    }

    public object McpProjects(Guid current,Human actor)
    {
        Require(current,actor.Id,"read");
        var result=new List<object>();
        foreach(var id in Index(actor.Id))
        {
            var p=Load<Project>($"project/{id}");
            if(p!=null && p.Members.TryGetValue(actor.Id,out var grant) && grant.Allows("read") &&
                !AiControl(id).Stopped)
                result.Add(new {id,p.Name,scopes=McpScopes(grant)});
        }
        return result;
    }

    public object IssueMcpGroup(Guid current,Human actor,McpProjectRequest input,bool features=false)
    {
        if(features)McpOwner(current,actor.Id); else Require(current,actor.Id,"read");
        bool ValidScopes(string[] scopes)=>features ? McpFeature.Valid(scopes) :
            scopes is {Length:>=1 and <=3} && scopes.Contains("read") && scopes.All(s=>s is "read" or "run" or "evidence");
        if(input.Projects is not {Length:>=1 and <=16} grants || !features && grants.Length<2 ||
            grants.Any(g=>g==null || g.Project==Guid.Empty || g.Scopes==null || !ValidScopes(g.Scopes)) ||
            !grants.Any(g=>g.Project==current) || grants.DistinctBy(g=>g.Project).Count()!=grants.Length)
            throw new Denied(400);
        var group=Guid.NewGuid();
        var token=$"dg2.{group:N}.{Convert.ToHexString(RandomNumberGenerator.GetBytes(32))}";
        // Only the group has a bearer credential. Per-project IDs keep replay ownership,
        // the key limit and invalidation in the existing project transaction.
        var clients=grants.Select(g=>CreateClient(g.Project,actor,new(input.Name,g.Scopes,input.Minutes,NoExpiry:input.NoExpiry),
            Guid.NewGuid(),"",group)).ToArray();
        Save(McpPath(group),new McpGroup(actor.Name,Hash(Encoding.UTF8.GetBytes(token)),clients.Select(c=>c.Id).ToArray()));
        return new {token,client=clients.Single(c=>c.Project==current).Summary()};
    }

    public void RevokeMcpGroup(Guid project,Human actor,Guid id)
    {
        McpOwner(project,actor.Id);
        if(!ClientList(project,actor.Id).Items.Contains(id) || Client(id).McpGroup is not Guid group ||
            Load<McpGroup>(McpPath(group)) is not {} record || !record.Clients.Contains(id))throw new Denied(404);
        foreach(var key in record.Clients)
        {
            var client=Client(key);
            if(client.Owner!=actor.Id || client.McpGroup!=group)throw new Denied(404);
            Invalidate(client,actor.Id);
        }
    }

    public McpAccess VerifyMcpGroup(string header)
    {
        var token=header[7..];
        var parts=token.Split('.');
        if(parts.Length!=3 || !Guid.TryParseExact(parts[1],"N",out var group) ||
            Load<McpGroup>(McpPath(group)) is not {} record ||
            !CryptographicOperations.FixedTimeEquals(Convert.FromHexString(record.Digest),
                SHA256.HashData(Encoding.UTF8.GetBytes(token))))throw new Denied(401);
        var user=Load<Human>("user/"+record.Account)??throw new Denied(401);
        var targets=new List<McpTarget>();
        foreach(var id in record.Clients)
        {
            var c=Client(id);
            if(c.McpGroup!=group || !Effective(c,user))continue;
            var p=Load<Project>($"project/{c.Project}");
            if(p==null || !p.Members.TryGetValue(user.Id,out var grant) || (c.FeatureKey
                ? !McpFeature.Valid(c.Scopes,grant) || !(grant.Allows("read") || grant.Allows("audit"))
                : !grant.Allows("read") || c.Scopes.Except(McpScopes(grant)).Any()) ||
                AiControl(c.Project).Stopped)continue;
            targets.Add(new(c,p.Name));
        }
        if(targets.Count==0)throw new Denied(401);
        return new(user,targets.ToArray());
    }

    public object ListMcpProjects(McpAccess access,JsonElement input)
    {
        if(input.EnumerateObject().Any())throw new Denied(400);
        foreach(var (key,_) in access.Targets)
            Log(key.Project,access.User.Id,"mcp.list_projects",key.Id,$"{key.Name} {key.Id} HTTP 200");
        return new {projects=access.Targets.Select(t=>new {id=t.Key.Project,t.Name,t.Key.Scopes,expires=t.Key.Expiration()}).ToArray()};
    }
}
