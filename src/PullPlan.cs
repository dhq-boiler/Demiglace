record PullPlanEdit(string Url,Guid Poll,int Revision,string Action,string? Agent=null,
    bool Clean=false,int? Rank=null,string? After=null,string[]? Paths=null,string[]? Confirmed=null,string? Reason=null);
record PullAssignment(Guid Owner,string? Agent,string Repository,string Branch,string Commit,bool Stopped,string[]? Paths=null);
record PullPlan(string Id,string Target,int Revision=0,int? Rank=null,string? After=null,
    PullAssignment? Assignment=null,Guid[]? Contributors=null);

sealed partial class Store
{
    static string PlansKey(Guid project)=>$"pull-plans/{project}";
    Dictionary<string,PullPlan> PullPlans(Guid project)=>Load<Dictionary<string,PullPlan>>(PlansKey(project))??new();

    bool WasPullWorker(Guid project,Guid issue,Guid reviewer)
    {
        var plans=PullPlans(project);
        return plans.Count>0 && GitData(project,issue).Links.Any(link=>link.Kind=="pull" &&
            plans.GetValueOrDefault(link.Url)?.Contributors?.Contains(reviewer)==true);
    }

    string[] Builders(Guid project,Guid actor)
    {
        var directory=Agents(project);
        return directory.Items.Where(a=>a.Owner==actor &&
            directory.Policies?.Find(r=>r.Agent==a)?.Permissions.Contains("builder")==true)
            .Select(a=>a.Name).ToArray();
    }

    static bool SameBranch(PullAssignment a,PullObservation p)=>
        a.Repository==p.HeadRepository && a.Branch==p.Head.Branch;

    static string[] PlannedPaths(PullPlanEdit edit,GitHubLink link,Dictionary<string,PullPlan> plans)
    {
        var paths=edit.Paths??[];
        if(paths.Length>32 || paths.Any(s=>string.IsNullOrWhiteSpace(s) || s.Length>256 ||
            s!=s.Trim() || s.Any(char.IsControl) || s.IndexOfAny(['\\',':','*','?'])>=0 ||
            s.Split('/').Any(part=>part is "" or "." or ".." || part.Equals(".git",StringComparison.OrdinalIgnoreCase))) ||
            paths.Distinct().Count()!=paths.Length)throw new Denied(400);
        var prefix=$"https://github.com/{link.Repository}/pull/";
        var overlaps=plans.Where(x=>x.Key!=link.Url && x.Key.StartsWith(prefix,StringComparison.Ordinal) &&
            x.Value.Assignment is {Stopped:false,Paths:{} files} && files.Intersect(paths).Any())
            .Select(x=>$"{x.Key}@{x.Value.Revision}").Order(StringComparer.Ordinal);
        if(!overlaps.SequenceEqual((edit.Confirmed??[]).Order(StringComparer.Ordinal)))throw new Denied(409);
        return paths;
    }

