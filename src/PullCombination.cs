using System.Text.Json;
using System.Text.RegularExpressions;

record CombinedPart(PullPin Pin,int Rank,int Revision,string? After,string Source);
record CombinedBasis(string Id,CombinedPart[] Parts,string Manifest);
record CombinedAnswer(string CombinationId,string CombinedTree);
record CombinedReport(CombinedBasis Basis,string Tree);
record CombinedSummary(Guid Id,int Number,string Tree,string Digest,string Outcome,string[] Order,
    string State,string? ActualTree=null,string? FinalCommit=null);

sealed partial class Store
{
    CombinedSummary? DescribeCombination(Guid project,Issue item,ReviewRequest? review,bool current,
        GitHubLink[] links,GitHubSettings settings,Dictionary<string,PullPlan> plans)
    {
        if(review?.Response is not {Combination:{} report} response ||
            links.Any(l=>!settings.Repositories.Contains(l.Repository,StringComparer.OrdinalIgnoreCase)))return null;
        var parts=report.Basis.Parts;
        var summary=new CombinedSummary(item.Id,item.Number,report.Tree,response.Digest,response.Outcome,
            parts.Select(x=>x.Pin.Url.Split('/')[^1]).ToArray(),"stale");
        if(!current || WasPullWorker(project,item.Id,response.Reviewer))return summary;
        var byUrl=links.ToDictionary(l=>l.Url);
        if(links.Length!=parts.Length || parts.Any(x=>!byUrl.ContainsKey(x.Pin.Url)))
            return summary with {State="changed"};
        var observations=parts.Select(x=>Load<PullPoll>(PollKey(project,byUrl[x.Pin.Url]))?.Observation).ToArray();
        if(!observations.Any(p=>p?.State=="merged"))
        {
            var group=Combination(project,item.Id,review,links,settings,plans);
            return summary with {State=group==null?"unknown":group.Id==report.Basis.Id?"matched":"changed"};
        }
        var previous=parts[0].Pin.Target.Sha;
        string? tree=null;
        bool pending=false;
        for(int i=0;i<parts.Length;i++)
        {
            var part=parts[i];
            var pin=part.Pin;
            var p=observations[i];
            if(p==null)return summary with {State="unknown"};
            var plan=plans.GetValueOrDefault(pin.Url);
            if(p.Id!=pin.Id || p.Head!=pin.Head || p.HeadRepository!=part.Source || p.Target.Branch!=pin.Target.Branch ||
                plan?.Rank!=part.Rank || plan.After!=part.After || plan.Revision!=part.Revision)
                return summary with {State="changed"};
            if(p.State!="merged"){pending=true;continue;}
            // A matching final tree alone cannot establish the reviewed order.
            if(p.MergeParents is not [var first,var second] || p.MergedTree==null || p.MergedCommit==null)
                return summary with {State="unverifiedOrder"};
            if(pending || first!=previous || second!=pin.Head.Sha)
                return summary with {State="diverged"};
            previous=p.MergedCommit;
            tree=p.MergedTree;
        }
        if(pending)return summary with {State="partial"};
        return summary with {State=tree==report.Tree?"integrated":"different",ActualTree=tree,FinalCommit=previous};
    }

    CombinedBasis? Combination(Guid project,Guid issue,ReviewRequest request,
        GitHubLink[] links,GitHubSettings settings,Dictionary<string,PullPlan> plans,bool allowSingle=false)
    {
        if(links.Length<(allowSingle?1:2) || links.Length>16)return null;
        var parts=new List<CombinedPart>();
        foreach(var link in links)
        {
            if(!settings.Repositories.Contains(link.Repository,StringComparer.OrdinalIgnoreCase) ||
               link.Repository!=links[0].Repository)return null;
            var p=Load<PullPoll>(PollKey(project,link))?.Observation;
            var plan=plans.GetValueOrDefault(link.Url);
            if(p is not {State:"open",Tree:not null,HeadRepository:not null} ||
               links.Length>1 && plan?.Rank==null ||
               plan!=null && (p.Id!=plan.Id || p.Target.Branch!=plan.Target) ||
               plan?.Assignment is {} a && (!SameBranch(a,p) || a.Stopped && a.Commit!=p.Head.Sha) ||
               parts.Any(x=>x.Pin.Target!=p.Target || x.Pin.Head.Sha==p.Head.Sha || x.Pin.Id==p.Id))return null;
            parts.Add(new(new(link.Url,p.Id,p.Target,p.Head,p.Tree),plan?.Rank??1,
                plan?.Revision??0,plan?.After,p.HeadRepository));
        }
        var sorted=parts.OrderBy(x=>x.Rank).ThenBy(x=>long.Parse(x.Pin.Url.Split('/')[^1])).ToArray();
        var included=new HashSet<string>();
        foreach(var part in sorted)
        {
            if(part.After!=null && !included.Contains(part.After))return null;
            included.Add(part.Pin.Url);
        }
        var bytes=JsonSerializer.SerializeToUtf8Bytes(new {project,issue,request.Id,request.Revision,request.Entries,parts=sorted},
            JsonSerializerOptions.Web);
        return new(Hash(bytes).ToLowerInvariant(),sorted,System.Text.Encoding.UTF8.GetString(bytes));
    }

    CombinedBasis? CurrentCombination(Guid project,Guid issue,ReviewRequest request)
    {
        var links=GitData(project,issue).Links.Where(l=>l.Kind=="pull").ToArray();
        return links.Length<2?null:Combination(project,issue,request,links,GitHubSettings.Read(project),PullPlans(project));
    }

    CombinedReport PinCombination(Guid project,Guid issue,ReviewRequest request,CombinedAnswer answer)
    {
        if(!Regex.IsMatch(answer.CombinedTree,@"\A[0-9a-f]{40}\z") || answer.CombinedTree.All(c=>c=='0'))
            throw new Denied(400);
        var basis=CurrentCombination(project,issue,request);
        if(basis==null || basis.Id!=answer.CombinationId)throw new Denied(409);
        return new(basis,answer.CombinedTree);
    }
}
