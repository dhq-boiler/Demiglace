
record ReplayRequest(Guid RequestId,string Digest,int Count,Guid? AgentId=null,Guid? DeviceId=null,int? Baseline=null);
record RunEvent(int Sequence,string Action,DateTimeOffset At);
record ReplayRun(Guid Id,DateTimeOffset Started,DateTimeOffset Deadline,DateTimeOffset LeaseUntil,
    List<RunEvent> Events,string Phase="preparing",string Execution="running",
    string Verdict="inconclusive",string Collection="pending",string Cleanup="pending",FixtureTrace? Trace=null,Investigation? Report=null,Guid? DeviceId=null);
record ReplayBatch(Guid Id,Guid Project,Guid Issue,int Version,Guid User,string Actor,ReplayRequest Request,
    DateTimeOffset Created,DateTimeOffset Expires,List<ReplayRun> Runs,string State="waiting",
    DateTimeOffset? Cancelled=null,string? CancelledBy=null,int Number=0,Guid? ClientId=null,Investigator? Agent=null,Guid? AgentDevice=null,string? DeviceName=null);
record Dispatch(string Action,Guid Lease,Guid Run=default,int Sequence=0,ManualTrial? Trial=null,FixtureTrace? Trace=null,MovieInput? Movie=null,
    Investigator? Agent=null,Investigation? Report=null,bool SupportsAI=false,Guid? ContinueBatch=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    bool SupportsVariants=false,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    bool WindowsKit=false,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    string? RecordingDigest=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    string? KitSymbols=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    string? LayoutImage=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    LayoutEvidence? Layout=null);
record DispatchReceipt(string Digest);
record QueueIndex(List<Guid> Active);

sealed partial class Store
{
    const string IndexKey="queue/active";
    QueueIndex Index()=>Load<QueueIndex>(IndexKey)??new([]);
    ReplayBatch Batch(Guid id)=>Load<ReplayBatch>($"queue/b/{id}")??throw new Denied(404);
    static string Series(Guid project,Guid issue,int version)=>$"queue/history/{project}/{issue}/{version}";
    void Persist(QueueIndex index,ReplayBatch b)
    {
        if(b.State is "restored" or "expired" or "revoked" or "blocked")
            Log(b.Project,null,"queue."+b.State,b.Id);
        Save($"queue/b/{b.Id}",b);
        if(b.State is not ("waiting" or "active" or "stopping" or "blocked"))
            index.Active.Remove(b.Id);
        Save(IndexKey,index);
    }

    public ReplayBatch Enqueue(Guid project,Guid issue,int version,Human actor,ReplayRequest input,Guid? clientId=null)
    {
        Require(project,actor.Id,"run");
        if((clientId!=null || input.AgentId!=null) && AiControl(project,issue).Stopped)throw new Denied(409);
        if(input.RequestId==Guid.Empty) throw new Denied(400);
        var request=$"queue/request/{actor.Id}/{input.RequestId}";
        if(Load<GuidRef>(request) is {} old)
        {
            var previous=Batch(old.Id);
            if(previous.Project!=project || previous.Issue!=issue || previous.Version!=version ||
                previous.Request!=input || previous.ClientId!=clientId) throw new Denied(409);
            return previous;
        }
        var published=Published(RecipeKey(project,issue),version);
        var recipe=published.Recipe;
        if(recipe.Capabilities==SaveFixture.Kit.Capabilities &&
            (SaveFixture.KitVariant(recipe)==null || input.DeviceId==null || input.Baseline!=null)) throw new Denied(400);
        Terminal? device=null;
        if(input.AgentId is Guid agent)
        {
            if(clientId!=null || !SaveFixture.SupportsAgent(recipe)) throw new Denied(400);
            device=Devices(project).Ids.Select(Device).SingleOrDefault(t=>t.Revoked==null && t.Agent?.Id==agent)
                ??throw new Denied(409);
        }
        if(input.DeviceId is Guid id)
        {
            if(!Devices(project).Ids.Contains(id) || Device(id).Revoked!=null ||
                (device!=null && device.Id!=id)) throw new Denied(409);
            device=Device(id);
        }
        if(SaveFixture.IsLayout(recipe) && device?.LayoutImage!=SaveFixture.LayoutImage) throw new Denied(409);
        if(input.Baseline is int baseline && (input.AgentId!=null || baseline<1 || baseline>=version ||
            !OnlyBuildChanged(Published(RecipeKey(project,issue),baseline).Recipe,recipe))) throw new Denied(400);
        if(input.Digest!=published.Digest) throw new Denied(409);
        if(input.Count is <1 or >10 || (input.Count>1 && !recipe.SafeRepeat) ||
            input.Count*recipe.TimeoutSeconds>86400) throw new Denied(400);
        var index=SweepQueue();
        if(index.Active.Count>=32) throw new Denied(429);
        if(index.Active.Select(Batch).Any(b=>b.Project==project && b.Issue==issue &&
            b.Version==version && b.User==actor.Id)) throw new Denied(409);
        var now=DateTimeOffset.UtcNow;
        var batch=new ReplayBatch(Guid.NewGuid(),project,issue,version,actor.Id,actor.Name,input,
            now,now.AddHours(24),[]);
        var series=Series(project,issue,version);
        int n=checked(Count(series)+1);
        batch=batch with {Number=n,ClientId=clientId,Agent=input.AgentId==null?null:device?.Agent,
            AgentDevice=input.AgentId==null?null:device?.Id,DeviceName=device?.Name};
        Save(series,new IssueCount(n));
        Save($"{series}/{n}",new GuidRef(batch.Id));
        Save(request,new GuidRef(batch.Id));
        index.Active.Add(batch.Id);
        Log(project,actor.Id,"queue.submit",batch.Id,$"{issue} v{version} x{input.Count} AI {input.AgentId} device {device?.Id} baseline {input.Baseline}");
        Persist(index,batch);
        return batch;
    }