    public object EditPullPlan(Guid project,Human actor,Guid issue,PullPlanEdit edit)
    {
        var members=Require(project,actor.Id,"write").Members;
        var grant=members[actor.Id];
        var settings=GitHubSettings.Read(project);
        var link=LinkedPull(project,actor,issue,edit.Url,settings);
        var poll=Load<PullPoll>(PollKey(project,link));
        if(poll?.Observation is not PullObservation p || poll.Id!=edit.Poll)throw new Denied(409);
        var plans=PullPlans(project);
        var plan=plans.GetValueOrDefault(link.Url)??new PullPlan(p.Id,p.Target.Branch);
        if(plan.Revision!=edit.Revision || plan.Id!=p.Id)throw new Denied(409);
        var prior=plan.Assignment;
        var reason=edit.Reason?.Trim();
        if(reason is {Length:>300} || reason?.Any(char.IsControl)==true)throw new Denied(400);
        if(edit.Action is not ("claim" or "paths") && (edit.Paths!=null || edit.Confirmed!=null))throw new Denied(400);
        if(edit.Action=="stop")
        {
            if(prior?.Owner!=actor.Id)throw new Denied(403);
            if(!edit.Clean || !SameBranch(prior,p))throw new Denied(409);
            plan=plan with {Assignment=prior with {Stopped=true,Commit=p.Head.Sha}};
        }
        else if(edit.Action=="claim")
        {
            if(p.State is not ("open" or "draft") || p.HeadRepository==null ||
               prior!=null && (!prior.Stopped || !SameBranch(prior,p) || prior.Commit!=p.Head.Sha))
                throw new Denied(409);
            if(edit.Agent!=null && !Builders(project,actor.Id).Contains(edit.Agent))throw new Denied(403);
            if(plans.Values.Any(x=>x.Assignment is {Stopped:false} a && SameBranch(a,p)))throw new Denied(409);
            plan=plan with {Assignment=new(actor.Id,edit.Agent,p.HeadRepository,p.Head.Branch,p.Head.Sha,false,
                PlannedPaths(edit,link,plans)),
                Contributors=(plan.Contributors??[]).Append(actor.Id).Distinct().ToArray()};
        }
        else if(edit.Action=="paths")
        {
            if(prior?.Owner!=actor.Id || edit.Agent!=null)throw new Denied(403);
            if(edit.Paths==null)throw new Denied(400);
            if(prior.Stopped || !SameBranch(prior,p) || p.State is not ("open" or "draft"))throw new Denied(409);
            plan=plan with {Assignment=prior with {Paths=PlannedPaths(edit,link,plans)}};
        }
        else if(edit.Action=="order")
        {
            if(!grant.Allows("manage"))throw new Denied(403);
            if(edit.Rank is <1 or >9999 || edit.After!=null && edit.Rank==null)throw new Denied(400);
            if(p.State is not ("open" or "draft"))throw new Denied(409);
            if(edit.After!=null)
            {
                var before=GitHubLink.Parse(edit.After,settings);
                var previous=plans.GetValueOrDefault(before.Url);
                var observed=Load<PullPoll>(PollKey(project,before))?.Observation;
                if(before.Kind!="pull" || before.Repository!=link.Repository || before.Url==link.Url ||
                   previous?.Rank==null || previous.Rank>=edit.Rank || previous.Target!=p.Target.Branch ||
                   observed?.Id!=previous.Id || observed.Target.Branch!=previous.Target || observed.State=="withdrawn")
                    throw new Denied(409);
            }
            if(plans.Values.Any(x=>x.After==link.Url &&
                (edit.Rank==null || x.Rank<=edit.Rank || x.Target!=p.Target.Branch)))throw new Denied(409);
            plan=plan with {Target=p.Target.Branch,Rank=edit.Rank,After=edit.After==null?null:GitHubLink.Parse(edit.After,settings).Url};
        }
        else throw new Denied(400);
        plan=plan with {Revision=checked(plan.Revision+1)};
        plans[link.Url]=plan;
        Save(PlansKey(project),plans);
        string Who(PullAssignment a)=>a.Agent is null?"人間":$"AI {a.Agent}";
        var (kind,text)=edit.Action switch
        {
            "claim"=>("pullClaim",prior==null?$"{Who(plan.Assignment!)} が担当":
                $"{Who(prior)}（{members.GetValueOrDefault(prior.Owner)?.Caption()??"元メンバー"}）から {Who(plan.Assignment!)} に引継ぎ"),
            "stop"=>("pullStop",$"{Who(prior!)} の書き込み停止・引継ぎコミットを確認"),
            "paths"=>("pullPaths",$"{Who(prior!)} の変更予定を更新"),
            _=>("pullOrder",(plan.Rank is int rank?$"統合順 {rank}":"統合順を解除")+
                (plan.After==null?"":$" ／ 先行 PR #{plan.After.Split('/')[^1]}"))
        };
        if(edit.Action is "claim" or "paths")
            text+=$" ／ 変更予定 {plan.Assignment!.Paths!.Length}件 ／ 重複確認 {edit.Confirmed?.Length??0}件";
        if(!string.IsNullOrEmpty(reason))text+=" ／ 理由　"+reason;
        RecordPullHistory(project,issue,actor,link,p,kind,text);
        Log(project,actor.Id,"github.plan."+edit.Action,issue,
            $"{link.Url} v{plan.Revision} {p.Head.Sha} {plan.Assignment?.Agent} rank={plan.Rank} after={plan.After}");
        return new {plan.Revision};
    }

    object? PlanView(Guid project,Project members,Guid actor,Dictionary<string,PullPlan> plans,
        GitHubSettings settings,GitHubLink link,PullObservation? p)
    {
        if(!plans.TryGetValue(link.Url,out var plan))return null;
        var a=plan.Assignment;
        var owner=a==null?null:members.Members.GetValueOrDefault(a.Owner);
        var waiting=false;
        if(plan.After!=null)
        {
            var prior=GitHubLink.Parse(plan.After,settings);
            var observed=Load<PullPoll>(PollKey(project,prior))?.Observation;
            waiting=observed?.State!="merged" || observed.Target.Branch!=plan.Target ||
                observed.Id!=plans.GetValueOrDefault(prior.Url)?.Id;
        }
        return new {plan.Revision,plan.Rank,plan.After,waiting,retargeted=plan.Target!=p?.Target.Branch,
            assigned=a==null?null:new {name=owner?.Caption()??"元メンバー",a.Agent,a.Stopped,a.Commit,paths=a.Paths??[],
                mine=a.Owner==actor,active=owner?.Allows("write")==true &&
                    (a.Agent==null || Builders(project,a.Owner).Contains(a.Agent)),
                changed=p==null || !SameBranch(a,p) || a.Stopped && a.Commit!=p.Head.Sha}};
    }
}
