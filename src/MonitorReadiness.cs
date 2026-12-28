using System.Diagnostics;

record CapacityObservation(VmScope Scope,DateTimeOffset Observed,int? AvailableVms,int? QuotaVms);
record MonitorProbe(Guid Attempt,Guid Run,string Region,string Provider,Guid Refresh,Guid? Challenge,
    CapacityObservation? Observation=null,bool WatchSilence=false);
record MonitorResponse(Guid Process,Guid Refresh,Guid Challenge,long Tick,bool Ready,
    DateTimeOffset Issued=default,CapacityObservation? Observation=null,Guid? Requote=null,int ConsentVersion=0,
    bool WatchSilence=false);
record CapacityRequest(Guid Refresh);
record CapacityBasis(Guid Attempt,Guid Refresh,CapacityObservation Observation);

static partial class AccessApi
{
    static IResult ReceiveReadiness(HttpContext c,MonitorProbe input)
    {
        var target=AuthenticateMonitor(c,input.Attempt,input.Run,input.Region,input.Provider);
        return Db(c).ProbeMonitor(target,input);
    }
}

sealed partial class Store
{
    // Stopwatch ticks from a previous process must never authorize a restored reservation.
    static readonly Guid MonitorProcess=Guid.NewGuid();
    static string ProbeKey(Guid attempt)=>AttemptKey(attempt)+"/readiness";

    MonitorResponse CurrentProbe(Guid attempt,Guid refresh)
    {
        var response=Load<MonitorResponse>(ProbeKey(attempt))??throw new Denied(409);
        if(response.Process!=MonitorProcess || response.Refresh!=refresh ||
            Stopwatch.GetElapsedTime(response.Tick)>=TimeSpan.FromSeconds(15))throw new Denied(409);
        return response;
    }

    public IResult ProbeMonitor(RecoveryBinding target,MonitorProbe input)
    {
        var trial=Load<TrialReservation>(AttemptKey(input.Attempt))??throw new Denied(409);
        CheckMonitor(trial,target);
        if(trial.State!="held" || Occupant()!=trial.Attempt)
            throw new Denied(409);
        var refresh=VerifiedQuote(trial.Project,input.Refresh);
        if(refresh.Input.Previous!=trial.Quote || refresh.At<trial.HeldAt ||
            refresh.Selected!=trial.Scope.Id || !MatchesHeldMachine(trial,refresh))throw new Denied(409);
        var now=DateTimeOffset.UtcNow;
        if(trial.Deadline<=now)throw new Denied(409);
        var key=ProbeKey(trial.Attempt);
        if(input.Challenge==null)
        {
            var challenge=Guid.NewGuid();
            var version=Load<TrialConfirmation>(ConsentKey(trial.Attempt))?.Consent.Version??0;
            Save(key,new MonitorResponse(MonitorProcess,input.Refresh,challenge,Stopwatch.GetTimestamp(),false,now,
                ConsentVersion:version));
            return Results.Ok(new {challenge,trial.Scope,issued=now});
        }
        var probe=CurrentProbe(trial.Attempt,input.Refresh);
        if(probe.Observation!=null || probe.Challenge!=input.Challenge)throw new Denied(409);
        var sample=input.Observation;
        if(sample==null || sample.AvailableVms<0 || sample.QuotaVms<0)throw new Denied(400);
        if(sample.Scope!=trial.Scope || sample.Observed<probe.Issued || sample.Observed>now)throw new Denied(409);
        var reason=sample.AvailableVms==0?"capacity":sample.QuotaVms==0?"quota":
            sample.AvailableVms==null || sample.QuotaVms==null?"unknown":"ready";
        Save(key,probe with {Ready=reason=="ready",Observation=sample,WatchSilence=input.WatchSilence});
        Log(trial.Project,null,"cloud.rehearsal.monitor."+reason,trial.Attempt,input.Refresh.ToString("N"));
        if(reason!="ready")return Results.Ok(new {reason});
        return Results.NoContent();
    }

    public CloudQuote CapacityQuote(Guid project,Guid actor,Guid attempt,CapacityRequest request)
    {
        RequireRehearsalOperator(project,actor);
        var trial=ReadRehearsal(project,actor,attempt);
        var probe=CurrentProbe(attempt,request.Refresh);
        if(trial.State!="held" || Occupant()!=attempt || trial.Deadline<=DateTimeOffset.UtcNow ||
            probe.Observation is not {} observed || (observed.AvailableVms!=0 && observed.QuotaVms!=0))
            throw new Denied(409);
        if(probe.Requote is Guid existing)return ReadQuote(project,actor,existing);
        var input=ReadQuote(project,actor,probe.Refresh).Input;
        var offers=input.Offers.Select(o=>o.Scope!=trial.Scope?o:o with {
            Fit=o.Fit with {Capacity=observed.AvailableVms>0,Quota=observed.QuotaVms>0}
        }).ToArray();
        var result=Quote(project,actor,input with {Offers=offers},new(attempt,probe.Refresh,observed));
        Save(ProbeKey(attempt),probe with {Requote=result.Id});
        Log(project,actor,"cloud.rehearsal.requote",attempt,result.Id.ToString("N"));
        return result;
    }

    void RequireMonitorReady(TrialReservation trial,Guid refresh)
    {
        var probe=CurrentProbe(trial.Attempt,refresh);
        if(probe is not
            {Ready:true,Observation:{AvailableVms:>0,QuotaVms:>0}})throw new Denied(409);
        RequireConfirmed(trial,refresh,probe);
        if(probe.WatchSilence) Save(WatchKey(trial.Attempt),new MonitorWatch(DateTimeOffset.UtcNow));
    }
}
