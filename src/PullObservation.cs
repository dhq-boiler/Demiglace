using System.Text.Json;
using System.Text.RegularExpressions;

record PullQuery(string Url);
record PullTip(string Branch,string Sha)
{
    public static string Commit(JsonElement element)
    {
        var sha=element.GetString();
        return sha!=null && Regex.IsMatch(sha,@"\A[0-9a-f]{40}\z")?sha:throw new Denied(502);
    }

    public static PullTip Parse(JsonElement tip)
    {
        var branch=tip.GetProperty("ref").GetString();
        if(string.IsNullOrWhiteSpace(branch) || branch.Length>512 || branch.Any(char.IsControl))
            throw new Denied(502);
        return new(branch,Commit(tip.GetProperty("sha")));
    }
}

record PullObservation(string Id,string State,PullTip Target,PullTip Head,string? MergedCommit,DateTimeOffset CheckedAt)
{
    public static PullObservation Parse(JsonElement json,GitHubLink link)
    {
        var target=json.GetProperty("base");
        var name=target.GetProperty("repo").GetProperty("full_name").GetString();
        var id=json.GetProperty("id").GetInt64();
        if(id<=0 || !string.Equals(name,link.Repository,StringComparison.OrdinalIgnoreCase) ||
           json.GetProperty("number").GetInt64().ToString()!=link.Reference)throw new Denied(422);
        var state=(json.GetProperty("state").GetString(),json.GetProperty("merged").GetBoolean()) switch
        {
            ("closed",true)=>"merged",
            ("closed",false)=>"withdrawn",
            ("open",false)=>json.GetProperty("draft").GetBoolean()?"draft":"open",
            _=>throw new Denied(502)
        };
        // An open PR can have a temporary test merge SHA.
        var merged=state=="merged"?PullTip.Commit(json.GetProperty("merge_commit_sha")):null;
        return new(id.ToString(),state,PullTip.Parse(target),PullTip.Parse(json.GetProperty("head")),
            merged,DateTimeOffset.UtcNow);
    }
}

sealed partial class Store
{
    GitHubLink LinkedPull(Guid project,Human actor,Guid issue,string url,GitHubSettings settings)
    {
        Require(project,actor.Id,"write");
        GetIssue(project,issue);
        var link=GitHubLink.Parse(url,settings);
        if(link.Kind!="pull")throw new Denied(400);
        if(!GitData(project,issue).Links.Contains(link))throw new Denied(404);
        return link;
    }

    public IResult BeginPull(Guid project,Human actor,Guid issue,string url)
    {
        Require(project,actor.Id,"write");
        var settings=GitHubSettings.Read(project);
        var link=LinkedPull(project,actor,issue,url,settings);
        Log(project,actor.Id,"github.pull.fetch",issue,link.Url);
        return new GitHubJob(project,actor.Id,issue,link,settings,false);
    }

    public PullObservation ObservePull(Guid project,Human actor,Guid issue,GitHubLink link,
        GitHubSettings original,PullObservation pull)
    {
        var settings=GitHubSettings.Read(project);
        LinkedPull(project,actor,issue,link.Url,settings);
        if(original.Token!=settings.Token)throw new Denied(409);
        Log(project,actor.Id,"github.pull.observed",issue,
            $"{link.Url} {pull.Id} {pull.State} {pull.Target.Sha} {pull.Head.Sha} {pull.MergedCommit}");
        return pull;
    }
}
