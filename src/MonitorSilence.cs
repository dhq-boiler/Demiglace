record MonitorProgress(Guid Attempt,Guid Run,string Region,string Provider,DateTimeOffset Observed);
record MonitorWatch(DateTimeOffset Last,DateTimeOffset? FirstEmpty=null)
{
    public bool Active(string state)=>state is "submitted" or "unknown" ||
        (state=="blocked" && FirstEmpty!=null);
}

static partial class AccessApi
{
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

    public void CheckMonitorSilence()
    {
        BeginAccess();
        if(Occupant() is Guid id && Load<MonitorWatch>(WatchKey(id)) is {} watch &&
            DateTimeOffset.UtcNow-watch.Last>=SilenceLimit &&
            Load<TrialReservation>(AttemptKey(id)) is {SubmittedAt:{} start} trial && watch.Active(trial.State))
        {
            var binding=AccessApi.ConfiguredMonitor()??throw new Denied(409);
            CheckMonitor(trial,binding);
            var now=DateTimeOffset.UtcNow;
            RecordRecovery(binding,new(id,binding.Run,binding.Region,"inventory-stale",now,
                (int)(now-start).TotalSeconds,["Unknown"],null,Provider:binding.Provider));
        }
        FinishAccess();
    }
}
