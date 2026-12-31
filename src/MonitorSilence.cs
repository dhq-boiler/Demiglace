record MonitorProgress(Guid Attempt,Guid Run,string Region,string Provider,DateTimeOffset Observed);
record MonitorDeadline(Guid Attempt,Guid Run,string Region,string Provider,Guid Refresh);
record MonitorWatch(DateTimeOffset Last,DateTimeOffset? FirstEmpty=null,bool WaitingForFirst=false)
{
    // A short deadline can block the trial before the very first inventory report.
    public bool Active(string state)=>state is "submitted" or "unknown" ||
        (state=="blocked" && (WaitingForFirst || FirstEmpty!=null));
}

static partial class AccessApi
{
    static IResult ReceiveDeadline(HttpContext c,MonitorDeadline input)
    {
        var binding=AuthenticateMonitor(c,input.Attempt,input.Run,input.Region,input.Provider);
        return Results.Ok(Db(c).ReadMonitorDeadline(binding,input.Refresh));
    }

    static IResult ReceiveProgress(HttpContext c,MonitorProgress input)
    {
        var binding=AuthenticateMonitor(c,input.Attempt,input.Run,input.Region,input.Provider);
        Db(c).RecordProgress(binding,input.Observed);
        return Results.NoContent();
    }
}

sealed partial class Store
{
    static string WatchKey(Guid attempt)=>AttemptKey(attempt)+"/watch";
    // Give the observer's 60-second inventory alarm priority over the fallback.
    static readonly TimeSpan SilenceLimit=TimeSpan.FromSeconds(75);

    public object ReadMonitorDeadline(RecoveryBinding binding,Guid refresh)
    {
        var trial=Load<TrialReservation>(AttemptKey(binding.Attempt))??throw new Denied(409);
        CheckMonitor(trial,binding);
        if(Occupant()!=trial.Attempt || trial.Refresh!=refresh || trial.SubmittedAt==null ||
           trial.State is not ("submitted" or "unknown" or "blocked"))throw new Denied(409);
        return new {trial.SubmittedAt,trial.Deadline};
    }

    public void RecordProgress(RecoveryBinding binding,DateTimeOffset observed)
    {
        var id=binding.Attempt;
        var trial=Load<TrialReservation>(AttemptKey(id))??throw new Denied(409);
        CheckMonitor(trial,binding);
        var watch=Load<MonitorWatch>(WatchKey(id))??throw new Denied(409);
        var now=DateTimeOffset.UtcNow;
        if(Occupant()!=id || trial.State is not ("submitted" or "unknown" or "blocked") ||
            observed>now || now-observed>=TimeSpan.FromSeconds(15) || observed<=watch.Last)
            throw new Denied(409);
        if(watch.Active(trial.State) && now-watch.Last>=SilenceLimit)throw new Denied(409);
        Save(WatchKey(id),new MonitorWatch(observed,watch.FirstEmpty??observed));
    }

    void ResetEmptyWatch(Guid id,DateTimeOffset seen)
    {
        var key=WatchKey(id);
        if(Load<MonitorWatch>(key) is not {} watch || seen<watch.FirstEmpty)return;
        // A late warning can invalidate the pair without making an older pulse acceptable again.
        Save(key,new MonitorWatch(seen>watch.Last?seen:watch.Last));
    }

    void RecordMonitorWarning(RecoveryBinding binding,string reason,DateTimeOffset start,DateTimeOffset now)
    {
        RecordRecovery(binding,new(binding.Attempt,binding.Run,binding.Region,reason,now,
            (int)(now-start).TotalSeconds,["Unknown"],null,Provider:binding.Provider));
    }

    public void CheckMonitorTimers()
    {
        BeginAccess();
        if(Occupant() is Guid id && Load<TrialReservation>(AttemptKey(id)) is
           {SubmittedAt:{} start,MonitorRun:not null,State:"submitted" or "unknown" or "blocked"} trial)
        {
            var now=DateTimeOffset.UtcNow;
            var stale=Load<MonitorWatch>(WatchKey(id)) is {} watch && watch.Active(trial.State) &&
                now-watch.Last>=SilenceLimit;
            if(stale || trial.Deadline<=now)
            {
                var binding=AccessApi.ConfiguredMonitor()??throw new Denied(409);
                CheckMonitor(trial,binding);
                if(trial.Deadline<=now)RecordMonitorWarning(binding,"deadline",start,now);
                if(stale)RecordMonitorWarning(binding,"inventory-stale",start,now);
            }
        }
        FinishAccess();
    }
}
