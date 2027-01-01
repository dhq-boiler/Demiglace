using System.Diagnostics;
using System.Text.Json.Serialization;

record LaunchChecks(bool? CanCreate,bool? CanInspect,bool? CanDelete,int? WorkSeconds,int? RecoverySeconds);
// Existing capacity quotes are verified against their original serialized journal digest.
record CapacityObservation(VmScope Scope,DateTimeOffset Observed,int? AvailableVms,int? QuotaVms,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] LaunchChecks? Checks=null);
record MonitorProbe(Guid Attempt,Guid Run,string Region,string Provider,Guid Refresh,Guid? Challenge,
    CapacityObservation? Observation=null,bool WatchSilence=false);
record MonitorResponse(Guid Process,Guid Refresh,Guid Challenge,long Tick,bool Ready,
    DateTimeOffset Issued=default,CapacityObservation? Observation=null,Guid? Requote=null,int ConsentVersion=0,
    bool WatchSilence=false,Guid? ObservationId=null);
record CapacityRequest(Guid Refresh,Guid? ObservationId=null);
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
    static readonly TimeSpan ProbeWindow=TimeSpan.FromSeconds(15);
    static string ProbeKey(Guid attempt)=>AttemptKey(attempt)+"/readiness";

    static string ReadinessReason(CapacityObservation sample,int upperSeconds)
    {
        var checks=sample.Checks;
        if(checks==null)return "unknown";
        if(checks.CanCreate==false || checks.CanInspect==false || checks.CanDelete==false)return "permission";
        if(checks.CanCreate!=true || checks.CanInspect!=true || checks.CanDelete!=true ||
            checks.WorkSeconds is not int work || checks.RecoverySeconds is not int recovery)return "unknown";
        if(work<1 || recovery<EmptyScanIntervalSeconds || (long)work+recovery>upperSeconds)return "recovery-window";
        if(sample.AvailableVms==0)return "capacity";
        if(sample.QuotaVms==0)return "quota";
        return sample.AvailableVms>0 && sample.QuotaVms>0?"ready":"unknown";
    }

    MonitorResponse CurrentProbe(Guid attempt,Guid refresh)
    {
        var response=Load<MonitorResponse>(ProbeKey(attempt))??throw new Denied(409);
        if(response.Process!=MonitorProcess || response.Refresh!=refresh ||
            Stopwatch.GetElapsedTime(response.Tick)>=ProbeWindow)throw new Denied(409);
        return response;
    }

    (object? Readiness,CloudQuote? VerifiedRefresh) TrialReadiness(TrialReservation trial,Guid actor)
    {
        if(trial.MonitorRun==null || Load<MonitorResponse>(ProbeKey(trial.Attempt)) is not {} probe)
            return default;
        var sample=probe.Observation;
        bool held=trial.State=="held";
        if(!held && sample==null)return default;
        if(sample!=null && sample.Scope!=trial.Scope || trial.Refresh!=null && trial.Refresh!=probe.Refresh)
            throw new Denied(409);
        var quote=ReadQuote(trial.Project,actor,probe.Refresh);
        if(quote.Input.Previous!=trial.Quote || quote.Selected!=trial.Scope.Id ||
            quote.Input.Offers.SingleOrDefault(o=>o.Scope==trial.Scope) is not {} offer)throw new Denied(409);
        var reason=sample==null?null:ReadinessReason(sample,offer.UpperSeconds);
        var remaining=held && probe.Process==MonitorProcess
            ? Math.Min((ProbeWindow-Stopwatch.GetElapsedTime(probe.Tick)).TotalMilliseconds,
                (trial.Deadline-DateTimeOffset.UtcNow).TotalMilliseconds) : 0;
        var remainingMs=(int)Math.Max(0,remaining);
        var state=!held?"history":probe.Process!=MonitorProcess?"restarted":
            remainingMs==0?"expired":sample==null?"checking":"observed";
        var member=Find(trial.Project,actor).Members[actor];
        var manual=quote.Input.Demand.Manual!=null;
        bool canRequote=state=="observed" && reason is ("capacity" or "quota") && !manual &&
            probe.Requote==null && member.Allows("manage") && member.Allows("run");
        // The challenge belongs only to the monitor. A separate ID pins the displayed observation.
        return (new {state,reason,remainingMs,probe.Refresh,probe.Requote,manual,
            observationId=canRequote?probe.ObservationId:null,observed=sample?.Observed,
            availableVms=sample?.AvailableVms,quotaVms=sample?.QuotaVms,checks=sample?.Checks,
            offer.UpperSeconds,minRecoverySeconds=EmptyScanIntervalSeconds},quote);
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
        var upper=refresh.Input.Offers.Single(o=>o.Scope==trial.Scope).UpperSeconds;
        var reason=ReadinessReason(sample,upper);
        Save(key,probe with {Ready=reason=="ready",Observation=sample,WatchSilence=input.WatchSilence,
            ObservationId=Guid.NewGuid()});
        var checks=sample.Checks;
        Log(trial.Project,null,"cloud.rehearsal.monitor."+reason,trial.Attempt,
            $"{input.Refresh:N} observed={sample.Observed:O} capacity={sample.AvailableVms} quota={sample.QuotaVms} "+
            $"create={checks?.CanCreate} inspect={checks?.CanInspect} delete={checks?.CanDelete} "+
            $"work={checks?.WorkSeconds} recovery={checks?.RecoverySeconds} upper={upper}");
        if(reason!="ready")return Results.Ok(new {reason});
        return Results.NoContent();
    }

    public CloudQuote CapacityQuote(Guid project,Guid actor,Guid attempt,CapacityRequest request)
    {
        RequireRehearsalOperator(project,actor);
        var trial=ReadRehearsal(project,actor,attempt);
        var probe=CurrentProbe(attempt,request.Refresh);
        if(trial.State!="held" || Occupant()!=attempt || trial.Deadline<=DateTimeOffset.UtcNow ||
            request.ObservationId!=null && request.ObservationId!=probe.ObservationId ||
            probe.Observation is not {} observed)
            throw new Denied(409);
        var input=ReadQuote(project,actor,probe.Refresh).Input;
        var upper=input.Offers.Single(o=>o.Scope==trial.Scope).UpperSeconds;
        if(ReadinessReason(observed,upper) is not ("capacity" or "quota"))throw new Denied(409);
        if(probe.Requote is Guid existing)return ReadQuote(project,actor,existing);
        var offers=input.Offers.Select(o=>o.Scope!=trial.Scope?o:o with {
            Fit=o.Fit with {Capacity=observed.AvailableVms>0,Quota=observed.QuotaVms>0}
        }).ToArray();
        var initial=ReadQuote(project,actor,trial.InitialQuote??trial.Quote);
        var result=Quote(project,actor,input with {Offers=offers},(new CapacityBasis(attempt,probe.Refresh,observed),initial));
        Save(ProbeKey(attempt),probe with {Requote=result.Id});
        Log(project,actor,"cloud.rehearsal.requote",attempt,result.Id.ToString("N"));
        return result;
    }

    void RequireCapacityObservation(TrialReservation trial,CloudQuote replacement)
    {
        // A saved quote can outlive the process or the observation that justified switching.
        var basis=replacement.CapacityBasis??throw new Denied(409);
        var probe=CurrentProbe(trial.Attempt,basis.Refresh);
        var offer=replacement.Input.Offers.SingleOrDefault(o=>o.Scope==trial.Scope);
        if(probe.Requote!=replacement.Id || probe.Observation is not {} observed ||
            observed!=basis.Observation || observed.Scope!=trial.Scope || offer==null ||
            ReadinessReason(observed,offer.UpperSeconds) is not ("capacity" or "quota"))
            throw new Denied(409);
    }

    void RequireMonitorReady(TrialReservation trial,Guid refresh,int upperSeconds)
    {
        var probe=CurrentProbe(trial.Attempt,refresh);
        if(!probe.Ready || probe.Observation is not {} sample || sample.Scope!=trial.Scope ||
            ReadinessReason(sample,upperSeconds)!="ready")throw new Denied(409);
        RequireConfirmed(trial,refresh,probe);
        if(Stopwatch.GetElapsedTime(probe.Tick)>=ProbeWindow)throw new Denied(409);
        if(probe.WatchSilence) Save(WatchKey(trial.Attempt),new MonitorWatch(DateTimeOffset.UtcNow,WaitingForFirst:true));
    }
}
