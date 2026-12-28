record PullPoll(Guid Id,PullObservation? Observation);
record PullProof(string PullUrl,string BaseSha,string HeadSha,string Tree);
record PullPin(string Url,string Id,PullTip Target,PullTip Head,string Tree);
record PullStatus(string Repository,string Reference,string State,DateTimeOffset? CheckedAt,string? MergedCommit,bool StopPending,
    string? MergedTree,string? TestedTree,string? Comparison);
record PullProgress(Guid Issue,int Number,string Title,PullStatus[] Items)
{
    public int Merged=>Items.Count(x=>x.State=="merged");
    public int Unconfirmed=>Items.Count(x=>x.State is "unknown" or "restricted");
    public int Remaining=>Items.Length-Merged-Unconfirmed;
    public string State=>Items.Length==0?"empty":Merged==Items.Length?"merged":
        Merged>0 && Remaining>0?"partial":Unconfirmed>0?"unconfirmed":"pending";
}

sealed partial class Store
{
    // One PR may be linked to several issues. An unsuccessful refresh invalidates all views.
    static string PollKey(Guid project,GitHubLink link)=>
        $"pull-poll/{project}/{link.Repository}/{link.Reference}";

    PullPin PinPull(Guid project,Guid issue,PullProof proof,Guid reviewer)
    {
        var link=GitHubLink.Parse(proof.PullUrl,GitHubSettings.Read(project));
        if(link.Kind!="pull" || !GitData(project,issue).Links.Contains(link))throw new Denied(404);
        if(PullPlans(project).GetValueOrDefault(link.Url)?.Contributors?.Contains(reviewer)==true)throw new Denied(403);
        var p=Load<PullPoll>(PollKey(project,link))?.Observation;
        if(p is not {State:"open",Tree:not null} || p.Target.Sha!=proof.BaseSha ||
            p.Head.Sha!=proof.HeadSha || p.Tree!=proof.Tree)throw new Denied(409);
        return new(link.Url,p.Id,p.Target,p.Head,p.Tree);
    }

    static string ComparePull(GitHubLink link,PullObservation? p,ReviewRequest? review,bool current)
    {
        if(p==null)return "unknown";
        if(p.State!="open")return p.State;
        if(p.Tree==null)return "noTree";
        if(review?.Response?.Pull is not PullPin pin || pin.Url!=link.Url)return "noProof";
        if(!current)return "stale";
        if(pin!=new PullPin(link.Url,p.Id,p.Target,p.Head,p.Tree))return "changed";
        return review.Response.Outcome=="pass"?"matched":"notPassed";
    }

    (int Latest,ReviewRequest? Review,bool Current) PullReview(Guid project,Issue item)
    {
        var root=ReviewRoot(project,item.Id);
        var latest=Count(root);
        var review=latest>0?RequestAt(root,latest):null;
        return (latest,review,review!=null && ReviewState(item,Count($"entries/{project}/{item.Id}"),review)=="answered");
    }

    (PullStatus Status,PullPoll? Poll) PullStatusAt(Guid project,GitHubLink link,GitHubSettings settings,
        Dictionary<string,PullPlan> plans,ReviewRequest? review,bool current)
    {
        var enabled=settings.Repositories.Contains(link.Repository,StringComparer.OrdinalIgnoreCase);
        var poll=enabled?Load<PullPoll>(PollKey(project,link)):null;
        var p=poll?.Observation;
        var plan=plans.GetValueOrDefault(link.Url);
        var stopping=p?.State=="merged" && plan?.Assignment is {Stopped:false};
        string? tested=null,comparison=null;
        if(p?.State=="merged")
        {
            var report=review?.Response;
            if(report?.Pull is not PullPin pin || pin.Url!=link.Url)comparison="noProof";
            else if(!current || plan?.Contributors?.Contains(report.Reviewer)==true ||
                pin.Id!=p.Id || pin.Head!=p.Head || pin.Target.Branch!=p.Target.Branch)comparison="stale";
            else
            {
                tested=pin.Tree;
                comparison=p.MergedTree==null?"unknown":tested!=p.MergedTree?"different":
                    report.Outcome=="pass"?"same":"notPassed";
            }
        }
        return (new(link.Repository,link.Reference,enabled?p?.State??"unknown":"restricted",
            p?.CheckedAt,p?.MergedCommit,stopping,p?.MergedTree,tested,comparison),poll);
    }

