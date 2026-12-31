sealed record Upload(string Kind, byte[] Data, string? Category=null);
static partial class AccessApi
{
    internal static readonly SemaphoreSlim Gate = new(1);
    static Store Db(HttpContext c) => (Store)c.Items[typeof(Store)]!;
    static Human Actor(HttpContext c) => (Human)c.Items[typeof(Human)]!;

    public static void MapAccess(this WebApplication app, SemaphoreSlim slots)
    {
        var group = app.MapGroup("/api/projects");
        group.AddEndpointFilter(async (invocation, next) =>
        {
            var c = invocation.HttpContext;
            c.Response.Headers.CacheControl = "private, no-store";
            c.Response.Headers.XContentTypeOptions = "nosniff";
            if (!await Gate.WaitAsync(1000, c.RequestAborted)) return Results.StatusCode(503);
            try
            {
                if (!await slots.WaitAsync(100, c.RequestAborted)) return Results.StatusCode(503);
                try
                {
                    bool dispatch=invocation.Arguments.OfType<Dispatch>().Any();
                    if(dispatch && (c.Connection.LocalPort!=8080 ||
                        c.Request.Headers["X-Dispatch"].ToString()!=File.ReadAllText("/keys/token").Trim()))
                        return Results.StatusCode(403);
                    bool queue=dispatch || c.GetEndpoint()?.Metadata.GetMetadata<QueueEndpoint>()!=null;
                    for(int attempt=0;;attempt++)
                    try
                    {
                        using var db = new Store();
                        db.BeginAccess();
                        c.Items[typeof(Store)] = db;
                        if(c.GetEndpoint()?.Metadata.GetMetadata<AlertEndpoint>()!=null) db.AuthenticateMonitor(c);
                        else if(c.GetEndpoint()?.Metadata.GetMetadata<AutoTranslationEndpoint>()!=null) db.AuthenticateAutoTranslator(c);
                        else if(c.GetEndpoint()?.Metadata.GetMetadata<TriageRunnerEndpoint>()!=null) db.AuthenticateTriageRunner(c);
                        else if(c.GetEndpoint()?.Metadata.GetMetadata<FollowupRunnerEndpoint>()!=null) db.AuthenticateFollowupRunner(c);
                        else if(c.GetEndpoint()?.Metadata.GetMetadata<ReviewRunnerEndpoint>()!=null) AuthenticateRunner(c);
                        else if(!dispatch && c.GetEndpoint()?.Metadata.GetMetadata<PrEndpoint>()==null &&
                            c.GetEndpoint()?.Metadata.GetMetadata<DeviceEndpoint>()==null &&
                            c.GetEndpoint()?.Metadata.GetMetadata<RecoveryEndpoint>()==null) c.Items[typeof(Human)] = BrowserSession.Authenticate(c,db);
                        var result = await next(invocation);
                        db.FinishAccess();
                        return result;
                    }
                    catch(SilverHamu.SilverHamuServerException e) when(queue && attempt<2 &&
                        e.Code is "sql_host_busy" or "conflict")
                    {
                        await Task.Delay(20*(attempt+1),c.RequestAborted);
                    }
                }
                finally { slots.Release(); }
            }
            catch(Exception e) when(c.GetEndpoint()?.Metadata.GetMetadata<DeviceEndpoint>()!=null &&
                e is System.Security.Cryptography.CryptographicException or FormatException or System.Text.Json.JsonException)
            { return Results.BadRequest(); }
            catch (Denied error)
            {
                if(error.Status==403 && c.Items[typeof(Human)] is Human actor &&
                    Guid.TryParse(c.Request.RouteValues["id"]?.ToString(),out var project) &&
                    c.GetEndpoint() is RouteEndpoint endpoint)
                {
                    try
                    {
                        using var audit=new Store();
                        audit.Denial(project,actor,c.Request.Method,endpoint.RoutePattern.RawText??"");
                    }
                    catch(Exception ex) { app.Logger.LogError("Audit write failed {Type}",ex.GetType().Name); }
                }
                if(error.AuditReason=="assignee-required")c.Response.Headers["X-Demiglace-Reason"]="assignee-required";
                return Results.StatusCode(error.Status);
            }
            catch (Exception error)
            {
                app.Logger.LogWarning("Project request failed {ErrorType}", error.GetType().Name);
                return Results.StatusCode(503);
            }
            finally { Gate.Release(); }
        });
        group.MapPost("/dispatch",(HttpContext c,Dispatch input)=>Results.Ok(Db(c).Advance(input)));
        group.MapPost("/recovery-alerts", ReceiveAlert).WithMetadata(new RecoveryEndpoint());
        group.MapPost("/recovery-ready", ReceiveReadiness).WithMetadata(new RecoveryEndpoint());
        group.MapPost("/recovery-progress", ReceiveProgress).WithMetadata(new RecoveryEndpoint());
        group.MapPost("/recovery-deadline", ReceiveDeadline).WithMetadata(new RecoveryEndpoint());
        group.MapPost("/{id:guid}/review-runner",(HttpContext c,Guid id,RunnerCommand input)=>
            Results.Ok(Db(c).RunReview(id,input))).WithMetadata(new ReviewRunnerEndpoint());
        group.MapPost("/session",(HttpContext c)=>BrowserSession.Create(c,Actor(c)));
        group.MapDelete("/session",(HttpContext c)=>BrowserSession.End(c));
        MapParticipation(group);
        MapPublication(app,group,slots);
        MapDogfooding(app,slots);
        MapPosting(app,slots);
        MapModeration(group);
        MapGuestAdmin(group);
        MapLimited(group);
        MapFollowups(group);
        MapDelegation(group);
        MapLegislation(group);
        MapDocuments(group);
        MapJournal(group);
        MapDevices(group);
        group.MapGet("/{id:guid}/dashboard",(HttpContext c,Guid id)=>Results.Ok(Db(c).Dashboard(id,Actor(c))));
        group.MapGet("/{id:guid}/pmo/completions",(HttpContext c,Guid id,int? page)=>
            Results.Ok(Db(c).PreviewCompletions(id,Actor(c),page??0)));
        group.MapGet("/{id:guid}/pmo/catalog",(HttpContext c,Guid id)=>
            Results.Ok(Db(c).ReviewCatalogStatus(id,Actor(c))));
        group.MapPut("/{id:guid}/pmo/catalog",(HttpContext c,Guid id,ReviewCatalogUpdate input)=>
            Results.Ok(Db(c).UpdateReviewCatalog(id,Actor(c),input)));
        group.MapPost("/{id:guid}/pmo/intake",(HttpContext c,Guid id,AcceptanceRelease input)=>
            Results.Ok(Db(c).RegisterAcceptance(id,Actor(c),input)));
        group.MapGet("/{id:guid}/wordmark/requests/{number}",(HttpContext c,Guid id,string number)=>
            Results.Ok(Db(c).ReadChoice(id,Actor(c),number)));
        group.MapPost("/{id:guid}/wordmark/requests",(HttpContext c,Guid id,WordmarkRequest input)=>
            Results.Ok(Db(c).RequestWordmark(id,Actor(c),input)));
        group.MapPost("/{id:guid}/wordmark/choice",(HttpContext c,Guid id,WordmarkSelection input)=>{
            if(!c.Request.Headers.Authorization.ToString().StartsWith("Session ",StringComparison.Ordinal))
                throw new Denied(403);
            return Results.Ok(Db(c).ChooseWordmark(id,Actor(c),input));
        });
        var rehearsals=group.MapGroup("/{id:guid}/cloud/rehearsals");
        rehearsals.MapGet("/",(HttpContext c,Guid id)=>Results.Ok(Db(c).RehearsalBalance(id,Actor(c).Id)));
        rehearsals.MapGet("/history",(HttpContext c,Guid id,int? before,bool? withRecovery)=>
            Results.Ok(Db(c).TrialHistory(id,Actor(c).Id,before,withRecovery==true)));
        rehearsals.MapPost("/",(HttpContext c,Guid id,TrialHold input)=>Results.Ok(Db(c).ReserveTrial(id,Actor(c).Id,input)));
        rehearsals.MapPost("/confirmation",(HttpContext c,Guid id,TrialConsent input)=>
            Results.Ok(Db(c).ConfirmTrial(id,Actor(c).Id,input)));
        rehearsals.MapPost("/{attempt:guid}/capacity-quote",(HttpContext c,Guid id,Guid attempt,CapacityRequest input)=>
            Results.Ok(Db(c).CapacityQuote(id,Actor(c).Id,attempt,input)));
        rehearsals.MapGet("/{attempt:guid}",(HttpContext c,Guid id,Guid attempt)=>
            Results.Ok(Db(c).ReadRehearsal(id,Actor(c).Id,attempt)));
        rehearsals.MapPost("/{attempt:guid}",(HttpContext c,Guid id,Guid attempt,TrialChange input)=>
            Results.Ok(Db(c).ChangeTrial(id,Actor(c).Id,attempt,input)));
        group.MapPost("/{id:guid}/cloud/reference-quotes/{previous:guid}/refresh",(HttpContext c,Guid id,Guid previous)=>
            Results.Ok(Db(c).RefreshPublicEstimate(id,Actor(c).Id,previous)));
        group.MapPost("/{id:guid}/cloud/reference-quotes",(HttpContext c,Guid id,PublicAssumptions input)=>
            Results.Ok(Db(c).PublicEstimate(id,Actor(c).Id,input)));
        group.MapGet("/{id:guid}/cloud/rates",(HttpContext c,Guid id)=>
            Results.Ok(Db(c).PublicRates(id,Actor(c).Id)));
        group.MapGet("/{id:guid}/cloud/quotes",(HttpContext c,Guid id,int? before)=>
            Results.Ok(Db(c).QuoteHistory(id,Actor(c).Id,before)));
        group.MapPost("/{id:guid}/cloud/quotes",(HttpContext c,Guid id,CloudInput input)=>
            Results.Ok(Db(c).Quote(id,Actor(c).Id,input)));
        group.MapGet("/{id:guid}/cloud/quotes/{quote:guid}",(HttpContext c,Guid id,Guid quote,bool? withTrial)=>
            Results.Ok(Db(c).QuoteDetail(id,Actor(c).Id,quote,withTrial==true)));
        group.MapPost("/{id:guid}/cloud/quotes/{quote:guid}/billing",(HttpContext c,Guid id,Guid quote,InvoiceInput input)=>
            Results.Ok(Db(c).CompareInvoice(id,Actor(c).Id,quote,input)));
        group.MapGet("/{id:guid}/cloud/quotes/{quote:guid}/billing/{revision:int}",(HttpContext c,Guid id,Guid quote,int revision)=>
            Results.Ok(Db(c).InvoiceRevision(id,Actor(c).Id,quote,revision)));
        MapIssues(group);
        MapOperations(group);
        MapGitHub(group);
        MapChangeRequests(group);
        MapProtection(group);
        group.MapGet("/", (HttpContext c) => Results.Ok(new {
            version=typeof(AccessApi).Assembly.GetName().Version!.ToString(3),
            displayLevels = Store.DisplayLevels,
            desktopScope = Store.DesktopScope(Actor(c).Id),
            user = Actor(c).Name, systemAdmin=Db(c).SystemAdmin(Actor(c).Id), projects = Db(c).Projects(Actor(c).Id).ToArray()
        }));
        group.MapGet("/catalog",(HttpContext c)=>Results.Ok(Db(c).SystemCatalog(Actor(c).Id)));
        group.MapGet("/{id:guid}/views/{view}",(HttpContext c,Guid id,string view,int? page)=>
            Results.Ok(Db(c).ScreenView(id,Actor(c),view,page??0)));
        group.MapPost("/", (HttpContext c, NewProject project) =>
            Results.Ok(new { id = Db(c).Create(Actor(c), project) }));
        group.MapGet("/{id:guid}/workspace-display", (HttpContext c, Guid id) =>
            Results.Ok(Db(c).ReadDisplay(id, Actor(c).Id)));
        group.MapPut("/{id:guid}/workspace-display", (HttpContext c, Guid id, DisplayChange input) =>
            Results.Ok(Db(c).ChangeDisplay(id, Actor(c).Id, input)));
        group.MapGet("/{id:guid}/timeline/members",(HttpContext c,Guid id,int? before)=>
            Results.Ok(Db(c).MemberTimeline(id,Actor(c),before)));
        group.MapGet("/{id:guid}/timeline",(HttpContext c,Guid id,int? before)=>
            Results.Ok(Db(c).ProjectTimeline(id,Actor(c),before)));
        group.MapGet("/{id:guid}/logo",(HttpContext c,Guid id)=>
            Results.Ok(Db(c).ReadLogo(id,Actor(c))));
        group.MapPut("/{id:guid}/logo",(HttpContext c,Guid id,LogoEdit input)=>
            Results.Ok(Db(c).WriteLogo(id,Actor(c),input)));
        group.MapPut("/{id:guid}/name",(HttpContext c,Guid id,RenameProject input)=>
            Results.Ok(Db(c).ChangeProjectName(id,Actor(c),input)));
        group.MapPost("/{id:guid}/accept", (HttpContext c, Guid id, int revision) =>
        {
            Db(c).Accept(id, Actor(c).Id, revision);
            return Results.NoContent();
        });
        group.MapGet("/{id:guid}/members", (HttpContext c, Guid id) =>
            Results.Ok(Db(c).Require(id, Actor(c).Id, "manage")));
        group.MapPut("/{id:guid}/members/{name}", (HttpContext c, Guid id, string name, Change change) =>
        {
            Db(c).ChangeMember(id, Actor(c).Id, name, change, false);
            return Results.NoContent();
        });
        group.MapDelete("/{id:guid}/members/{name}", (HttpContext c, Guid id, string name, int revision) =>
        {
            Db(c).ChangeMember(id, Actor(c).Id, name, new Change(revision, [], [], null), true);
            return Results.NoContent();
        });
        group.MapGet("/{id:guid}/audit/{revision:int}", (HttpContext c, Guid id, int revision) =>
            Results.Ok(Db(c).History(id, Actor(c).Id, revision)));
        group.MapGet("/{id:guid}/permissions/{action}", (HttpContext c, Guid id, string action) =>
        {
            Db(c).Require(id, Actor(c).Id, action);
            return Results.NoContent();
        });
        group.MapPost("/{id:guid}/attachments", (HttpContext c, Guid id, Upload upload) =>
        {
            if (upload.Data is not { Length: >0 and <=1048576 }) throw new Denied(400);
            return Results.Ok(new { id = Db(c).Attach(id, Actor(c).Id, upload.Kind, upload.Data, upload.Category) });
        });
        group.MapGet("/{id:guid}/attachments/{file:guid}", (HttpContext c, Guid id, Guid file) =>
            Results.File(Db(c).Download(id, Actor(c).Id, file), "application/octet-stream",
                file.ToString(), enableRangeProcessing: true));
    }
}

