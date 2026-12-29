using System.Text.Json;
using System.Text.RegularExpressions;

record GitHubSettings(string[] Repositories,string? Token=null,bool AllowPost=false)
{
    public static GitHubSettings Read(Guid project)
    {
        var path=$"/run/secrets/github/{project}.json";
        if(!File.Exists(path))return new([]);
        var settings=JsonSerializer.Deserialize<GitHubSettings>(File.ReadAllBytes(path),JsonSerializerOptions.Web);
        if(settings?.Repositories==null || settings.Repositories.Any(r=>!GitHubLink.ValidRepository(r)))
            throw new Denied(503);
        return settings;
    }
}
record GitHubInput(string Url,Guid? Issue=null);
record GitHubPost(string Url,int Revision,string Message,bool Approved);
record GitHubLink(string Repository,string Kind,string Reference,string? ExternalId=null)
{
    public string Url=>$"https://github.com/{Repository}/{Kind}/{Reference}";
    public static bool ValidRepository(string? repo)=>repo!=null &&
        Regex.IsMatch(repo,@"\A[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/(?!\.{1,2}\z)[a-zA-Z0-9._-]{1,100}\z");
    public static GitHubLink Parse(string? url,GitHubSettings settings)
    {
        if(url==null || url.Length>256 || !url.StartsWith("https://github.com/",StringComparison.Ordinal))
            throw new Denied(400);
        var parts=url[19..].TrimEnd('/').ToLowerInvariant().Split('/');
        if(parts.Length!=4 || !ValidRepository(parts[0]+"/"+parts[1]) ||
            !(parts[2] switch {
                "issues" or "pull"=>Regex.IsMatch(parts[3],@"\A[1-9][0-9]{0,9}\z"),
                "commit"=>Regex.IsMatch(parts[3],@"\A[0-9a-f]{40}\z"),
                _=>false
            }))throw new Denied(400);
        var repo=parts[0]+"/"+parts[1];
        if(!settings.Repositories.Contains(repo,StringComparer.OrdinalIgnoreCase))throw new Denied(403);
        return new(repo,parts[2],parts[3]);
    }
}
record GitHubSnapshot(string Id,string Title,string? Body);
record GitHubDelivery(int Revision,string State,DateTimeOffset At);
record GitHubData(List<GitHubLink> Links,GitHubDelivery? Delivery=null,GitHubSnapshot? Source=null);

sealed partial class Store
{
    static string GitKey(Guid project,Guid issue)=>$"github/{project}/{issue}";
    GitHubData GitData(Guid project,Guid issue)=>Load<GitHubData>(GitKey(project,issue))??new([]);
    public const string GitMessage="Demiglace でこの課題を追跡しています。";

    public IResult BeginGit(Guid project,Human actor,GitHubInput input,GitHubPost? post=null)
    {
        Require(project,actor.Id,"write");
        var settings=GitHubSettings.Read(project);
        var link=GitHubLink.Parse(input.Url,settings);
        if(link.Kind=="pull" && PrRepositories(project).Any(r=>r.Provider=="github" &&
            r.Path==link.Repository && r.Mode=="independent"))throw new Denied(409);
        var item=input.Issue is Guid issue?GetIssue(project,issue):null;
        if(post!=null)
        {
            Require(project,actor.Id,"environment");
            if(!settings.AllowPost || string.IsNullOrWhiteSpace(settings.Token) || !post.Approved ||
                post.Message!=GitMessage || link.Kind!="issues" || item==null)throw new Denied(403);
            var data=GitData(project,item.Id);
            link=data.Links.SingleOrDefault(l=>l.Url==link.Url)??throw new Denied(409);
            if(item.Revision!=post.Revision || data.Delivery is {State:not "failed"})throw new Denied(409);
            Save(GitKey(project,item.Id),data with {Delivery=new(post.Revision,"pending",DateTimeOffset.UtcNow)});
        }
        else if(link.Kind!="issues")
        {
            if(item==null)throw new Denied(400);
            return Results.Ok(AttachGit(project,actor,item,link,null,false));
        }
        Log(project,actor.Id,post==null?"github.fetch":"github.post",item?.Id??project,link.Url);
        return new GitHubJob(project,actor.Id,input.Issue,link,settings,post!=null);
    }

    object AttachGit(Guid project,Human actor,Issue item,GitHubLink link,GitHubSnapshot? source,bool created)
    {
        var data=GitData(project,item.Id);
        if(link.ExternalId!=null)
            data.Links.RemoveAll(l=>l.ExternalId==link.ExternalId && l.Url!=link.Url);
        var exists=data.Links.Contains(link);
        if(!exists)
        {
            if(data.Links.Count>=100 || data.Links.Any(l=>l.Url==link.Url ||
                (l.Kind=="issues" && link.Kind=="issues")))throw new Denied(409);
            data.Links.Add(link);
        }
        Save(GitKey(project,item.Id),data with {Source=source??data.Source});
        var kind=link.Kind switch {"pull"=>"git_pr","issues"=>"git_issue",_=>"git_commit"};
        var git=IndexNode(project,new(kind,Hash(System.Text.Encoding.UTF8.GetBytes(link.Url))),
            link.ExternalId??link.Reference,link.Url,repository:link.Repository);
        Connect(project,IssueRefOf(item.Id),git,"references");
        Log(project,actor.Id,created?"github.import":exists?"github.refresh":"github.link",item.Id,link.Url);
        return new {issue=item.Id,created,exists};
    }

    public object ImportGit(Guid project,Human actor,Guid? issue,GitHubLink link,GitHubSnapshot source)
    {
        Require(project,actor.Id,"write");
        GitHubLink.Parse(link.Url,GitHubSettings.Read(project));
        var key=$"github-index/{project}/{source.Id}";
        var known=Load<GuidRef>(key);
        if(known!=null && issue!=null && known.Id!=issue)throw new Denied(409);
        var id=known?.Id??issue;
        static string Clip(string s,int max)=>s.Length<=max?s:s[..(char.IsHighSurrogate(s[max-2])?max-2:max-1)]+"…";
        var item=id.HasValue?GetIssue(project,id.Value):SaveIssue(project,actor,null,
            new(new(Clip(source.Title,160),Body:source.Body==null?null:Clip(source.Body,8000))));
        Save(key,new GuidRef(item.Id));
        return AttachGit(project,actor,item,link with {ExternalId=source.Id},source,id==null);
    }

    public void CheckPost(Guid project,Human actor,Guid issue,GitHubLink link,GitHubSettings original)
    {
        Require(project,actor.Id,"write");
        Require(project,actor.Id,"environment");
        var settings=GitHubSettings.Read(project);
        GitHubLink.Parse(link.Url,settings);
        var data=GitData(project,issue);
        if(!settings.AllowPost || settings.Token!=original.Token || data.Delivery?.State!="pending" ||
            data.Delivery.Revision!=GetIssue(project,issue).Revision)throw new Denied(409);
    }

    public void FinishGit(Guid project,Guid actor,Guid? issue,GitHubLink link,bool post,string state)
    {
        if(post && issue is Guid id)
        {
            var data=GitData(project,id);
            Save(GitKey(project,id),data with {Delivery=data.Delivery! with {State=state,At=DateTimeOffset.UtcNow}});
        }
        Log(project,actor,post?"github.delivery":"github.failed",issue??project,link.Url+" "+state);
    }
}
