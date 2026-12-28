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

record PullFile(string Path,string Status,string? Previous);
record PullObservation(string Id,string State,PullTip Target,PullTip Head,string? MergedCommit,DateTimeOffset CheckedAt,
    string? Tree=null,string? HeadRepository=null,int? FileCount=null,PullFile[]? Files=null,string? MergedTree=null,
    string[]? MergeParents=null)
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
        var source=json.GetProperty("head");
        var repo=source.TryGetProperty("repo",out var headRepo) && headRepo.ValueKind==JsonValueKind.Object
            ?headRepo.GetProperty("full_name").GetString()?.ToLowerInvariant():null;
        if(repo!=null && !GitHubLink.ValidRepository(repo))throw new Denied(502);
        return new(id.ToString(),state,PullTip.Parse(target),PullTip.Parse(json.GetProperty("head")),
            merged,DateTimeOffset.UtcNow,HeadRepository:repo,
            FileCount:json.TryGetProperty("changed_files",out var count) && count.ValueKind==JsonValueKind.Number &&
                count.TryGetInt32(out var n) && n>=0?n:null);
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
        var poll=Guid.NewGuid();
        Save(PollKey(project,link),new PullPoll(poll,null));
        return new GitHubJob(project,actor.Id,issue,link,settings,false,poll);
    }

    public PullObservation ObservePull(Guid project,Human actor,Guid issue,GitHubLink link,
        GitHubSettings original,PullObservation pull,Guid poll)
    {
        var settings=GitHubSettings.Read(project);
        LinkedPull(project,actor,issue,link.Url,settings);
        var key=PollKey(project,link);
        if(original.Token!=settings.Token || Load<PullPoll>(key)?.Id!=poll)throw new Denied(409);
        Save(key,new PullPoll(poll,pull));
        RecordPullHistory(project,issue,actor,link,pull,"pullObserved",pull.State switch
        {
            "merged"=>"統合済みを確認",
            "withdrawn"=>"未統合で終了したことを確認",
            "draft"=>"下書きを確認",
            _=>"未統合を確認"
        });
        Log(project,actor.Id,"github.pull.observed",issue,
            $"{link.Url} {pull.Id} {pull.State} {pull.Target.Sha} {pull.Head.Sha} {pull.MergedCommit} {pull.Tree ?? pull.MergedTree}");
        return pull;
    }
}
