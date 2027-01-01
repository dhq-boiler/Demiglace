using System.Text.Json;
using System.Text.Json.Serialization;

record TrialHold(Guid Attempt,Guid Quote,Guid? MonitorRun=null,Guid? Replaces=null);
record TrialChange(int Revision,string Action,Guid? Refresh=null,decimal? ActualYen=null,Guid? Run=null);
record TrialReceipt(TrialChange Change,Guid Actor);
record TrialReservation(Guid Project,Guid Attempt,Guid Quote,VmScope Scope,DateOnly Month,
    DateTimeOffset HeldAt,DateTimeOffset Deadline,decimal HeldYen,int Revision,string State,
    Guid? Refresh=null,decimal? ActualYen=null,bool SimulationOnly=true,
    Guid? MonitorRun=null,DateTimeOffset? SubmittedAt=null,DateTimeOffset? ConfirmedAt=null,
    Guid? Replaces=null,Guid? InitialQuote=null);
record TrialSlot(Guid? Attempt);
record TrialRestore(DateTimeOffset At);
record TrialRecoveryTiming(int ExpectedSeconds,int UpperSeconds,int ElapsedSeconds);
record TrialRecoveryRow(TrialReservation Trial,decimal? Estimate,bool Synthetic,object? Readiness,
    RecoveryWarning[]? RecoveryWarnings,ResidualObservation? LastInterruption,ConfirmationLink? ConfirmationTarget,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] TrialRecoveryTiming? RecoveryTiming);
record TrialBalance(decimal Reserved=0,decimal Pending=0,decimal Settled=0)
{
    public decimal Remaining=>3000-Reserved-Pending-Settled;
}

sealed partial class Store
{
    const string SandboxLedger="cloud/rehearsal/v1/";
    static string AttemptKey(Guid attempt)=>SandboxLedger+"attempt/"+attempt;
    static string HoldKey(Guid quote)=>SandboxLedger+"quote/"+quote;
    static string BalanceKey(DateOnly month)=>SandboxLedger+"balance/"+month.ToString("yyyy-MM");
    internal static DateOnly TrialMonth(DateTimeOffset instant)
    {
        var local=instant.ToOffset(TimeSpan.FromHours(9));
        return new(local.Year,local.Month,1);
    }

    TrialBalance Balance(DateOnly month)
    {
        var balance=Load<TrialBalance>(BalanceKey(month))??new();
        if(balance.Reserved<0 || balance.Pending<0 || balance.Settled<0) throw new Denied(503);
        return balance;
    }

    Guid? Occupant()=>Load<TrialSlot>(SandboxLedger+"slot")?.Attempt;

    void FreezeRestoredDispatch()
    {
        // A snapshot taken before reservation may still contain the original unspent quote.
        BeginRestoredHistory();
        var restored=DateTimeOffset.UtcNow;
        Save(SandboxLedger+"restored",new TrialRestore(restored));
        if(Occupant() is not Guid attempt)return;
        var trial=Load<TrialReservation>(AttemptKey(attempt))??throw new InvalidDataException("Missing occupied trial");
        if(trial.Scope.Provider is not ("azure" or "gcp"))return;
        ResetEmptyWatch(attempt,restored);
        if(trial.State=="blocked")return;
        if(trial.Attempt!=attempt || trial.State is not ("held" or "submitted" or "unknown") ||
            Balance(trial.Month).Reserved!=trial.HeldYen)
            throw new InvalidDataException("Invalid restored trial");
        // The backup may predate a successful dispatch. Retain both the slot and its budget.
        Save(AttemptKey(attempt),trial with {State="blocked",Revision=checked(trial.Revision+1)});
        Log(trial.Project,null,"cloud.rehearsal.restore.blocked",attempt,trial.State);
    }

    public object RehearsalBalance(Guid project,Guid actor)
    {
        RequireQuoteReader(project,actor);
        var month=TrialMonth(DateTimeOffset.UtcNow);
        var current=Occupant();
        TrialReservation? own=null;
        if(current is Guid attempt)
        {
            var record=Load<TrialReservation>(AttemptKey(attempt))??throw new Denied(503);
            if(record.Project==project) own=record;
        }
        return new {simulationOnly=true,month,balance=Balance(month),busy=current!=null,dispatchBlocked=!DispatchMatches(),own};
    }

