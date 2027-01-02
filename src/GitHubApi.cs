using System.Net.Http.Headers;
using System.Text.Json;

static partial class AccessApi
{
    static void MapGitHub(RouteGroupBuilder group)
    {
        var routes=group.MapGroup("/{id:guid}/github");
        routes.MapGet("/",(HttpContext c,Guid id)=>{
            var grant=Db(c).Require(id,Actor(c).Id,"write").Members[Actor(c).Id];
            var settings=GitHubSettings.Read(id);
            return Results.Ok(new {settings.Repositories,message=Store.GitMessage,
                canPost=grant.Allows("environment") && settings.AllowPost && !string.IsNullOrWhiteSpace(settings.Token)});
        });
        routes.MapPut("/{issue:guid}/plan",(HttpContext c,Guid id,Guid issue,PullPlanEdit edit)=>
            Results.Ok(Db(c).EditPullPlan(id,Actor(c),issue,edit)));
        routes.MapGet("/queue",(HttpContext c,Guid id,int? page)=>
            Results.Ok(Db(c).PullQueue(id,Actor(c).Id,page??0)));
        routes.MapGet("/{issue:guid}/progress",(HttpContext c,Guid id,Guid issue)=>
            Results.Ok(Db(c).IssuePullProgress(id,Actor(c).Id,issue)));
        routes.MapPost("/",(HttpContext c,Guid id,GitHubInput input)=>Db(c).BeginGit(id,Actor(c),input));
        routes.MapPost("/{issue:guid}/pull",(HttpContext c,Guid id,Guid issue,PullQuery input)=>
            Db(c).BeginPull(id,Actor(c),issue,input.Url));
        routes.MapPost("/{issue:guid}/comment",(HttpContext c,Guid id,Guid issue,GitHubPost input)=>
            Db(c).BeginGit(id,Actor(c),new(input.Url,issue),input));
    }
}

// IResult runs after the endpoint filter commits, so GitHub latency cannot hold the DB gate.
sealed class GitHubJob(Guid project,Guid actor,Guid? issue,GitHubLink link,GitHubSettings settings,bool post,Guid? poll=null):IResult
{
    static readonly HttpClient Client=new(new HttpClientHandler{AllowAutoRedirect=false,UseCookies=false})
        {BaseAddress=new("https://api.github.com/"),MaxResponseContentBufferSize=1024*1024};
    HttpRequestMessage Request(HttpMethod method,string suffix="",string? commit=null)
    {
        var resource=link.Kind=="pull"?"pulls":"issues";
        var req=new HttpRequestMessage(method,commit==null?$"repos/{link.Repository}/{resource}/{link.Reference}{suffix}":$"repos/{link.Repository}/git/commits/{commit}");
        req.Headers.UserAgent.ParseAdd("Demiglace/1.0");
        req.Headers.Accept.ParseAdd("application/vnd.github+json");
        if(!string.IsNullOrWhiteSpace(settings.Token))
            req.Headers.Authorization=new AuthenticationHeaderValue("Bearer",settings.Token);
        return req;
    }

    async Task<PullObservation> ReadMerge(PullObservation pull,string sha,CancellationToken token)
    {
        // Squash and rebase do not preserve the candidate's two parents.
        using var lookup=Request(HttpMethod.Get,commit:sha);
        using var response=await Client.SendAsync(lookup,token);
        if(response.StatusCode!=System.Net.HttpStatusCode.OK)return pull;
        var data=await response.Content.ReadFromJsonAsync<JsonElement>(token);
        if(PullTip.Commit(data.GetProperty("sha"))!=sha)return pull;
        var parents=data.TryGetProperty("parents",out var list) && list.ValueKind==JsonValueKind.Array &&
            list.GetArrayLength()==2?list.EnumerateArray().Select(p=>PullTip.Commit(p.GetProperty("sha"))).ToArray():null;
        return pull with {MergedTree=PullTip.Commit(data.GetProperty("tree").GetProperty("sha")),MergeParents=parents};
    }

    async Task<PullFile[]?> ReadFiles(PullObservation pull,CancellationToken token)
    {
        if(pull.FileCount is not int count || count>3000)return null;
        if(count==0)return [];
        var files=new List<PullFile>();
        var names=new HashSet<string>();
        static bool Valid(string? name)=>!string.IsNullOrEmpty(name) && name.Length<=1024 &&
            !name.Any(char.IsControl) && !name.Split('/').Any(part=>part is "" or "." or "..");
        // GitHub includes patches in this response. Only keep file metadata.
        try
        {
            for(int page=1;files.Count<count;page++)
            {
                using var request=Request(HttpMethod.Get,$"/files?per_page=100&page={page}");
                using var reply=await Client.SendAsync(request,token);
                if(reply.StatusCode!=System.Net.HttpStatusCode.OK)return null;
                var rows=await reply.Content.ReadFromJsonAsync<JsonElement>(token);
                if(rows.GetArrayLength()!=Math.Min(100,count-files.Count))return null;
                foreach(var row in rows.EnumerateArray())
                {
                    var path=row.GetProperty("filename").GetString();
                    var status=row.GetProperty("status").GetString();
                    if(!Valid(path) || !names.Add(path!) ||
                        status is not ("added" or "modified" or "removed" or "renamed" or "copied" or "changed" or "unchanged"))return null;
                    var previous=status=="renamed"?row.GetProperty("previous_filename").GetString():null;
                    if(status=="renamed" && !Valid(previous))return null;
                    files.Add(new(path!,status,previous));
                }
            }
        }
        catch(Exception e) when(e is HttpRequestException or JsonException or InvalidOperationException or KeyNotFoundException or IOException)
        {
            return null;
        }
        if(JsonSerializer.SerializeToUtf8Bytes(files).Length>256*1024)return null;
        // The files endpoint takes a PR number, not an immutable pair of commits.
        using var check=Request(HttpMethod.Get);
        using var response=await Client.SendAsync(check,token);
        if(response.StatusCode!=System.Net.HttpStatusCode.OK)throw new Denied(502);
        var json=await response.Content.ReadFromJsonAsync<JsonElement>(token);
        var latest=PullObservation.Parse(json,link);
        if(!string.Equals(json.GetProperty("html_url").GetString(),link.Url,StringComparison.OrdinalIgnoreCase) ||
            latest.Id!=pull.Id || latest.Target!=pull.Target || latest.Head!=pull.Head ||
            latest.HeadRepository!=pull.HeadRepository || latest.State!=pull.State ||
            latest.MergedCommit!=pull.MergedCommit || latest.FileCount!=count)throw new Denied(409);
        return files.ToArray();
    }

