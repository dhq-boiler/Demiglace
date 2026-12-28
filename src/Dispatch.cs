using System.Text.Json;

sealed partial class Store
{
    public object Advance(Dispatch input,Terminal? terminal=null)
    {
        var index=SweepQueue();
        if(input.Lease==Guid.Empty || (input.Layout!=null && input.Action!="diagnosed")) throw new Denied(400);
        if(input.LayoutImage!=null && (input.Action!="claim" || terminal==null || !input.WindowsKit)) throw new Denied(400);
        var key="queue/lease/"+Hash(input.Lease.ToByteArray());
        var link=Load<LeaseLink>(key);
        var now=DateTimeOffset.UtcNow;
        if(input.Action=="resolveClaim")
        {
            if(terminal==null || !input.WindowsKit) throw new Denied(403);
            if(input.Run!=Guid.Empty || input.Sequence!=0) throw new Denied(400);
            if(link==null)
            {
                // A late claim must never pick up a different reservation after recovery.
                Save(key,new LeaseLink(Guid.Empty,Guid.Empty,terminal.Id));
                return new {unclaimed=true};
            }
        }
        if(link?.Run==Guid.Empty)
        {
            if(link.Device!=terminal?.Id) throw new Denied(403);
            if(input.Action=="resolveClaim") return new {unclaimed=true};
            throw new Denied(409);
        }
        if(input.Action=="claim" && link==null)
        {
            if(index.Active.Count==0 || index.Active.Select(Batch).Any(x=>x.State!="waiting"))
                return new {idle=true};
            var next=index.Active.Select(Batch).FirstOrDefault(x=>
                (input.ContinueBatch==null || (x.Id==input.ContinueBatch && x.Runs.Count>0)) &&
                (x.Runs.Count==0 || x.Runs[0].DeviceId==terminal?.Id) &&
                (x.Request.DeviceId==null || x.Request.DeviceId==terminal?.Id) &&
                (x.Agent==null || (input.SupportsAI && terminal?.Id==x.AgentDevice && terminal?.Agent==x.Agent)) &&
                (terminal==null ||
                (x.Project==terminal.Project && (input.WindowsKit
                    ? x.Request.DeviceId==terminal.Id && SaveFixture.CanClaimKit(Published(RecipeKey(x.Project,x.Issue),x.Version).Recipe,input)
                    : SaveFixture.Matches(Published(RecipeKey(x.Project,x.Issue),x.Version).Recipe,input.SupportsVariants)))));
            if(next==null) return new {idle=true};
            var version=Published(RecipeKey(next.Project,next.Issue),next.Version);
            var run=new ReplayRun(Guid.NewGuid(),now,now.AddSeconds(version.Recipe.TimeoutSeconds),
                now.AddSeconds(30),[new(0,"claim",now)],DeviceId:terminal?.Id);
            next.Runs.Add(run);
            TraceReplay(next.Project,next.Issue,run.Id,next.Version);
            Save(key,new LeaseLink(next.Id,run.Id,terminal?.Id));
            Log(next.Project,null,"run.claim",run.Id,$"{next.Id} device {terminal?.Id}");
            Persist(index,next with {State="active"});
            return new {run,version,batchId=next.Id,next.Agent};
        }
        if(link==null || link.Device!=terminal?.Id) throw new Denied(403);
        var b=Batch(link.Batch);
        var r=b.Runs.Single(x=>x.Id==link.Run);
        string? KitVariant()=>SaveFixture.KitVariant(Published(RecipeKey(b.Project,b.Issue),b.Version).Recipe);
        object Status()
        {
            var movie=Load<Movie>(MovieKey(r.Id));
            if(input.Action=="status" && r.Phase=="collecting" && KitVariant() is string mode)
            {
                if(input.Run!=r.Id) throw new Denied(409);
                var verified=ReadKitMovie(b.Project,r.Id,movie,mode);
                return new {run=r,batchId=b.Id,state=b.State,recordingStored=verified!=null,
                    recordingReceipt=input.WindowsKit && terminal!=null && b.State=="active"?verified:null};
            }
            return new {run=r,batchId=b.Id,state=b.State,recordingStored=movie?.File!=null};
        }
        if(input.Action is "claim" or "status" or "resolveClaim") return Status();
        if(input.Run!=r.Id) throw new Denied(409);
        var receipt=$"queue/event/{r.Id}/{input.Sequence}";
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(input));
        if(Load<DispatchReceipt>(receipt) is {} seen)
        {
            if(seen.Digest!=digest) throw new Denied(409);
            return Status();
        }
        if(b.Runs[^1].Id!=r.Id || b.State is not ("active" or "stopping" or "blocked"))
            throw new Denied(409);
        if(input.Action=="heartbeat")
        {
            if(b.State=="active")
            {
                r=r with {LeaseUntil=now.AddSeconds(30)};
                b.Runs[^1]=r;
                Persist(index,b);
            }
            return Status();
        }
        if(input.Sequence!=r.Events.Count) throw new Denied(409);
        switch(input.Action)
        {
            case "recording" when input.Movie!=null && b.State!="blocked" && r.Phase!="cleanup":
                if(KitVariant()=="Exit" && input.Movie.Data!=null)
                {
                    if(b.State!="active" || r.Phase!="playing" || input.Movie is not {Reason:"interrupted",StepMs:not null})
                        throw new Denied(409);
                    // The fixture exits before diagnosis. Its partial recording can still be collected.
                    r=r with {Phase="collecting",Execution="failed"};
                }
                if(KitVariant() is "OriginalLayout" or "FixedLayout")
                {
                    if(b.State!="active" || r.Phase!="collecting") throw new Denied(409);
                    VerifyLayoutMovie(r.Id,input.Movie);
                }
                SaveMovie(b,r,input.Movie);
                break;
            case "restored" when b.State=="active" && r.Phase=="preparing":
                r=r with {Phase="playing"};
                break;
            case "played" when b.State=="active" && r.Phase=="playing" && KitVariant()!="Exit":
                r=r with {Phase="diagnosing"};
                break;
            case "diagnosed" when b.State=="active" && r.Phase=="diagnosing":
                var trial=input.Trial;
                if(trial is not {Status:"completed",Restored:true}) throw new Denied(400);
                var recipe=Published(RecipeKey(b.Project,b.Issue),b.Version).Recipe;
                SaveFixture.Validate(input,recipe,terminal!=null);
                var assessment=AssessTrial(b.Project,b.Issue,b.User,recipe,trial);
                BindLayout(r,recipe,input,assessment);
                Save("observed/"+r.Id,new TrialRecord(r.Id,b.Version,b.Request.Digest,b.Actor,now,trial,assessment));
                r=r with {Phase="collecting",Execution="completed",Verdict=assessment.Verdict,Trace=input.Trace};
                break;
            case "investigating" when b.State=="active" && b.Agent!=null && r.Trace!=null &&
                    r.Phase=="collecting" && r.Report==null:
                r=r with {Phase="investigating"};
                Log(b.Project,null,"ai.observe",r.Id,$"{b.Agent.Id} {b.Agent.Model} {b.Agent.Digest} step 1");
                break;
            case "investigated" when b.State=="active" && r.Phase=="investigating" && input.Report!=null:
                input.Report.Validate();
                r=r with {Phase="collecting",Report=input.Report};
                Log(b.Project,null,"ai.result",r.Id,$"{b.Agent!.Id} {r.Report.Status}");
                break;
            case "failed" or "stopped" when b.State!="blocked" && r.Phase!="cleanup":
                r=r with {Phase="cleanup",Collection="missing",Execution=r.Execution!="running"
                    ?r.Execution:b.State=="stopping"?"cancelled":r.Phase=="preparing"?"restoreFailed":"failed"};
                break;
            case "collected" or "missing" when r.Phase=="collecting" && (b.Agent==null || r.Report!=null):
                if(input.Action=="collected" && KitVariant() is string mode)
                {
                    // Deletion can race the receipt. Older kits omit the digest, so always recheck the vault.
                    var verified=ReadKitMovie(b.Project,r.Id,Load<Movie>(MovieKey(r.Id)),mode);
                    if(b.State!="active" || verified==null || ((mode!="Original" || input.WindowsKit || input.RecordingDigest!=null) &&
                        input.RecordingDigest!=verified.Sha256)) throw new Denied(409);
                }
                r=r with {Phase="cleanup",Collection=input.Action};
                break;
            case "cleanupFailed" when r.Phase=="cleanup" && b.State!="blocked":
                r=r with {Cleanup="failed"};
                b=b with {State="blocked"};
                break;
            case "released" when r.Phase=="cleanup":
                r=r with {Cleanup="released",Phase="finished"};
                var state=b.Cancelled!=null?"cancelled":
                    b.State=="blocked" || r.Execution!="completed" || r.Collection!="collected"?"failed":
                    b.Runs.Count<b.Request.Count?"waiting":"completed";
                b=b with {State=state};
                break;
            default: throw new Denied(409);
        }
        Log(b.Project,null,"run."+input.Action,r.Id,$"{b.Id} 実行 {r.Execution} ／ 判定 {r.Verdict} ／ 回収 {r.Collection} ／ 後処理 {r.Cleanup} ／ 端末 {link.Device}");
        r.Events.Add(new(input.Sequence,input.Action,now));
        b.Runs[^1]=r;
        if(input.Action=="released")
        {
            var target=Published(RecipeKey(b.Project,b.Issue),b.Version);
            RecordRegression(b.Project,b.Issue,new(b.Version,b.Number,r.Id,true),
                b.Cancelled!=null?"cancelled":Outcome(r,target.Recipe),b.Actor,b.Id);
        }
        Save(receipt,new DispatchReceipt(digest));
        Persist(index,b);
        return Status();
    }

    record LeaseLink(Guid Batch,Guid Run,Guid? Device=null);
}

