using System.Text.Json;
using System.Text.RegularExpressions;

record CombinedPart(PullPin Pin,int Rank,int Revision,string? After,string Source);
record CombinedBasis(string Id,CombinedPart[] Parts,string Manifest);
record CombinedAnswer(string CombinationId,string CombinedTree);
record CombinedReport(CombinedBasis Basis,string Tree);

sealed partial class Store
{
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
