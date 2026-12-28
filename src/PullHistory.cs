record PullHistoryRow(DateTimeOffset At,Guid Actor,string Name,int IssueNumber,int IssueRevision,
    string Kind,string Text,string Target,string BaseSha,string Head,string HeadSha,string? MergedCommit=null,string? MergedTree=null);

sealed partial class Store
{
    static string PullHistoryKey(Guid project,GitHubLink link)=>
        $"pull-history/{project}/{link.Repository}/{link.Reference}";

    void RecordPullHistory(Guid project,Guid issue,Human actor,GitHubLink link,PullObservation pull,
        string kind,string text)
    {
        var key=PullHistoryKey(project,link);
        var item=GetIssue(project,issue);
        var name=Require(project,actor.Id,"write").Members[actor.Id].Caption();
        var row=new PullHistoryRow(DateTimeOffset.UtcNow,actor.Id,name,item.Number,item.Revision,
            kind,text,pull.Target.Branch,pull.Target.Sha,pull.Head.Branch,pull.Head.Sha,pull.MergedCommit,pull.MergedTree);
        if(kind=="pullObserved")
        {
            // A refresh of the same branches must not create another merge event.
            var last=Load<PullHistoryRow>(key+"/last");
            if(last!=null && last.Text==text && last.BaseSha==row.BaseSha && last.HeadSha==row.HeadSha &&
                last.Target==row.Target && last.Head==row.Head && last.MergedCommit==row.MergedCommit &&
                last.MergedTree==row.MergedTree)return;
            Save(key+"/last",row);
        }
        int n=checked(Count(key)+1);
        Save($"{key}/{n}",row);
        Save(key,new IssueCount(n));
    }

    static string ReviewPullSummary(ReviewResponse response,Dictionary<string,string> visible)
    {
        if(response.Pull is {} pin && visible.TryGetValue(pin.Url,out var name))
            return $"\n検証時の単独候補　{name} ／ ツリー {pin.Tree}";
        if(response.Combination is {} group && group.Basis.Parts.All(x=>visible.ContainsKey(x.Pin.Url)))
        {
            var order=string.Join(" → ",group.Basis.Parts.Select(x=>visible[x.Pin.Url]));
            return $"\n検証時の組合せ　{order} ／ ツリー {group.Tree}";
        }
        return "";
    }

    Dictionary<string,string> AppendPullHistory(Guid project,GitHubData data,Grant grant,List<TimelineEvent> rows)
    {
        var visible=new Dictionary<string,string>();
        if(!grant.Allows("write") && !grant.Allows("approve") && !grant.Allows("audit"))return visible;
        var links=data.Links.Where(l=>l.Kind=="pull").ToArray();
        if(links.Length==0)return visible;
        GitHubSettings settings;
        try { settings=GitHubSettings.Read(project); }
        catch(Exception ex) when(ex is Denied or IOException or UnauthorizedAccessException or System.Text.Json.JsonException)
        {
            // Invalid integration settings must not block unrelated issue history.
            return visible;
        }
        foreach(var link in links)
        {
            if(!settings.Repositories.Contains(link.Repository,StringComparer.OrdinalIgnoreCase))continue;
            visible[link.Url]=$"{link.Repository} PR #{link.Reference}";
            var key=PullHistoryKey(project,link);
            var total=Count(key);
            for(int n=1;n<=total;n++)
            {
                var row=Load<PullHistoryRow>($"{key}/{n}")??throw new Denied(409);
                rows.Add(new(row.At,row.Kind,row.Name,$"{link.Repository} PR #{link.Reference} ／ {row.Text}",
                    PullHistory:row));
            }
        }
        return visible;
    }
}