    public PullProgress IssuePullProgress(Guid project,Guid actor,Guid issue)
    {
        var grant=Require(project,actor,"read").Members[actor];
        if(!grant.Allows("write") && !grant.Allows("approve"))throw new Denied(403);
        var item=GetIssue(project,issue);
        var settings=GitHubSettings.Read(project);
        var plans=PullPlans(project);
        var (_,review,current)=PullReview(project,item);
        var items=GitData(project,issue).Links.Where(l=>l.Kind=="pull")
            .Select(l=>PullStatusAt(project,l,settings,plans,review,current).Status).ToArray();
        return new(issue,item.Number,item.Fields.Title,items);
    }

    public object PullQueue(Guid project,Guid actor,int page)
    {
        var members=Require(project,actor,"read");
        var grant=members.Members[actor];
        var plans=PullPlans(project);
        if(!grant.Allows("write") && !grant.Allows("approve"))throw new Denied(403);
        var settings=GitHubSettings.Read(project);
        var count=Count($"count/{project}");
        if(page<0 || page>count/PageSize)throw new Denied(400);
        var rows=new List<object>();
        var progress=new List<PullProgress>();
        foreach(var row in Load<List<IssueRef>>($"refs/{project}/{page}")??[])
        {
            var links=GitData(project,row.Id).Links.Where(l=>l.Kind=="pull").ToArray();
            if(links.Length==0)continue;
            var item=GetIssue(project,row.Id);
            var (latest,review,current)=PullReview(project,item);
            var combined=review?.Response?.Combination;
            var group=combined==null?null:Combination(project,item.Id,review!,links,settings,plans);
            var summary=combined==null || links.Any(l=>!settings.Repositories.Contains(l.Repository,StringComparer.OrdinalIgnoreCase))
                ? null : new {item.Id,item.Number,combined.Tree,review!.Response!.Digest,review.Response.Outcome,
                    order=combined.Basis.Parts.Select(x=>x.Pin.Url.Split('/')[^1]).ToArray(),
                    state=!current || WasPullWorker(project,item.Id,review.Response.Reviewer)?"stale":
                        group==null?"unknown":group.Id==combined.Basis.Id?"matched":"changed"};
            var statuses=new List<PullStatus>();
            foreach(var link in links)
            {
                var (status,poll)=PullStatusAt(project,link,settings,plans,review,current);
                statuses.Add(status);
                var enabled=status.State!="restricted";
                var p=poll?.Observation;
                var plan=enabled?PlanView(project,members,actor,plans,settings,link,p):null;
                var proof=enabled && review?.Response?.Pull?.Url==link.Url?review.Response:null;
                rows.Add(new {issue=item.Id,item.Number,item.Revision,item.Fields.Title,link,observation=p,combination=summary,plan,poll=poll?.Id,
                    reason=enabled?ComparePull(link,p,review,current &&
                        (proof==null || plans.GetValueOrDefault(link.Url)?.Contributors?.Contains(proof.Reviewer)!=true)):"restricted",
                    evidence=proof==null?null:new {proof.Pull,proof.Digest,proof.Outcome,sequence=latest}});
            }
            progress.Add(new(item.Id,item.Number,item.Fields.Title,statuses.ToArray()));
        }
        return new {rows,progress,canOrder=grant.Allows("manage") && grant.Allows("write"),
            builders=page==0 && grant.Allows("write")?Builders(project,actor):[],more=(page+1L)*PageSize<count};
    }
}