    record GuidRef(Guid Id);
    public object QueueHistory(Guid project,Guid issue,int version,Human actor,int? number,Guid? requestId,bool limited=false,bool focus=false)
    {
        var p=Require(project,actor.Id,"read");
        var recipe=Published(RecipeKey(project,issue),version).Recipe;
        var index=SweepQueue();
        if(focus && number==null && requestId==null)
            number=index.Active.Select(Batch).FirstOrDefault(b=>b.Project==project && b.Issue==issue &&
                b.Version==version && b.User==actor.Id)?.Number;
        var series=Series(project,issue,version);
        int total=Count(series), n=number??total;
        if(requestId is null && number is null && total==0) return new {total};
        var key=requestId==null?$"{series}/{n}":$"queue/request/{actor.Id}/{requestId}";
        var batch=Batch((Load<GuidRef>(key)??throw new Denied(404)).Id);
        if(batch.Project!=project || batch.Issue!=issue || batch.Version!=version) throw new Denied(404);
        if(limited) return new {total,number=batch.Number,batch};
        return new {total,number=batch.Number,batch,waitingFor=WaitingFor(batch,index),movies=batch.Runs.Select(r=>MovieInfo(project,p.Members[actor.Id],r,recipe)).ToArray()};
    }

    public ReplayBatch Cancel(Guid project,Guid issue,int version,Guid id,Human actor)
    {
        Require(project,actor.Id,"run");
        var index=SweepQueue();
        var b=Batch(id);
        if(b.Project!=project || b.Issue!=issue || b.Version!=version) throw new Denied(404);
        if(b.User!=actor.Id) throw new Denied(403);
        if(b.State is "waiting" or "active")
        {
            Log(project,actor.Id,"queue.cancel",id);
            b=b with {Cancelled=DateTimeOffset.UtcNow,CancelledBy=actor.Name,
                State=b.State=="waiting"?"cancelled":"stopping"};
            Persist(index,b);
        }
        return b;
    }

    bool Allowed(ReplayBatch b)=>
        ((b.Agent==null && b.ClientId==null) || !AiControl(b.Project,b.Issue).Stopped) &&
        (b.Runs.FirstOrDefault()?.DeviceId is not Guid assigned || Device(assigned).Revoked==null) &&
        (b.Request.DeviceId is not Guid target || Device(target).Revoked==null) &&
        (b.AgentDevice is not Guid device || (Device(device) is {Revoked:null} t && t.Agent==b.Agent)) &&
        Load<Project>($"project/{b.Project}") is {} p &&
        p.Members.TryGetValue(b.User,out var grant) && grant.Allows("run") &&
        Load<Human>("user/"+b.Actor) is {Digest.Length:>0} h && h.Id==b.User &&
        (b.ClientId is not Guid key || Effective(Client(key),h));

    public void CheckQueue()
    {
        BeginAccess();
        SweepQueue();
        SweepOrders(false);
        FinishAccess();
    }

    public void FreezeQueue()
    {
        BeginAccess();
        SweepQueue(true);
        SweepOrders(true);
        FreezeRestoredDispatch();
        FinishAccess();
    }

    QueueIndex SweepQueue(bool restore=false,Guid? onlyProject=null)
    {
        var index=Index();
        var now=DateTimeOffset.UtcNow;
        foreach(var id in index.Active.ToArray())
        {
            var b=Batch(id);
            if(onlyProject!=null && b.Project!=onlyProject)continue;
            if(b.State=="blocked") continue;
            var reason=restore?"restored":now>=b.Expires?"expired":!Allowed(b)?"revoked":null;
            if(b.State=="waiting")
            {
                if(reason!=null) Persist(index,b with {State=reason});
                continue;
            }
            var r=b.Runs[^1];
            if(restore || now>=r.LeaseUntil || now>=r.Deadline || now>=b.Expires)
            {
                b.Runs[^1]=r with {Phase="cleanup",Cleanup="unknown",
                    Execution=r.Execution=="running"?reason??"expired":r.Execution,
                    Collection=r.Collection=="pending"?"unknown":r.Collection};
                Persist(index,b with {State="blocked"});
            }
            else if(reason!=null && b.State=="active")
                Persist(index,b with {State="stopping",Cancelled=now,CancelledBy=reason});
        }
        return index;
    }
}
