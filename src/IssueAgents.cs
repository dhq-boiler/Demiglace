record IssueAgent(Guid Owner,string Name);
record AgentPolicy(IssueAgent Agent,string[] Permissions,Guid? ExplanationTerm=null);
record AgentUpdate(int Revision,Guid Owner,string Name,string[] Permissions,bool Remove=false);
record IssueAgents(List<IssueAgent> Items,int Revision=0,List<AgentPolicy>? Policies=null);
record AgentRegistration(string Name,bool Remove=false);

sealed partial class Store
{
    static string AgentsKey(Guid project)=>$"issue-agents/{project}";
    IssueAgents Agents(Guid project)=>Load<IssueAgents>(AgentsKey(project))??new([]);

    bool CanOwnAgent(Project p,Guid owner)=>p.Members.TryGetValue(owner,out var m) &&
        m.Allows("read") && m.Allows("write") && Load<Human>("user/"+m.Name) is {Digest.Length:>0} user &&
        user.Id==owner;

    static string[] AgentPermissions(Grant grant)
    {
        var permissions=new List<string>{"read","observe","impact","explain","inspect","translate"};
        if(grant.Allows("run"))permissions.Add("run");
        if(grant.Allows("write"))permissions.AddRange(["evidence","builder","supervisor","dispatch","handoff"]);
        if(grant.Allows("approve"))permissions.Add("judge");
        return permissions.ToArray();
    }

    public object AgentDirectory(Guid project,Human actor,bool mine)
    {
        var p=Require(project,actor.Id,mine?"read":"manage");
        var agents=Agents(project);
        var owners=p.Members.Where(pair=>(!mine || pair.Key==actor.Id) && pair.Value.Allows("read") &&
            Load<Human>("user/"+pair.Value.Name) is {Digest.Length:>0} user && user.Id==pair.Key)
            .Select(pair=>new {id=pair.Key,account=pair.Value.Name,permissions=AgentPermissions(pair.Value)}).ToArray();
        var triage=TagTriageFor(project);
        var items=agents.Items.Where(a=>!mine || a.Owner==actor.Id).Select(a=>{
            var rule=agents.Policies?.Find(r=>r.Agent==a);
            return new {a.Owner,a.Name,account=p.Members.GetValueOrDefault(a.Owner)?.Name,
                managed=rule!=null,permissions=mine && triage.Enabled && rule?.Permissions.Contains("read")==true &&
                    triage.Targets.Contains(AssigneeKey(a.Owner,a.Name)) ? rule.Permissions.Append("triage").ToArray() : rule?.Permissions??[]};
        }).Where(a=>!mine || a.managed);
        return new {agents.Revision,owners,items=items.ToArray()};
    }

    public object UpdateAgent(Guid project,Human actor,AgentUpdate edit)
    {
        Require(project,actor.Id,"manage");
        if(!ValidName(edit.Name??"") || edit.Permissions==null)throw new Denied(400);
        var agents=Agents(project);
        if(edit.Revision!=agents.Revision)throw new Denied(409);
        var agent=new IssueAgent(edit.Owner,edit.Name!);
        var rules=agents.Policies??[];
        rules.RemoveAll(r=>r.Agent==agent);
        if(edit.Remove)
        {
            if(!agents.Items.Remove(agent))throw new Denied(404);
        }
        else
        {
            var p=Require(project,edit.Owner,"read");
            var grant=p.Members[edit.Owner];
            if(Load<Human>("user/"+grant.Name) is not {Digest.Length:>0} user || user.Id!=edit.Owner)
                throw new Denied(403);
            var allowed=AgentPermissions(grant);
            if(edit.Permissions.Any(x=>x is "dispatch" or "handoff") &&
                (edit.Permissions.Except(["dispatch","handoff"]).Any() || edit.Name=="demiglace-pmo"))throw new Denied(400);
            if(edit.Permissions.Except(allowed).Any())throw new Denied(403);
            foreach(var scope in edit.Permissions.Where(x=>x is "impact" or "explain" or "inspect" or "translate"))
            {
                if(edit.Permissions.Length!=1)throw new Denied(400);
                if(rules.Any(r=>r.Permissions.Contains(scope)))throw new Denied(409);
            }
            if(edit.Permissions.Distinct().Count()!=edit.Permissions.Length ||
               edit.Permissions.Any(x=>x is "run" or "evidence") && !edit.Permissions.Contains("read") ||
               edit.Permissions.Count(x=>x is "builder" or "supervisor" or "judge")>1)throw new Denied(400);
            if(!agents.Items.Contains(agent))
            {
                if(agents.Items.Count>=128)throw new Denied(409);
                agents.Items.Add(agent);
            }
            rules.Add(new(agent,edit.Permissions,edit.Permissions.Contains("explain")?Guid.NewGuid():null));
        }
        foreach(var id in ClientList(project,edit.Owner).Items)
        {
            var key=Client(id);
            if(key.AgentName==agent.Name)Invalidate(key,actor.Id);
        }
        ChangeList(project);
        Save(AgentsKey(project),agents with {Revision=checked(agents.Revision+1),Policies=rules});
        RetireModerator(project,agent);
        if(FollowupRegistration(project).Builder==agent)RetireFollowups(project,actor.Id);
        if(edit.Remove || !edit.Permissions.Contains("translate"))RetireAutoTranslator(project,actor.Id,agent.Owner,agent.Name);
        if(edit.Remove || !edit.Permissions.Contains("read"))RetireTagTriager(project,actor.Id,agent.Owner,agent.Name);
        Log(project,actor.Id,edit.Remove?"agent.retire":"agent.permissions",edit.Owner,
            edit.Remove?agent.Name:$"{agent.Name} [{string.Join(',',edit.Permissions)}]");
        return AgentDirectory(project,actor,false);
    }

    void ResetAgentPermissions(Guid project,Guid owner,Guid actor)
    {
        var agents=Agents(project);
        if(agents.Policies==null || !agents.Policies.Any(r=>r.Agent.Owner==owner))return;
        var rules=agents.Policies.Select(r=>r.Agent.Owner==owner?r with {Permissions=[]}:r).ToList();
        RetireAutoTranslator(project,actor,owner);
        if(FollowupRegistration(project).Builder?.Owner==owner)RetireFollowups(project,actor);
        ChangeList(project);
        Save(AgentsKey(project),agents with {Revision=checked(agents.Revision+1),Policies=rules});
        Log(project,actor,"agent.reset",owner,"");
    }

    public object RegisterAgent(Guid project,Human actor,AgentRegistration edit)
    {
        var p=Require(project,actor.Id,"write");
        if(!CanOwnAgent(p,actor.Id)) throw new Denied(403);
        if(!ValidName(edit.Name??"")) throw new Denied(400);
        var agent=new IssueAgent(actor.Id,edit.Name!);
        var agents=Agents(project);
        if(edit.Remove)
        {
            if(agents.Policies?.Any(r=>r.Agent==agent)==true)throw new Denied(403);
            if(!agents.Items.Remove(agent)) throw new Denied(404);
        }
        else
        {
            if(agents.Items.Contains(agent) || agents.Items.Count>=128) throw new Denied(409);
            agents.Items.Add(agent);
        }
        ChangeList(project);
        Save(AgentsKey(project),agents with {Revision=checked(agents.Revision+1)});
        RetireModerator(project,agent);
        Log(project,actor.Id,edit.Remove?"agent.remove":"agent.register",project,agent.Name);
        return new {agent.Owner,agent.Name,account=actor.Name};
    }
}
