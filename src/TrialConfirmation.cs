record TrialConsent(Guid Attempt,Guid Run,Guid Refresh,Guid Issue,int IssueRevision,int Version,string Action);
record TrialConfirmation(TrialConsent Consent,Guid Actor,Guid Process,DateTimeOffset At);
record ConfirmationLink(Guid Refresh,bool Confirmed);

sealed partial class Store
{
    static string ConsentKey(Guid attempt)=>AttemptKey(attempt)+"/consent";
    static string LatestRefreshKey(Guid attempt)=>AttemptKey(attempt)+"/latest-refresh";

    TrialReservation? MonitoredParent(Guid project,Guid actor,CloudQuote quote)
    {
        if(quote.Input.Previous is not Guid previous || quote.CapacityBasis!=null ||
            Load<TrialSlot>(HoldKey(previous))?.Attempt is not Guid attempt ||
            Occupant()!=attempt)return null;
        var trial=ReadRehearsal(project,actor,attempt);
        return trial.State=="held" && trial.Quote==previous && trial.MonitorRun!=null &&
            trial.SimulationOnly && quote.At>=trial.HeldAt ? trial : null;
    }

    bool FitsConfirmation(TrialReservation trial,CloudQuote quote)
    {
        var now=DateTimeOffset.UtcNow;
        if(trial.Deadline<=now || trial.Month!=TrialMonth(now) || quote.Selected!=trial.Scope.Id)return false;
        try
        {
            var (offer,cost)=CheckRehearsalQuote(quote,now);
            return offer.Scope==trial.Scope && cost<=trial.HeldYen && MatchesHeldMachine(trial,quote);
        }
        catch(Denied ex) when(ex.Status==409){return false;}
    }

    void IndexConfirmation(Guid project,Guid actor,CloudQuote quote)
    {
        if(MonitoredParent(project,actor,quote) is {} trial && FitsConfirmation(trial,quote))
            Save(LatestRefreshKey(trial.Attempt),new ConfirmationLink(quote.Id,false));
    }

    ConfirmationLink? ConfirmationTarget(TrialReservation trial,Guid actor)
    {
        if(trial.MonitorRun==null || trial.State!="held" || trial.Deadline<=DateTimeOffset.UtcNow ||
            Load<MonitorIdentity>(AttemptKey(trial.Attempt)+"/monitor")?.Recipient!=actor ||
            !Find(trial.Project,actor).Members[actor].Allows("run"))return null;
        var saved=Load<TrialConfirmation>(ConsentKey(trial.Attempt));
        if(saved?.Consent.Action=="confirm" && saved.Process==MonitorProcess &&
            CurrentConsent(trial.Project,actor,ReadQuote(trial.Project,actor,saved.Consent.Refresh))
                is {Action:"withdraw",Attempt:var id} && id==trial.Attempt)
            return new(saved.Consent.Refresh,true);
        if(Load<ConfirmationLink>(LatestRefreshKey(trial.Attempt)) is not {} latest)return null;
        var consent=CurrentConsent(trial.Project,actor,ReadQuote(trial.Project,actor,latest.Refresh));
        return consent?.Attempt==trial.Attempt && consent.Action=="confirm" ? latest : null;
    }

    TrialConsent? CurrentConsent(Guid project,Guid actor,CloudQuote quote)
    {
        if(MonitoredParent(project,actor,quote) is not {} trial || trial.MonitorRun is not Guid run ||
            trial.Deadline<=DateTimeOffset.UtcNow)return null;
        var attempt=trial.Attempt;
        var identity=Load<MonitorIdentity>(AttemptKey(attempt)+"/monitor");
        if(identity==null || identity.Recipient!=actor)return null;
        var issue=GetIssue(project,identity.Issue);
        if(issue.Resolution!=null)return null;
        var saved=Load<TrialConfirmation>(ConsentKey(attempt));
        var candidate=new TrialConsent(attempt,run,quote.Id,issue.Id,issue.Revision,
            saved?.Consent.Version??0,"confirm");
        if(saved?.Process==MonitorProcess && saved.Actor==actor && saved.Consent.Action=="confirm" &&
            saved.Consent.IssueRevision==issue.Revision)
        {
            if(saved.Consent!=candidate)return null;
            return candidate with {Action="withdraw"};
        }
        return FitsConfirmation(trial,quote)?candidate:null;
    }

    public object ConfirmTrial(Guid project,Guid actor,TrialConsent input)
    {
        RequireRehearsalOperator(project,actor);
        var quote=ReadQuote(project,actor,input.Refresh);
        if(CurrentConsent(project,actor,quote)!=input)throw new Denied(409);
        var trial=ReadRehearsal(project,actor,input.Attempt);
        var now=DateTimeOffset.UtcNow;
        if(input.Action=="confirm")
        {
            RequireDispatchMatch();
            VerifyTrialMode(trial);
            var (offer,cost)=CheckRehearsalQuote(quote,now);
            if(offer.Scope!=trial.Scope || cost>trial.HeldYen || trial.Deadline<=now ||
                TrialMonth(now)!=trial.Month || Load<TrialSlot>(HoldKey(quote.Id))!=null)
                throw new Denied(409);
        }
        var decision=input with {Version=checked(input.Version+1)};
        Save(ConsentKey(trial.Attempt),new TrialConfirmation(decision,actor,MonitorProcess,now));
        Log(project,actor,"cloud.rehearsal."+input.Action,trial.Attempt,
            $"{quote.Id} {input.Issue} v{input.IssueRevision} #{decision.Version}");
        return QuoteDetail(project,actor,quote.Id,true);
    }

    void RequireConfirmed(TrialReservation trial,Guid refresh,MonitorResponse probe)
    {
        var approval=Load<TrialConfirmation>(ConsentKey(trial.Attempt))??throw new Denied(409);
        var consent=approval.Consent;
        var quote=ReadQuote(trial.Project,approval.Actor,refresh);
        RequireRehearsalOperator(trial.Project,approval.Actor);
        if(consent.Action!="confirm" || consent.Attempt!=trial.Attempt || consent.Refresh!=refresh ||
            approval.Process!=MonitorProcess || probe.ConsentVersion!=consent.Version ||
            CurrentConsent(trial.Project,approval.Actor,quote)!=(consent with {Action="withdraw"}))
            throw new Denied(409);
    }
}
