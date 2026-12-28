record MonitorProgress(Guid Attempt,Guid Run,string Region,string Provider,DateTimeOffset Observed);
record MonitorWatch(DateTimeOffset Last);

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
        if(trial.State=="blocked")return;
        if(now-watch.Last>=SilenceLimit)throw new Denied(409);
        Save(WatchKey(id),new MonitorWatch(observed));
    }

    public void CheckMonitorSilence()
    {
        BeginAccess();
        if(Occupant() is Guid id && Load<MonitorWatch>(WatchKey(id)) is {} watch &&
            DateTimeOffset.UtcNow-watch.Last>=SilenceLimit &&
            Load<TrialReservation>(AttemptKey(id)) is {State:"submitted" or "unknown",SubmittedAt:{} start} trial)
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
