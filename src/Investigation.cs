using System.Text.RegularExpressions;

record Investigator(Guid Id,string Model,string Digest)
{
    public void Validate()
    {
        if(Id==Guid.Empty || Model==null || Model.Contains("cloud") ||
           !Regex.IsMatch(Model,@"\A[a-z0-9][a-z0-9_.-]{0,47}:[a-z0-9_.-]{1,32}\z") ||
           Digest==null || !Regex.IsMatch(Digest,@"\A[0-9a-f]{64}\z")) throw new Denied(400);
    }
}

record Investigation(string Status,string? Hypothesis=null,string? Unknown=null,string? NextCheck=null)
{
    public void Validate()
    {
        string?[] fields=[Hypothesis,Unknown,NextCheck];
        if(Status=="reported")
        {
            if(fields.Any(s=>string.IsNullOrWhiteSpace(s) || s.Length>240 || s.Any(char.IsControl)))
                throw new Denied(400);
        }
        else if(Status is not ("timeout" or "invalid" or "changed" or "unavailable") ||
                fields.Any(s=>s!=null)) throw new Denied(400);
    }
}

sealed partial class Store
{
    object RegisterAgent(Terminal device,DeviceProbe probe,DateTimeOffset now)
    {
        var agent=probe.Command!.Agent;
        if(agent!=null)
        {
            agent.Validate();
            var key="investigator/"+agent.Id;
            if(Load<GuidRef>(key)!=null) throw new Denied(409);
            Save(key,new GuidRef(device.Id));
        }
        Save(TerminalKey(device.Id),device with {Agent=agent,Seen=now,Probe=probe with {Command=null}});
        Log(device.Project,null,agent==null?"ai.unregister":"ai.register",device.Id,
            $"{agent?.Id ?? device.Agent?.Id} {agent?.Model} {agent?.Digest}");
        return new {agent};
    }

    public object Agents(Guid project,Guid issue,int version,Guid user)
    {
        Require(project,user,"run");
        if(DeniesAi(project,issue) || !SaveFixture.SupportsAgent(Published(RecipeKey(project,issue),version).Recipe)) return Array.Empty<object>();
        return Devices(project).Ids.Select(Device).Where(t=>t.Revoked==null && t.Agent!=null)
            .Select(t=>new {t.Name,t.Agent}).ToArray();
    }
}
