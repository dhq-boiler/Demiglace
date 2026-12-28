using System.Text.Json;

sealed partial class Store
{
    static string RecipeKey(Guid project, Guid issue) => $"recipes/{project}/{issue}";
    RecipeVersion Published(string key,int version) =>
        Load<RecipeVersion>($"{key}/v/{version}") ?? throw new Denied(404);

    public RecipeBook GetRecipes(Guid project,Guid issue,Guid user)
    {
        Require(project,user,"read");
        GetIssue(project,issue);
        var key=RecipeKey(project,issue);
        return Load<RecipeBook>(key) ?? new RecipeBook();
    }

    public RecipeBook EditRecipe(Guid project,Guid issue,Human actor,DraftRequest request)
    {
        Require(project,actor.Id,"write");
        var item=GetIssue(project,issue);
        var key=RecipeKey(project,issue);
        var book=Load<RecipeBook>(key) ?? new RecipeBook();
        if (request.Generation!=book.Generation) throw new Denied(409);
        RecipeRules.Validate(request.Recipe);
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(request.Recipe));
        var draft=new RecipeVersion(book.Latest+1,item.Revision,request.Recipe,digest,
            actor.Name,DateTimeOffset.UtcNow);
        var next=book with {Generation=book.Generation+1,Draft=draft};
        Save(key,next);
        Log(project,actor.Id,"recipe.draft",issue,digest);
        return next;
    }

    public RecipeVersion Publish(Guid project,Guid issue,Human actor,Publication request)
    {
        Require(project,actor.Id,"run");
        GetIssue(project,issue);
        var key=RecipeKey(project,issue);
        var book=Load<RecipeBook>(key) ?? throw new Denied(404);
        if (request.Generation!=book.Generation || book.Draft is null) throw new Denied(409);
        var version=book.Draft with {ApprovedBy=actor.Name,ApprovedAt=DateTimeOffset.UtcNow};
        Save($"{key}/v/{version.Version}",version);
        Save(key,new RecipeBook(book.Generation+1,version.Version));
        Log(project,actor.Id,"recipe.publish",issue,$"v{version.Version} {version.Digest}");
        return version;
    }

    public RecipeVersion RecipeAt(Guid project,Guid issue,Guid user,int version)
    {
        Require(project,user,"read");
        return Published(RecipeKey(project,issue),version);
    }

    Assessment AssessTrial(Guid project,Guid issue,Guid user,Recipe recipe,ManualTrial input)
    {
        if(input.Observations is not {Length: <=32} || input.Observations.Any(x=>x is null))
            throw new Denied(400);
        var verified=new HashSet<Guid>();
        var files=input.Observations.Select(x=>x.Evidence).OfType<Guid>().Distinct().ToArray();
        var entries=files.Length==0 ? [] : Detail(project,user,issue).Entries;
        foreach (var file in files)
        {
            var link=entries.FirstOrDefault(e=>e.Kind!=null && e.Id==file);
            if(link==null) throw new Denied(404);
            if(link.Unavailable!=null) continue;
            Download(project,user,file);
            verified.Add(file);
        }
        return RecipeRules.Assess(recipe,input,verified);
    }

    public TrialRecord RecordManual(Guid project,Guid issue,Human actor,int version,ManualTrial input)
    {
        Require(project,actor.Id,"run");
        var key=RecipeKey(project,issue);
        var published=Published(key,version);
        var assessment=AssessTrial(project,issue,actor.Id,published.Recipe,input);
        var row=new TrialRecord(Guid.NewGuid(),version,published.Digest,actor.Name,DateTimeOffset.UtcNow,
            input,assessment);
        var trials=$"{key}/manual/{version}";
        var n=checked(Count(trials)+1);
        Save($"{trials}/{n}",row);
        Save(trials,new IssueCount(n));
        TraceReplay(project,issue,row.Id,version);
        Log(project,actor.Id,"recipe.manual",issue,$"{row.Id} {assessment.Verdict}");
        RecordRegression(project,issue,new(version,n,row.Id,false),
            Outcome(input,published.Recipe,assessment.Verdict),actor.Name);
        return row;
    }

    public object ManualHistory(Guid project,Guid issue,Guid user,int version,int? number)
    {
        var p=Require(project,user,"read");
        var key=RecipeKey(project,issue);
        Published(key,version);
        var trials=$"{key}/manual/{version}";
        var total=Count(trials);
        if(total==0 && number==null) return new {total};
        var n=number??total;
        var row=Load<TrialRecord>($"{trials}/{n}") ?? throw new Denied(404);
        var steps=row.Input.Observations.Select(o=>o.Evidence is Guid file &&
            !p.Members[user].CanRead(Meta(project,file).Kind) ? o with {Evidence=null} : o).ToArray();
        return new {total,number=n,trial=row with {Input=row.Input with {Observations=steps}}};
    }
}

static partial class AccessApi
{
    static void MapRecipes(RouteGroupBuilder issues)
    {
        var routes=issues.MapGroup("/{issue:guid}/recipes");
        MapQueue(routes);
        MapRegressions(routes);
        var comparisons=routes.MapGroup("/comparisons");
        comparisons.MapGet("/choices",(HttpContext c,Guid id,Guid issue,int version,int? page)=>
            Results.Ok(Db(c).TrialChoices(id,issue,Actor(c).Id,version,page??0)));
        comparisons.MapPost("/preview",(HttpContext c,Guid id,Guid issue,TrialPair pair)=>
            Results.Ok(Db(c).Compare(id,issue,Actor(c).Id,pair)));
        comparisons.MapPost("/",(HttpContext c,Guid id,Guid issue,ReviewInput input)=>
            Results.Ok(Db(c).Review(id,issue,Actor(c),input)));
        comparisons.MapGet("/",(HttpContext c,Guid id,Guid issue,int? number)=>
            Results.Ok(Db(c).Reviews(id,issue,Actor(c).Id,number)));
        routes.MapGet("/fixture",(HttpContext c,Guid id,Guid issue)=>{
            Db(c).Require(id,Actor(c).Id,"write");
            var query=c.Request.Query;
            if(query["kit"]=="1")
                return Results.Ok(SaveFixture.KitFor(query.ContainsKey("variant")?query["variant"].ToString():"Original"));
            if(query.ContainsKey("variant")) throw new Denied(400);
            return Results.Ok(SaveFixture.Template);
        });
        routes.MapGet("/",(HttpContext c,Guid id,Guid issue)=>
            Results.Ok(Db(c).GetRecipes(id,issue,Actor(c).Id)));
        routes.MapPut("/draft",(HttpContext c,Guid id,Guid issue,DraftRequest request)=>
            Results.Ok(Db(c).EditRecipe(id,issue,Actor(c),request)));
        routes.MapPost("/publish",(HttpContext c,Guid id,Guid issue,Publication request)=>
            Results.Ok(Db(c).Publish(id,issue,Actor(c),request)));
        routes.MapGet("/{version:int}",(HttpContext c,Guid id,Guid issue,int version)=>
            Results.Ok(Db(c).RecipeAt(id,issue,Actor(c).Id,version)));
        routes.MapPost("/{version:int}/manual",(HttpContext c,Guid id,Guid issue,int version,ManualTrial input)=>
            Results.Ok(Db(c).RecordManual(id,issue,Actor(c),version,input)));
        routes.MapGet("/{version:int}/manual",(HttpContext c,Guid id,Guid issue,int version,int? number)=>
            Results.Ok(Db(c).ManualHistory(id,issue,Actor(c).Id,version,number)));
    }
}
