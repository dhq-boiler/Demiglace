record PullPoll(Guid Id,PullObservation? Observation);
record PullProof(string PullUrl,string BaseSha,string HeadSha,string Tree);
record PullPin(string Url,string Id,PullTip Target,PullTip Head,string Tree);

sealed partial class Store
{
    // One PR may be linked to several issues. An unsuccessful refresh invalidates all views.
    static string PollKey(Guid project,GitHubLink link)=>
        $"pull-poll/{project}/{link.Repository}/{link.Reference}";

    PullPin PinPull(Guid project,Guid issue,PullProof proof)
    {
        var link=GitHubLink.Parse(proof.PullUrl,GitHubSettings.Read(project));
        if(link.Kind!="pull" || !GitData(project,issue).Links.Contains(link))throw new Denied(404);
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
        var grant=Require(project,actor,"read").Members[actor];
        if(!grant.Allows("write") && !grant.Allows("approve"))throw new Denied(403);
        var allowed=GitHubSettings.Read(project).Repositories;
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
            foreach(var link in links)
            {
                var enabled=allowed.Contains(link.Repository,StringComparer.OrdinalIgnoreCase);
                var p=enabled?Load<PullPoll>(PollKey(project,link))?.Observation:null;
                var proof=enabled && review?.Response?.Pull?.Url==link.Url?review.Response:null;
                rows.Add(new {issue=item.Id,item.Number,item.Revision,item.Fields.Title,link,observation=p,
                    reason=enabled?ComparePull(link,p,review,current):"restricted",
                    evidence=proof==null?null:new {proof.Pull,proof.Digest,proof.Outcome,sequence=latest}});
            }
        }
        return new {rows,more=(page+1L)*PageSize<count};
    }
}