static partial class AccessApi
{
    sealed class QueueEndpoint {}
    static void MapQueue(RouteGroupBuilder recipes)
    {
        recipes.MapGet("/playback",(HttpContext c,Guid id,Guid issue,int? version,int? baseline)=>
            Results.Ok(Db(c).Playback(id,issue,Actor(c).Id,version,baseline))).WithMetadata(new QueueEndpoint());
        var queue=recipes.MapGroup("/{version:int}/queue").WithMetadata(new QueueEndpoint());
        queue.MapGet("/history",(HttpContext c,Guid id,Guid issue,int version,bool? manual,int? before)=>
            Results.Ok(Db(c).RunHistory(id,issue,version,Actor(c).Id,manual==true,before)));
        queue.MapPost("/inspect",(HttpContext c,Guid id,Guid issue,int version,TrialPick pick)=>
            Results.Ok(Db(c).InspectRun(id,issue,version,Actor(c).Id,pick)));
        queue.MapGet("/agents",(HttpContext c,Guid id,Guid issue,int version)=>
            Results.Ok(Db(c).Agents(id,issue,version,Actor(c).Id)));
        queue.MapGet("/{batch:guid}/runs/{run:guid}/video",(HttpContext c,Guid id,Guid issue,int version,Guid batch,Guid run)=>
            Results.File(Db(c).PlayMovie(id,issue,version,batch,run,Actor(c).Id),"video/mp4",enableRangeProcessing:true));
        queue.MapPost("/",(HttpContext c,Guid id,Guid issue,int version,ReplayRequest body)=>
            Results.Ok(Db(c).Enqueue(id,issue,version,Actor(c),body)));
        queue.MapGet("/",(HttpContext c,Guid id,Guid issue,int version,int? number,Guid? requestId,bool? focus)=>
            Results.Ok(Db(c).QueueHistory(id,issue,version,Actor(c),number,requestId,focus:focus==true)));
        queue.MapPost("/{batch:guid}/cancel",(HttpContext c,Guid id,Guid issue,int version,Guid batch)=>
            Results.Ok(Db(c).Cancel(id,issue,version,batch,Actor(c))));
    }
}
