record PullPoll(Guid Id,PullObservation? Observation);
record PullProof(string PullUrl,string BaseSha,string HeadSha,string Tree);
record PullPin(string Url,string Id,PullTip Target,PullTip Head,string Tree);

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
        foreach(var row in Load<List<IssueRef>>($"refs/{project}/{page}")??[])
        {
            var links=GitData(project,row.Id).Links.Where(l=>l.Kind=="pull").ToArray();
            if(links.Length==0)continue;
            var item=GetIssue(project,row.Id);
            var root=ReviewRoot(project,item.Id);
            var latest=Count(root);
            var review=latest>0?RequestAt(root,latest):null;
            var current=review!=null && ReviewState(item,Count($"entries/{project}/{item.Id}"),review)=="answered";
            var combined=review?.Response?.Combination;
            var group=combined==null?null:Combination(project,item.Id,review!,links,settings,plans);
            var summary=combined==null || links.Any(l=>!settings.Repositories.Contains(l.Repository,StringComparer.OrdinalIgnoreCase))
                ? null : new {item.Id,item.Number,combined.Tree,review!.Response!.Digest,review.Response.Outcome,
                    order=combined.Basis.Parts.Select(x=>x.Pin.Url.Split('/')[^1]).ToArray(),
                    state=!current || WasPullWorker(project,item.Id,review.Response.Reviewer)?"stale":
                        group==null?"unknown":group.Id==combined.Basis.Id?"matched":"changed"};
            foreach(var link in links)
            {
                var enabled=settings.Repositories.Contains(link.Repository,StringComparer.OrdinalIgnoreCase);
                var poll=enabled?Load<PullPoll>(PollKey(project,link)):null;
                var p=poll?.Observation;
                var plan=enabled?PlanView(project,members,actor,plans,settings,link,p):null;
                var proof=enabled && review?.Response?.Pull?.Url==link.Url?review.Response:null;
                rows.Add(new {issue=item.Id,item.Number,item.Revision,item.Fields.Title,link,observation=p,combination=summary,plan,poll=poll?.Id,
                    reason=enabled?ComparePull(link,p,review,current &&
                        (proof==null || plans.GetValueOrDefault(link.Url)?.Contributors?.Contains(proof.Reviewer)!=true)):"restricted",
                    evidence=proof==null?null:new {proof.Pull,proof.Digest,proof.Outcome,sequence=latest}});
            }
        }
        return new {rows,canOrder=grant.Allows("manage") && grant.Allows("write"),
            builders=page==0 && grant.Allows("write")?Builders(project,actor):[],more=(page+1L)*PageSize<count};
    }
}
