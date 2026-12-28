record ProcedureApproval(int Revision,int Latest,string Target,string Procedure);
record ProcedureReport(string? Outcome=null,ReviewFinding[]? Findings=null,string? Reason=null);
record ProcedureRun(Guid Id,Guid Project,Guid Issue,int Number,Guid Actor,DateTimeOffset At,ProcedureApproval Pin,
    int Control,int Membership,ReviewCriterion[] Checks,string State="approved",ProcedureReport? Report=null);

sealed partial class Store
{
    static string ProcedurePath(Guid p,Guid issue)=>$"procedures/{p}/{issue}";
    ProcedureRun ReadProcedure(string path,int n)=>Load<ProcedureRun>($"{path}/{n}")??throw new Denied(404);
    static ReviewCriterion[] ProcedurePlan(Guid id,Issue item)=>ReviewPlan(id,item).Where(x=>x.Key!="assessment").ToArray();
    bool LiveProcedure(Project p,Issue item,ProcedureRun run)=>
        run.Project==p.Id && run.Issue==item.Id && run.Pin.Revision==item.Revision && item.Resolution==null &&
        run.Membership==p.Revision && run.Control==Control(p.Id).Revision && !Control(p.Id).Stopped &&
        p.Members.TryGetValue(run.Actor,out var grant) && grant.Allows("manage") && grant.Allows("approve") &&
        run.At.AddHours(1)>DateTimeOffset.UtcNow && ProcedurePlan(p.Id,item).SequenceEqual(run.Checks);

    public object ProcedureView(Guid id,Guid issue,Human user)
    {
        var p=Require(id,user.Id,"read");
        var item=GetIssue(id,issue);
        var path=ProcedurePath(id,issue);
        int latest=Count(path);
        var history=Enumerable.Range(1,latest).Select(i=>ReadProcedure(path,i)).ToArray();
        var last=history.LastOrDefault();
        var checks=ProcedurePlan(id,item);
        bool mapped=checks.Length is >0 and <=64 && checks.All(x=>!x.Key.StartsWith("unmapped") && x.Label.Length<=500);
        var me=p.Members[user.Id];
        return new {item.Revision,latest,checks,history,mapped,stopped=Control(id).Stopped,
            live=last!=null && LiveProcedure(p,item,last),manage=me.Allows("manage") && me.Allows("approve")};
    }

    public object ApproveProcedure(Guid id,Guid issue,Human user,ProcedureApproval input)
    {
        var p=Require(id,user.Id,"manage");
        Require(id,user.Id,"approve");
        var item=GetIssue(id,issue);
        var path=ProcedurePath(id,issue);
        var checks=ProcedurePlan(id,item);
        static bool Commit(string? s)=>s is {Length:40} && s.All(c=>char.IsAsciiHexDigitLower(c));
        if(!Commit(input.Target)||!Commit(input.Procedure)||checks.Length is 0 or >64||
            checks.Any(x=>x.Key.StartsWith("unmapped")||x.Label.Length>500))throw new Denied(400);
        if(item.Resolution!=null || input.Revision!=item.Revision || input.Latest!=Count(path) || Control(id).Stopped)
            throw new Denied(409);
        if(input.Latest>0 && ReadProcedure(path,input.Latest) is {State:"approved" or "running"} old &&
            LiveProcedure(p,item,old))throw new Denied(409);
        var run=new ProcedureRun(Guid.NewGuid(),id,issue,item.Number,user.Id,DateTimeOffset.UtcNow,input,
            Control(id).Revision,p.Revision,checks);
        Save($"{path}/{input.Latest+1}",run);
        Save(path,new IssueCount(input.Latest+1));
        Log(id,user.Id,"procedure.approve",issue,$"{run.Id} {input.Target} {input.Procedure}");
        return ProcedureView(id,issue,user);
    }

    public object AdvanceProcedure(Guid id,Guid issue,Human user,Guid request,string action,ProcedureReport input)
    {
        var p=Require(id,user.Id,"manage");
        Require(id,user.Id,"approve");
        var item=GetIssue(id,issue);
        var path=ProcedurePath(id,issue);
        int n=Count(path);
        var run=ReadProcedure(path,n);
        if(request!=run.Id||!LiveProcedure(p,item,run))throw new Denied(409);
        if(action=="cancel" && run.State is "approved" or "running")
            run=run with {State="cancelled"};
        else if(action=="claim" && run.State=="approved" && run.Actor==user.Id)
            run=run with {State="running"};
        else if(action=="report" && run.State=="running" && run.Actor==user.Id)
        {
            if(input.Outcome=="inconclusive"){
                if(!Filled(input.Reason,300)||input.Findings!=null)throw new Denied(400);
            }else{
                if(input.Outcome is not ("pass" or "fail") || input.Reason!=null)throw new Denied(400);
                ValidateFindings(run.Checks,input.Findings,input.Outcome);
            }
            run=run with {State="reported",Report=input};
        }
        else throw new Denied(409);
        Save($"{path}/{n}",run);
        Log(id,user.Id,"procedure."+action,issue,$"{request} {run.Report?.Outcome}");
        return run;
    }
}
