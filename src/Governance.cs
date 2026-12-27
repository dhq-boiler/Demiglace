record RoleAssignment(int Revision, Guid Builder, Guid Supervisor, Guid Judge);
record AgentSeat(Guid Owner, Guid Session, string Model, DateTimeOffset Expires);
record ChangeRoles(AgentSeat Builder, AgentSeat Supervisor, AgentSeat Judge);

sealed partial class Store
{
    static string RoleKey(Guid project, Guid issue) => $"governance/{project}/{issue}";
    ChangeRoles? Governance(Guid project, Guid issue) => Load<ChangeRoles>(RoleKey(project,issue));

    public object AssignedRoles(Guid project, Guid issue, Human actor)
    {
        Require(project,actor.Id,"manage");
        var item=GetIssue(project,issue);
        return new { item.Revision, roles=Governance(project,issue) };
    }

    AgentSeat Seat(Project project, Guid issue, Guid session, string permission,string duty)
    {
        var key=Load<ClientKey>(ClientPath(session));
        if(key==null || key.Id!=session || key.Project!=project.Id || key.Issue!=issue ||
            key.Scopes is not ["govern"] || string.IsNullOrEmpty(key.Model) ||
            !project.Members.TryGetValue(key.Owner,out var member) || !member.Allows(permission) ||
            member.Name!=key.Account || Load<Human>("user/"+key.Account) is not {} owner ||
            !Effective(key,owner)) throw new Denied(403);
        var rule=Agents(project.Id).Policies?.Find(r=>r.Agent==new IssueAgent(key.Owner,key.Name));
        if((key.AgentName!=null || rule!=null) && (key.AgentName!=key.Name || rule?.Permissions.Contains(duty)!=true))
            throw new Denied(403);
        return new(owner.Id,key.Id,key.Model,key.Expires);
    }

    ChangeRoles ResolveRoles(Project project, Guid issue, RoleAssignment assignment)
    {
        var builder=Seat(project,issue,assignment.Builder,"write","builder");
        var supervisor=Seat(project,issue,assignment.Supervisor,"write","supervisor");
        var judge=Seat(project,issue,assignment.Judge,"approve","judge");
        if(builder.Owner==supervisor.Owner || builder.Owner==judge.Owner || supervisor.Owner==judge.Owner)
            throw new Denied(403);
        return new(builder,supervisor,judge);
    }

    public Issue AssignRoles(Guid project, Guid issue, Human actor, RoleAssignment input)
    {
        var p=Require(project,actor.Id,"manage");
        var item=GetIssue(project,issue);
        if(item.Revision!=input.Revision) throw new Denied(409);
        var prior=Governance(project,issue);
        // A reopened or previously edited issue has no trustworthy history of who did the work.
        if(prior==null && (item.State!="open" || item.Revision!=1)) throw new Denied(409);
        var roles=ResolveRoles(p,issue,input);
        if(prior==roles) throw new Denied(409);
        if(item.Fields.Assignee is Guid person && person!=roles.Builder.Owner) throw new Denied(403);
        if(item.Fields.AgentName is string agent && (Client(roles.Builder.Session).Name!=agent ||
            !Agents(project).Items.Contains(new(roles.Builder.Owner,agent)))) throw new Denied(403);
        // Key rotation must never erase the original separation of duties.
        if(prior!=null && (prior.Builder.Owner!=roles.Builder.Owner ||
            prior.Supervisor.Owner!=roles.Supervisor.Owner || prior.Judge.Owner!=roles.Judge.Owner))
            throw new Denied(403);
        Save(RoleKey(project,issue),roles);
        int revision=checked(item.Revision+1);
        foreach(var (role,seat) in new[]{("builder",roles.Builder),("supervisor",roles.Supervisor),("judge",roles.Judge)})
            Log(project,actor.Id,"governance.assign",issue,
                $"v{revision} {role} owner={seat.Owner} session={seat.Session} model={seat.Model} expires={seat.Expires:O}");
        return PersistIssue(p,actor,item,item with {Revision=revision},"governance");
    }

    void CheckTransition(Guid project, Issue item, Human actor, Transition change, ClientKey? session)
    {
        var roles=Governance(project,item.Id);
        if(roles==null && session==null) return;
        if(roles==null || session==null) throw new Denied(403);
        var expected=change.Action switch
        {
            "start" => roles.Builder,
            "review" => roles.Supervisor,
            "return" => roles.Judge,
            // A quality decision requires the separate evidence gate (G05).
            _ => throw new Denied(403)
        };
        if(expected.Session!=session.Id || expected.Owner!=actor.Id) throw new Denied(403);
        var p=Require(project,actor.Id,"read");
        var current=ResolveRoles(p,item.Id,new(item.Revision,roles.Builder.Session,
            roles.Supervisor.Session,roles.Judge.Session));
        if(current!=roles) throw new Denied(403);
        if(change.Action!="return") RequireApprovedMandates(p,item.Id);
        if(change.Action=="review") RequireSubmission(p,item);
        Log(project,actor.Id,"governance."+change.Action,item.Id,
            $"v{item.Revision} session={expected.Session} model={expected.Model}");
    }
}
