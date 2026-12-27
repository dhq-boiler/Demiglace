record RunSummary(TrialPick Pick,DateTimeOffset At,string Result,Guid? Device,Guid? Agent,
    string? Model,int? Baseline,int Attempt);

sealed partial class Store
{
    static string Outcome(ManualTrial? input,Recipe recipe,string verdict)
    {
        if(input?.Status=="cancelled") return "cancelled";
        if(input!=null && (input.Status=="environment" || input.Environment!=recipe.Environment ||
            !input.Restored)) return "environment";
        return verdict is "reproduced" or "notReproduced"?verdict:"inconclusive";
    }

    string Outcome(ReplayRun run,Recipe recipe)
    {
        if(run.Phase!="finished") return "pending";
        if(run.Execution=="cancelled" || run.Events.Any(e=>e.Action=="stopped")) return "cancelled";
        if(run.Execution=="restoreFailed") return "environment";
        if(run.Execution!="completed" || run.Collection!="collected" || run.Cleanup!="released" ||
            run.Events.Any(e=>e.Action=="cleanupFailed")) return "inconclusive";
        return Outcome(Load<TrialRecord>("observed/"+run.Id)?.Input,recipe,run.Verdict);
    }

    public object RunHistory(Guid project,Guid issue,int version,Guid user,bool manual,int? before)
    {
        Require(project,user,"read");
        var recipe=Published(RecipeKey(project,issue),version).Recipe;
        var key=manual?TrialKey(project,issue,version):Series(project,issue,version);
        int total=Count(key);
        if(before is <=0 || before>total) throw new Denied(400);
        int end=before-1??total,stop=Math.Max(0,end-20);
        var rows=new List<RunSummary>();
        for(int n=end;n>stop;n--)
        {
            if(manual)
            {
                var trial=Load<TrialRecord>($"{key}/{n}")??throw new Denied(404);
                rows.Add(new(new(version,n,trial.Id,false),trial.Recorded,
                    Outcome(trial.Input,recipe,trial.Result.Verdict),null,null,null,null,1));
                continue;
            }
            var batch=ReviewBatch(project,issue,version,n);
            for(int i=batch.Runs.Count-1;i>=0;i--)
            {
                var r=batch.Runs[i];
                rows.Add(new(new(version,n,r.Id,true),r.Started,Outcome(r,recipe),r.DeviceId,
                    batch.Agent?.Id,batch.Agent?.Model,batch.Request.Baseline,i+1));
            }
        }
        return new {rows,before=stop>0?stop+1:(int?)null};
    }

    public object InspectRun(Guid project,Guid issue,int version,Guid user,TrialPick pick)
    {
        var grant=Require(project,user,"read").Members[user];
        if(pick.Version!=version) throw new Denied(404);
        var recipe=Published(RecipeKey(project,issue),version).Recipe;
        var side=ReadTrial(project,issue,recipe,pick);
        var files=Detail(project,user,issue).Entries.Where(e=>e.Kind!=null && e.Unavailable==null)
            .ToDictionary(e=>e.Id);
        var batch=pick.Automated?ReviewBatch(project,issue,version,pick.Number):null;
        var run=batch?.Runs.Single(r=>r.Id==pick.Id);
        return new {
            batch=batch?.Id,side.Trace,side.Reasons,
            logs=files.Values.Where(e=>e.Kind=="log" && e.RunId==pick.Id).Select(e=>new {e.Id,e.Text,e.Kind}),
            movie=run==null?null:MovieInfo(project,grant,run,recipe.Environment.Recording==true),
            observations=side.Input?.Observations.Select(o=>new {
                o.Step,o.Start,o.End,o.Actual,o.Matches,o.Ready,
                evidence=o.Evidence is Guid id && files.TryGetValue(id,out var e)?new {e.Id,e.Text,e.Kind}:null,
                missing=o.Evidence!=null && !files.ContainsKey(o.Evidence.Value)
            })
        };
    }
}
