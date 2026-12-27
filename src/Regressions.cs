record RegressionCase(int Review,int Version,string Digest,string BuildHash,Guid ApprovedRun,
    string ApprovedBy,DateTimeOffset ApprovedAt,string RegisteredBy,DateTimeOffset RegisteredAt);
record RegressionBuild(string BuildHash);
record RegressionTarget(int Review,int Version,string BuildHash);
record RegressionResult(int Review,TrialPick Trial,string BuildHash,string Outcome,string Actor,DateTimeOffset At);

sealed partial class Store
{
    static string RegressionKey(Guid project,Guid issue)=>$"regression/{project}/{issue}";

    public RegressionCase PinRegression(Guid project,Guid issue,Human actor,int review)
    {
        Require(project,actor.Id,"approve");
        var key=RegressionKey(project,issue);
        var record=Load<ReviewRecord>($"{ReviewKey(project,issue)}/{review}")??throw new Denied(404);
        if(record.Action!="approve") throw new Denied(409);
        if(Load<RegressionCase>($"{key}/case/{review}") is {} existing) return existing;
        var pick=record.Pair.After;
        var source=Published(RecipeKey(project,issue),pick.Version);
        var pinned=new RegressionCase(review,pick.Version,source.Digest,source.Recipe.Environment.BuildHash,
            pick.Id,record.Name,record.At,actor.Name,DateTimeOffset.UtcNow);
        Save($"{key}/case/{review}",pinned);
        var n=checked(Count(key)+1);
        Save($"{key}/{n}",pinned);
        Save(key,new IssueCount(n));
        Log(project,actor.Id,"regression.pin",issue,$"review {review} v{pick.Version} {source.Digest} {pick.Id}");
        TraceReplay(project,issue,pick.Id,pick.Version);
        Connect(project,RefOf("replay_run",pick.Id),IndexNode(project,new("regression",$"{issue}.{review}"),source.Digest),"pins");
        return pinned;
    }

    public RegressionTarget PrepareRegression(Guid project,Guid issue,Human actor,int review,RegressionBuild input)
    {
        Require(project,actor.Id,"write");
        Require(project,actor.Id,"run");
        var key=RegressionKey(project,issue);
        var pinned=Load<RegressionCase>($"{key}/case/{review}")??throw new Denied(404);
        var source=Published(RecipeKey(project,issue),pinned.Version);
        if(source.Digest!=pinned.Digest) throw new Denied(409);
        var hash=input.BuildHash?.Trim().ToLowerInvariant();
        if(string.IsNullOrEmpty(hash) || hash==pinned.BuildHash) throw new Denied(400);
        var recipe=source.Recipe with {Environment=source.Recipe.Environment with {BuildHash=hash}};
        RecipeRules.Validate(recipe);
        var lookup=$"{key}/build/{review}/{hash}";
        if(Load<RegressionTarget>(lookup) is {} existing) return existing;
        var book=GetRecipes(project,issue,actor.Id);
        if(book.Draft!=null) throw new Denied(409);
        var draft=EditRecipe(project,issue,actor,new(book.Generation,recipe));
        var published=Publish(project,issue,actor,new(draft.Generation));
        var target=new RegressionTarget(review,published.Version,hash);
        Save(lookup,target);
        Save($"{key}/target/{target.Version}",target);
        Log(project,actor.Id,"regression.prepare",issue,$"review {review} v{target.Version} {hash}");
        return target;
    }

    void RecordRegression(Guid project,Guid issue,TrialPick trial,string outcome,string actor,Guid? batch=null)
    {
        var key=RegressionKey(project,issue);
        var target=Load<RegressionTarget>($"{key}/target/{trial.Version}");
        if(target==null) return;
        var result=new RegressionResult(target.Review,trial,target.BuildHash,outcome,actor,DateTimeOffset.UtcNow);
        var history=key+"/results";
        int number=checked(Count(history)+1);
        Save($"{history}/{number}",result);
        Save(history,new IssueCount(number));
        Log(project,null,"regression.result",issue,$"review {target.Review} v{trial.Version} {trial.Id} {outcome}");
        var source=Load<RegressionCase>($"{key}/case/{target.Review}")??throw new Denied(409);
        var pinned=IndexNode(project,new("regression",$"{issue}.{target.Review}"),source.Digest);
        var observation=IndexNode(project,RefOf("regression_result",trial.Id),target.BuildHash,outcome);
        Connect(project,pinned,observation,"measured");
        Connect(project,observation,RefOf("replay_run",trial.Id),"observes");
        if(outcome!="reproduced") return;
        Save(key+"/candidate",result);
        var notified=$"{key}/notified/{batch??trial.Id}";
        if(Load<GuidRef>(notified)!=null) return;
        var item=GetIssue(project,issue);
        var p=Load<Project>($"project/{project}")??throw new Denied(404);
        var recipients=new[]{item.Fields.Assignee,item.Reporter}
            .OfType<Guid>().Distinct().Where(id=>p.Members.TryGetValue(id,out var grant) && grant.Allows("read"));
        foreach(var recipient in recipients)
        {
            PushNotice(project,recipient,new Notice(issue,item.Number,item.Revision,"regression",actor,result.At,trial.Version,trial.Id));
            Log(project,null,"regression.notify",issue,$"{trial.Id} user {recipient}");
            break;
        }
        Save(notified,new GuidRef(trial.Id));
    }

    public object Regressions(Guid project,Guid issue,Guid user,int? version,int? before)
    {
        Require(project,user,"read");
        GetIssue(project,issue);
        var key=RegressionKey(project,issue);
        var cases=new List<RegressionCase>();
        for(int n=Count(key);n>0;n--) cases.Add(Load<RegressionCase>($"{key}/{n}")??throw new Denied(409));
        var history=key+"/results";
        var total=Count(history);
        if(before is <=0 || before>total) throw new Denied(400);
        int end=before-1??total;
        var results=new List<RegressionResult>();
        for(int n=end;n>Math.Max(0,end-10);n--)
            results.Add(Load<RegressionResult>($"{history}/{n}")??throw new Denied(409));
        return new {cases,results,total,before=end>10?end-9:(int?)null,
            candidate=Load<RegressionResult>(key+"/candidate"),
            target=version==null?null:Load<RegressionTarget>($"{key}/target/{version}")};
    }
}

static partial class AccessApi
{
    static void MapRegressions(RouteGroupBuilder recipes)
    {
        var routes=recipes.MapGroup("/regressions");
        routes.MapGet("/",(HttpContext c,Guid id,Guid issue,int? version,int? before)=>
            Results.Ok(Db(c).Regressions(id,issue,Actor(c).Id,version,before)));
        routes.MapPost("/{review:int}",(HttpContext c,Guid id,Guid issue,int review)=>
            Results.Ok(Db(c).PinRegression(id,issue,Actor(c),review)));
        routes.MapPost("/{review:int}/builds",(HttpContext c,Guid id,Guid issue,int review,RegressionBuild input)=>
            Results.Ok(Db(c).PrepareRegression(id,issue,Actor(c),review,input)));
    }
}