    static async Task<object> Transaction(Func<Store,object> action)
    {
        await AccessApi.Gate.WaitAsync();
        try
        {
            using var db=new Store();
            db.BeginAccess();
            var result=action(db);
            db.FinishAccess();
            return result;
        }
        finally{AccessApi.Gate.Release();}
    }

    public async Task ExecuteAsync(HttpContext c)
    {
        var (status,result)=await Run(db=>BrowserSession.Authenticate(c,db));
        c.Response.StatusCode=status;
        if(status==200)await c.Response.WriteAsJsonAsync(result);
    }

    internal async Task<(int Status,object? Result)> Run(Func<Store,Human> User,Action<Store,int>? audit=null)
    {
        var state="failed";
        var status=502;
        object? result=null;
        using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(7));
        var token=timeout.Token;
        try
        {
            if(audit!=null)await Transaction(db=>User(db));
            using var get=Request(HttpMethod.Get);
            using var response=await Client.SendAsync(get,token);
            if(response.StatusCode!=System.Net.HttpStatusCode.OK)throw new Denied(502);
            var json=await response.Content.ReadFromJsonAsync<JsonElement>(token);
            if(json.TryGetProperty("pull_request",out _) ||
                !string.Equals(json.GetProperty("html_url").GetString(),link.Url,StringComparison.OrdinalIgnoreCase))
                throw new Denied(422);
            var id=json.GetProperty("id").GetInt64();
            if(link.Kind=="pull")
            {
                var pull=PullObservation.Parse(json,link);
                if(pull.MergedCommit is string merged)
                    pull=await ReadMerge(pull,merged,token);
                if(pull.State=="open" && json.TryGetProperty("mergeable",out var ready) &&
                    ready.ValueKind==JsonValueKind.True && json.TryGetProperty("merge_commit_sha",out var candidate) &&
                    candidate.ValueKind==JsonValueKind.String)
                {
                    var sha=PullTip.Commit(candidate);
                    using var lookup=Request(HttpMethod.Get,commit:sha);
                    using var commit=await Client.SendAsync(lookup,token);
                    if(commit.StatusCode==System.Net.HttpStatusCode.OK)
                    {
                        var data=await commit.Content.ReadFromJsonAsync<JsonElement>(token);
                        var parents=data.GetProperty("parents");
                        if(PullTip.Commit(data.GetProperty("sha"))==sha && parents.GetArrayLength()==2 &&
                            PullTip.Commit(parents[0].GetProperty("sha"))==pull.Target.Sha &&
                            PullTip.Commit(parents[1].GetProperty("sha"))==pull.Head.Sha)
                            pull=pull with {Tree=PullTip.Commit(data.GetProperty("tree").GetProperty("sha"))};
                    }
                }
                pull=pull with {Files=await ReadFiles(pull,token)};
                result=await Transaction(db=>db.ObservePull(project,User(db),issue!.Value,link,settings,pull,poll!.Value));
            }
            else
            {
                var title=json.GetProperty("title").GetString();
                if(id<=0 || string.IsNullOrWhiteSpace(title))throw new Denied(502);
                var source=new GitHubSnapshot(id.ToString(),title,json.GetProperty("body").GetString());
                if(!post)
                    result=await Transaction(db=>db.ImportGit(project,User(db),issue,link,source));
                else
                {
                    if(source.Id!=link.ExternalId)throw new Denied(409);
                    await Transaction(db=>{db.CheckPost(project,User(db),issue!.Value,link,settings);return true;});
                    using var comment=Request(HttpMethod.Post,"/comments");
                    comment.Content=JsonContent.Create(new {body=Store.GitMessage});
                    state="unknown";
                    using var sent=await Client.SendAsync(comment,token);
                    if(sent.StatusCode!=System.Net.HttpStatusCode.Created)throw new Denied(502);
                    state="sent";
                    result=new {state};
                }
            }
            status=200;
        }
        catch(Denied error){status=error.Status;}
        catch(Exception error) when(error is HttpRequestException or OperationCanceledException or JsonException
            or InvalidOperationException or KeyNotFoundException or FormatException or IOException){status=502;}
        catch(Exception){status=503;}
        if(post || status!=200)
        {
            try{await Transaction(db=>{db.FinishGit(project,actor,issue,link,post,state);return true;});}
            catch(Exception){status=503;}
        }
        if(audit!=null)
        {
            try{await Transaction(db=>{audit(db,status);return true;});}
            catch(Exception){status=503;}
        }
        return (status,result);
    }
}