    public object TrialHistory(Guid project,Guid actor,int? before,bool withRecovery)
    {
        var summary=RehearsalBalance(project,actor);
        var key=SandboxLedger+"history/"+project;
        int total=Count(key);
        if(before is <=0 || before>total) throw new Denied(400);
        int end=before-1??total;
        int start=Math.Max(0,end-12);
        var items=new List<object>();
        for(int i=end;i>start;i--)
        {
            var id=Load<TrialSlot>($"{key}/{i}")?.Attempt??throw new Denied(503);
            var trial=ReadRehearsal(project,actor,id);
            var quote=ReadQuote(project,actor,trial.Quote);
            var estimate=quote.Rows.Single(row=>row.Id==quote.Selected).TrialYen;
            var synthetic=quote.Input.Offers.All(o=>o.Rate.Source=="synthetic");
            var (readiness,verifiedRefresh)=TrialReadiness(trial,actor);
            var lastInterruption=trial.State=="blocked" ? Load<ResidualObservation>(AttemptKey(id)+"/last-residual") : null;
            var confirmationTarget=ConfirmationTarget(trial,actor);
            items.Add(withRecovery
                ? new TrialRecoveryRow(trial,estimate,synthetic,readiness,RecoveryWarnings(trial),
                    lastInterruption,confirmationTarget,RecoveryTiming(trial,actor,verifiedRefresh))
                : new {trial,estimate,synthetic,readiness,lastInterruption,confirmationTarget});
        }
        int? next=start>0 ? start+1 : null;
        return withRecovery
            ? new {summary,items,total,next,asOf=DateTimeOffset.UtcNow}
            : new {summary,items,total,next};
    }

    public TrialReservation ReadRehearsal(Guid project,Guid actor,Guid attempt)
    {
        RequireQuoteReader(project,actor);
        var reservation=Load<TrialReservation>(AttemptKey(attempt));
        if(reservation==null || reservation.Project!=project) throw new Denied(404);
        if(reservation.Attempt!=attempt)throw new Denied(409);
        return reservation;
    }

    (CloudQuote Source,VmOffer Offer,int Seconds)? MeasuredTrial(TrialReservation trial,Guid actor,
        DateTimeOffset now,CloudQuote? verifiedRefresh=null)
    {
        if(!trial.SimulationOnly || trial.MonitorRun==null || trial.State is not ("pending" or "settled") ||
            trial.Refresh is not Guid refresh || trial.SubmittedAt is not {} start ||
            trial.ConfirmedAt is not {} end || end-start<TimeSpan.FromSeconds(EmptyScanIntervalSeconds) || end>now)
            return null;
        // The estimate and limit may change after the hold. Only the quote bound at dispatch applies.
        var source=verifiedRefresh??ReadQuote(trial.Project,actor,refresh);
        var offer=source.Input.Offers.SingleOrDefault(o=>o.Scope==trial.Scope);
        if(source.Id!=refresh || Load<TrialSlot>(HoldKey(refresh))?.Attempt!=trial.Attempt ||
            Load<TrialSlot>(HoldKey(trial.Quote))?.Attempt!=trial.Attempt || !source.SimulationOnly ||
            offer==null || source.Selected!=trial.Scope.Id || source.Input.Previous!=trial.Quote ||
            source.At<trial.HeldAt || source.At>start || start.AddSeconds(offer.UpperSeconds)!=trial.Deadline)
            throw new Denied(409);
        return (source,offer,checked((int)Math.Ceiling((end-start).TotalSeconds)));
    }

    TrialRecoveryTiming? RecoveryTiming(TrialReservation trial,Guid actor,CloudQuote? verifiedRefresh)
    {
        if(MeasuredTrial(trial,actor,DateTimeOffset.UtcNow,verifiedRefresh) is not {} measured)return null;
        return new(measured.Offer.Seconds,measured.Offer.UpperSeconds,measured.Seconds);
    }

    public object QuoteDetail(Guid project,Guid actor,Guid id,bool withTrial)
    {
        var quote=CheckedQuote(project,actor,id);
        if(!withTrial)return quote;
        if(quote.PublicBasis!=null)return new {quote,billing=ReadInvoice(project,id)};
        string? state=null;
        if(Load<TrialSlot>(HoldKey(id)) is {} slot)
        {
            if(slot.Attempt is not Guid attempt)throw new Denied(503);
            var trial=ReadRehearsal(project,actor,attempt);
            if(trial.Quote!=id && trial.Refresh!=id)throw new Denied(503);
            state=trial.State;
        }
        if(state==null && CurrentConsent(project,actor,quote) is {} confirmation)
        {
            var trial=ReadRehearsal(project,actor,confirmation.Attempt);
            return new {quote,confirmation,trial.Deadline,trial.HeldYen,issueNumber=GetIssue(project,confirmation.Issue).Number};
        }
        if(state==null && MonitoredParent(project,actor,quote)!=null)
            return new {quote,monitoredRefresh=true};
        return new {quote,trialState=state};
    }

