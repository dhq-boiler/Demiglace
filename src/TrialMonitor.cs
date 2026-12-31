record MonitorIdentity(Guid Issue,Guid Recipient,string Credential);
record ResidualObservation(DateTimeOffset At,string? Reason=null,string[]? Remaining=null);

sealed partial class Store
{
    void VerifyTrialMode(TrialReservation trial,bool reserving=false)
    {
        var binding=AccessApi.ConfiguredMonitor();
        if(trial.MonitorRun!=null)
        {
            if(binding==null)throw new Denied(409);
            CheckMonitor(trial,binding,reserving);
        }
        else if(binding?.RehearsalQuote!=null &&
            (binding.RehearsalQuote==trial.Quote || binding.Attempt==trial.Attempt))throw new Denied(409);
    }

    void CheckMonitor(TrialReservation trial,RecoveryBinding binding,bool reserving=false)
    {
        if(binding.Project!=trial.Project || binding.Attempt!=trial.Attempt ||
            binding.RehearsalQuote!=trial.Quote || binding.Replaces!=trial.Replaces ||
            binding.Run==Guid.Empty || binding.Run!=trial.MonitorRun ||
            binding.Provider is not ("aws" or "azure" or "gcp") || binding.Provider!=trial.Scope.Provider ||
            !trial.SimulationOnly || binding.Region!=trial.Scope.Region ||
            binding.Until<=trial.Deadline || binding.TokenHash is not {Length:64} ||
            !binding.TokenHash.All(Uri.IsHexDigit)) throw new Denied(409);
        Require(binding.Project,binding.Recipient,"manage");
        Require(binding.Project,binding.Recipient,"read");
        GetIssue(binding.Project,binding.Issue);
        var identity=new MonitorIdentity(binding.Issue,binding.Recipient,
            Hash(Convert.FromHexString(binding.TokenHash)));
        var key=AttemptKey(trial.Attempt)+"/monitor";
        if(!reserving)
        {
            var saved=Load<MonitorIdentity>(key);
            // Older snapshots must remain recoverable, but may not authorize a new submission.
            if(saved!=identity && (saved!=null || trial.Replaces!=null || trial.State=="held"))
                throw new Denied(409);
            return;
        }
        // A later switch must not reactivate credentials from any earlier link.
        var chain=SandboxLedger+"monitor/"+(trial.InitialQuote??trial.Quote)+"/";
        var runKey=chain+"run/"+binding.Run;
        var credentialKey=chain+"credential/"+identity.Credential;
        if(trial.Replaces is Guid prior)
        {
            var previous=Load<MonitorIdentity>(AttemptKey(prior)+"/monitor");
            if(previous==null || previous.Issue!=identity.Issue || previous.Recipient!=identity.Recipient ||
                Load<TrialSlot>(runKey)!=null || Load<TrialSlot>(credentialKey)!=null)throw new Denied(409);
        }
        Save(key,identity);
        Save(runKey,new TrialSlot(trial.Attempt));
        Save(credentialKey,new TrialSlot(trial.Attempt));
    }

    TrialBalance ReleaseTrial(TrialReservation trial,TrialBalance balance)
    {
        if(Occupant()!=trial.Attempt || balance.Reserved!=trial.HeldYen) throw new Denied(409);
        Save(SandboxLedger+"slot",new TrialSlot(null));
        return balance with {Reserved=0,Pending=balance.Pending+trial.HeldYen};
    }

    static bool BreaksEmptySequence(RecoveryAlert alert) =>
        alert.Reason is "invalid-input" or "inventory-stale" or "contradictory-inventory" or "creation-unknown" or "resources-present" ||
        // An unknown remainder after failed cleanup invalidates the scan. A missed heartbeat alone does not.
        (alert.Reason=="cleanup-failed" && alert.Remaining.Length!=0) ||
        alert.Remaining.Any(kind=>kind!="Unknown");

    const int EmptyScanIntervalSeconds=30;
    static readonly TimeSpan ClosureFreshness=TimeSpan.FromSeconds(30);

    void ApplyMonitor(RecoveryBinding target,RecoveryAlert alert)
    {
        var trial=Load<TrialReservation>(AttemptKey(target.Attempt))??throw new Denied(409);
        CheckMonitor(trial,target);
        var now=DateTimeOffset.UtcNow;
        var earliest=trial.SubmittedAt;
        // A held backup may have no dispatch time. Pre-restore scans cannot close the restored slot.
        if(target.Provider!="aws" && Load<TrialRestore>(SandboxLedger+"restored") is {} restore &&
            trial.HeldAt<=restore.At && (earliest==null || earliest<restore.At))earliest=restore.At;
        if(earliest is not {} submitted || alert.At<submitted || alert.At>now)
            throw new Denied(409);
        if(alert.Reason=="deadline" && alert.At<trial.Deadline)throw new Denied(409);
        // A delayed warning remains auditable but must never reclaim another trial's slot.
        if(trial.State is "pending" or "settled")return;
        if(trial.State is not ("submitted" or "unknown" or "blocked"))throw new Denied(409);
        var key=AttemptKey(trial.Attempt)+"/last-residual";
        var last=Load<ResidualObservation>(key);
        var next=trial with {Revision=trial.Revision+1};
        if(alert.Reason=="closed")
        {
            // The periodic sweep may not have run yet after a restart.
            if(Load<MonitorWatch>(WatchKey(trial.Attempt)) is {} watch &&
               (watch.FirstEmpty==null || watch.FirstEmpty!=alert.FirstEmpty || alert.Observed<watch.Last ||
                now-watch.Last>=SilenceLimit))throw new Denied(409);
            if((target.Provider!="aws" && !alert.CreationSettled) ||
                alert.Remaining.Length!=0 || alert.FirstEmpty is not {} first || first<submitted ||
                last!=null && first<=last.At ||
                alert.Observed is not {} observed || observed-first<TimeSpan.FromSeconds(EmptyScanIntervalSeconds) ||
                observed>alert.At || alert.At-observed>=ClosureFreshness ||
                (target.Provider!="aws" && now-observed>=ClosureFreshness))throw new Denied(409);
            Save(BalanceKey(trial.Month),ReleaseTrial(trial,Balance(trial.Month)));
            next=next with {State="pending",ConfirmedAt=observed};
        }
        else
        {
            if(BreaksEmptySequence(alert))
            {
                var seen=alert.Observed??alert.At;
                if(seen> alert.At || seen<submitted)throw new Denied(409);
                if(last==null || last.At<seen)
                {
                    ResetEmptyWatch(trial.Attempt,seen);
                    Save(key,new ResidualObservation(seen,alert.Reason,alert.Remaining.Distinct().ToArray()));
                    var reason=alert.Remaining.Any(kind=>kind!="Unknown")?"residual":"inventory-gap";
                    Log(trial.Project,null,"cloud.rehearsal.monitor."+reason,trial.Attempt,seen.ToString("O"));
                }
            }
            if(trial.State=="blocked")return;
            next=next with {State="blocked"};
        }
        Save(AttemptKey(trial.Attempt),next);
        Log(trial.Project,null,"cloud.rehearsal.monitor."+next.State,trial.Attempt,target.Run.ToString("N"));
    }
}