    static (VmOffer Offer,decimal Held) CheckRehearsalQuote(CloudQuote quote,DateTimeOffset now,CloudQuote? initial=null)
    {
        var input=quote.Input;
        // Reference-only rates do not attest to a working guest, account or capacity.
        if(quote.PublicBasis!=null || quote.Selected==null || input.Demand.Count!=1 ||
            input.Ledger is not {Settled:0,Reserved:0,Pending:0} ||
            quote.At>now || now-quote.At>=TimeSpan.FromMinutes(15)) throw new Denied(409);
        if(quote.CapacityBasis!=null && initial==null)throw new Denied(409);
        var check=CloudPricing.Compare(input,now,initial:quote.CapacityBasis==null?null:initial);
        if(check.Selected!=quote.Selected) throw new Denied(409);
        var offer=input.Offers.Single(o=>o.Scope.Id==quote.Selected);
        var amount=check.Rows.Single(r=>r.Id==quote.Selected).RequiredYen;
        if(amount is null or <=0 or >500 || TrialMonth(now)!=TrialMonth(now.AddSeconds(offer.UpperSeconds)))
            throw new Denied(409);
        return (offer,amount.Value);
    }

    bool MatchesHeldMachine(TrialReservation trial,CloudQuote refresh)
    {
        var offer=refresh.Input.Offers.SingleOrDefault(o=>o.Scope==trial.Scope);
        return offer!=null && SameMachine(VerifiedQuote(trial.Project,trial.Quote),offer);
    }

    void RequireRehearsalOperator(Guid project,Guid actor)
    {
        var p=Require(project,actor,"manage");
        if(!p.Members[actor].Allows("run")) throw new Denied(403);
    }

    public TrialReservation ReserveTrial(Guid project,Guid actor,TrialHold input)
    {
        RequireRehearsalOperator(project,actor);
        RequireDispatchMatch();
        if(input.Attempt==Guid.Empty || input.Quote==Guid.Empty) throw new Denied(400);
        if(Load<TrialReservation>(AttemptKey(input.Attempt)) is {} previous)
        {
            if(previous.Project!=project || previous.Quote!=input.Quote || previous.MonitorRun!=input.MonitorRun ||
                previous.Replaces!=input.Replaces)
                throw new Denied(409);
            return previous;
        }
        var quote=ReadQuote(project,actor,input.Quote);
        if(quote.CapacityBasis is {} basis && input.Replaces!=basis.Attempt)throw new Denied(409);
        if(Occupant()!=input.Replaces || Load<TrialSlot>(HoldKey(input.Quote))!=null) throw new Denied(409);
        var prior=input.Replaces is Guid replaced?ReadRehearsal(project,actor,replaced):null;
        var initial=prior==null?null:ReadQuote(project,actor,prior.InitialQuote??prior.Quote);
        var now=DateTimeOffset.UtcNow;
        var month=TrialMonth(now);
        var (offer,held)=CheckRehearsalQuote(quote,now,initial);
        if(offer.Scope.Provider is "azure" or "gcp" &&
            Load<TrialRestore>(SandboxLedger+"restored") is {} restore && quote.At<=restore.At)
            throw new Denied(409);
        var balance=Balance(month);
        if(prior!=null)
        {
            if(prior.State!="held" || !prior.SimulationOnly || prior.MonitorRun.HasValue!=input.MonitorRun.HasValue ||
                prior.MonitorRun.HasValue!=(quote.CapacityBasis!=null) ||
                prior.Month!=month || prior.Deadline<=now || prior.HeldYen!=balance.Reserved ||
                quote.Input.Previous!=prior.Quote || quote.At<prior.HeldAt || quote.Input.Demand.Manual!=null ||
                !quote.Rows.Any(r=>r.Id==prior.Scope.Id && r.Excluded=="capacity"))
                throw new Denied(409);
            if(initial==null || ReplacementExclusion(initial,offer)!=null)throw new Denied(409);
            if(prior.MonitorRun!=null)RequireCapacityObservation(prior,quote);
            now=DateTimeOffset.UtcNow;
            if(TrialMonth(now)!=month || prior.Deadline<=now)throw new Denied(409);
            CheckRehearsalQuote(quote,now,initial);
            balance=balance with {Reserved=0};
        }
        if(balance.Reserved!=0) throw new Denied(503);
        if(held>balance.Remaining) throw new Denied(429);
        var record=new TrialReservation(project,input.Attempt,input.Quote,offer.Scope,month,now,
            now.AddSeconds(offer.UpperSeconds),held,1,"held",MonitorRun:input.MonitorRun,
            Replaces:input.Replaces,InitialQuote:prior?.InitialQuote??prior?.Quote);
        VerifyTrialMode(record,reserving:true);
        KeepWitnessRequired();
        if(prior!=null)
        {
            Save(AttemptKey(prior.Attempt),prior with {State="void",Revision=checked(prior.Revision+1)});
            Log(project,actor,"cloud.rehearsal.capacity",prior.Attempt,$"{record.Attempt} {record.Quote}");
        }
        var key=SandboxLedger+"history/"+project;
        int sequence=checked(Count(key)+1);
        Save(key,new IssueCount(sequence));
        Save($"{key}/{sequence}",new TrialSlot(input.Attempt));
        Save(AttemptKey(input.Attempt),record);
        Save(HoldKey(input.Quote),new TrialSlot(input.Attempt));
        Save(SandboxLedger+"slot",new TrialSlot(input.Attempt));
        Save(BalanceKey(month),balance with {Reserved=held});
        Log(project,actor,"cloud.rehearsal.hold",input.Attempt,$"{input.Quote} {offer.Scope.Provider} {held}");
        return record;
    }

    public TrialReservation ChangeTrial(Guid project,Guid actor,Guid attempt,TrialChange change)
    {
        RequireRehearsalOperator(project,actor);
        var current=ReadRehearsal(project,actor,attempt);
        RequireDispatchMatch();
        if(change.Revision<1 || change.Action is not ("submit" or "dispatch" or "void" or "unknown" or "blocked" or "released" or "settle") ||
            (change.Action is "submit" or "dispatch")!=change.Refresh.HasValue || (change.Action=="settle")!=change.ActualYen.HasValue ||
            change.ActualYen is <0 or >1000000000 || change.ActualYen is decimal yen && decimal.Round(yen,8)!=yen)
            throw new Denied(400);
        if(change.Run!=null && change.Action!="dispatch")throw new Denied(400);
        if(change.Action=="dispatch" && current.MonitorRun!=null && current.MonitorRun!=change.Run)
            throw new Denied(409);
        var receiptKey=AttemptKey(attempt)+"/event/"+change.Revision;
        if(Load<TrialReceipt>(receiptKey) is {} receipt)
        {
            // A repeated status response must never count as a fresh dispatch.
            if(change.Action=="dispatch" || receipt.Change!=change || receipt.Actor!=actor) throw new Denied(409);
            return current;
        }
        if(current.Revision!=change.Revision) throw new Denied(409);
        var balance=Balance(current.Month);
        var held=current.HeldYen;
        if(current.State!="pending" && (Occupant()!=attempt || balance.Reserved!=held)) throw new Denied(409);
        var next=current with {Revision=current.Revision+1};
        switch(change.Action,current.State)
        {
            case ("submit" or "dispatch","held"):
                if(change.Action=="dispatch" && (!current.SimulationOnly || current.Scope.Provider is not ("azure" or "gcp")))
                    throw new Denied(409);
                var refresh=ReadQuote(project,actor,change.Refresh!.Value);
                if(refresh.Input.Previous!=current.Quote || refresh.At<current.HeldAt ||
                    !MatchesHeldMachine(current,refresh))throw new Denied(409);
                var now=DateTimeOffset.UtcNow;
                var (offer,cost)=CheckRehearsalQuote(refresh,now);
                if(offer.Scope!=current.Scope || cost>held || now>=current.Deadline ||
                    TrialMonth(now)!=current.Month || balance.Remaining<0 ||
                    Load<TrialSlot>(HoldKey(refresh.Id))!=null) throw new Denied(409);
                Save(HoldKey(refresh.Id),new TrialSlot(attempt));
                next=next with {State="submitted",Refresh=refresh.Id,Deadline=now.AddSeconds(offer.UpperSeconds),SubmittedAt=now};
                VerifyTrialMode(next);
                if(current.MonitorRun!=null)
                    RequireMonitorReady(current,refresh.Id,offer.UpperSeconds);
                break;
            case ("unknown","submitted"):
                next=next with {State="unknown"};
                break;
            case ("blocked","submitted" or "unknown"):
                next=next with {State="blocked"};
                break;
            case ("void","held"):
                next=next with {State="void"};
                balance=balance with {Reserved=0};
                Save(SandboxLedger+"slot",new TrialSlot(null));
                break;
            case ("released","submitted" or "unknown" or "blocked"):
                if(current.MonitorRun!=null) throw new Denied(409);
                next=next with {State="pending"};
                balance=ReleaseTrial(current,balance);
                break;
            case ("settle","pending") when balance.Pending>=held:
                next=next with {State="settled",ActualYen=change.ActualYen};
                // A larger final charge must remain visible even if it puts the month over budget.
                balance=balance with {Pending=balance.Pending-held,Settled=balance.Settled+change.ActualYen!.Value};
                break;
            default: throw new Denied(409);
        }
        Save(AttemptKey(attempt),next);
        Save(receiptKey,new TrialReceipt(change,actor));
        Save(BalanceKey(current.Month),balance);
        var eventHash=Hash(JsonSerializer.SerializeToUtf8Bytes(next));
        Log(project,actor,"cloud.rehearsal."+change.Action,attempt,eventHash);
        if(change.Action is "submit" or "dispatch")RecordDispatch(eventHash);
        return next;
    }
}
