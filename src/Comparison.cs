record TrialPick(int Version,int Number,Guid Id,bool Automated);
record TrialOption(TrialPick Pick,DateTimeOffset At,string Verdict);
record TrialPair(TrialPick Before,TrialPick After);
record ReviewInput(TrialPair Pair,int Revision,string Action,string Reason);
record ReviewRecord(TrialPair Pair,Guid Reviewer,string Name,DateTimeOffset At,int Revision,
    string Action,string Reason,int Passed,int Reproduced,int Excluded,Guid[] Sample);
record ReviewSide(TrialPick Pick,Recipe Recipe,ManualTrial? Input,string Verdict,string[] Reasons,
    bool Complete,Guid? Device,Guid? Agent,int? Baseline,FixtureTrace? Trace);
record ReviewPreview(object Before,object After,string[] Blocks,int Passed,int Reproduced,int Excluded,Guid[] Sample);

sealed partial class Store
{
    static string TrialKey(Guid project,Guid issue,int version)=>$"{RecipeKey(project,issue)}/manual/{version}";
    static string ReviewKey(Guid project,Guid issue)=>$"reviews/{project}/{issue}";

    ReplayBatch ReviewBatch(Guid project,Guid issue,int version,int number)
    {
        var reference=Load<GuidRef>($"{Series(project,issue,version)}/{number}")??throw new Denied(404);
        var batch=Batch(reference.Id);
        if(batch.Project!=project || batch.Issue!=issue || batch.Version!=version) throw new Denied(404);
        return batch;
    }

    public object TrialChoices(Guid project,Guid issue,Guid user,int version,int page)
    {
        Require(project,user,"read");
        Published(RecipeKey(project,issue),version);
        if(page<0 || page>int.MaxValue/10) throw new Denied(400);
        int manual=Count(TrialKey(project,issue,version)),queue=Count(Series(project,issue,version));
        var items=new List<TrialOption>();
        for(int i=0;i<10;i++)
        {
            var n=manual-page*10-i;
            if(n>0)
            {
                var row=Load<TrialRecord>($"{TrialKey(project,issue,version)}/{n}")??throw new Denied(404);
                items.Add(new(new(version,n,row.Id,false),row.Recorded,row.Result.Verdict));
            }
            n=queue-page*10-i;
            if(n>0)
                foreach(var run in ReviewBatch(project,issue,version,n).Runs.Where(r=>r.Phase=="finished"))
                    items.Add(new(new(version,n,run.Id,true),run.Started,run.Verdict));
        }
        return new {items=items.OrderByDescending(x=>x.At),more=Math.Max(manual,queue)>(page+1L)*10};
    }

    ReviewSide ReadTrial(Guid project,Guid issue,Recipe recipe,TrialPick pick)
    {
        if(pick.Number<1) throw new Denied(400);
        if(!pick.Automated)
        {
            var row=Load<TrialRecord>($"{TrialKey(project,issue,pick.Version)}/{pick.Number}")??throw new Denied(404);
            if(row.Id!=pick.Id) throw new Denied(404);
            return new(pick,recipe,row.Input,row.Result.Verdict,row.Result.Reasons,
                row.Input.Status=="completed",null,null,null,null);
        }
        var batch=ReviewBatch(project,issue,pick.Version,pick.Number);
        var run=batch.Runs.SingleOrDefault(r=>r.Id==pick.Id)??throw new Denied(404);
        if(run.Phase!="finished") throw new Denied(409);
        var trial=Load<TrialRecord>("observed/"+run.Id);
        return new(pick,recipe,trial?.Input,run.Verdict,trial?.Result.Reasons??[],
            batch.State=="completed" && run.Execution=="completed" && run.Collection=="collected" &&
            run.Cleanup=="released",run.DeviceId,batch.Agent?.Id,batch.Request.Baseline,run.Trace);
    }

    public ReviewPreview Compare(Guid project,Guid issue,Guid user,TrialPair pair,bool verify=false)
    {
        Require(project,user,"read");
        if(pair?.Before==null || pair.After==null || pair.Before.Version>=pair.After.Version) throw new Denied(400);
        var key=RecipeKey(project,issue);
        var prior=Published(key,pair.Before.Version).Recipe;
        var recipe=Published(key,pair.After.Version).Recipe;
        var a=ReadTrial(project,issue,prior,pair.Before);
        var b=ReadTrial(project,issue,recipe,pair.After);
        var blocks=new HashSet<string>();
        if(!OnlyBuildChanged(prior,recipe)) blocks.Add("ビルドだけが異なる確定版を選んでください。");
        if(a.Input==null || b.Input==null) blocks.Add("手順ごとの観測記録がありません。再実行してください。");
        if(a.Verdict!="reproduced") blocks.Add("修正前の不具合が再現していません。");
        if(b.Verdict!="notReproduced") blocks.Add("修正後に全手順の期待値を満たしていません。");
        if(a.Pick.Automated!=b.Pick.Automated || a.Device!=b.Device || a.Agent!=b.Agent)
            blocks.Add("実行方法・端末・AIが一致しません。");
        if(b.Baseline!=null && b.Baseline!=a.Pick.Version) blocks.Add("検証予約時の修正前の版と異なります。");
        var entries=Detail(project,user,issue).Entries.Where(e=>e.Kind!=null && e.Unavailable==null).ToDictionary(e=>e.Id);
        var checkedFiles=new HashSet<Guid>();
        bool Ready(ReviewSide side)
        {
            if(!side.Complete || side.Input is not {Restored:true} input || input.Environment!=side.Recipe.Environment)
                return false;
            foreach(var o in input.Observations)
            {
                if(o.Evidence is not Guid file) continue;
                if(!entries.ContainsKey(file)) return false;
                if(verify && checkedFiles.Add(file)) Download(project,user,file);
            }
            return side.Verdict!="inconclusive";
        }
        if(!Ready(a)||!Ready(b)) blocks.Add("条件不一致、判定不能、回収未完了、または参照できない証跡があります。");
        int v=b.Pick.Version,passed=0,reproduced=0,excluded=0;
        var sample=new List<Guid>();
        var latest=Count(b.Pick.Automated?Series(project,issue,v):TrialKey(project,issue,v));
        if(b.Pick.Number!=latest) blocks.Add("修正後は最新の試行または試行群を選んでください。");
        void CountTrial(ReviewSide s)
        {
            sample.Add(s.Pick.Id);
            if(!Ready(s) || s.Device!=b.Device || s.Agent!=b.Agent || s.Baseline!=b.Baseline) excluded++;
            else if(s.Verdict=="notReproduced") passed++;
            else if(s.Verdict=="reproduced") reproduced++;
            else excluded++;
        }
        if(b.Pick.Automated)
        {
            for(int n=b.Pick.Number;n>0 && sample.Count<recipe.MinTrials;n--)
            {
                var group=ReviewBatch(project,issue,v,n);
                if(group.State!="completed" || group.Runs.Count==0)
                {
                    excluded+=group.Runs.Count;
                    break;
                }
                foreach(var run in group.Runs)
                    CountTrial(ReadTrial(project,issue,recipe,b.Pick with {Number=n,Id=run.Id}));
            }
        }
        else
        {
            for(int n=b.Pick.Number;n>Math.Max(0,b.Pick.Number-recipe.MinTrials);n--)
            {
                var row=Load<TrialRecord>($"{TrialKey(project,issue,v)}/{n}")??throw new Denied(404);
                CountTrial(new(new(v,n,row.Id,false),recipe,row.Input,row.Result.Verdict,row.Result.Reasons,
                    row.Input.Status=="completed",null,null,null,null));
            }
        }
        if(passed+reproduced<recipe.MinTrials) blocks.Add("必要な有効試行数に達していません。");
        if(recipe.MinTrials>1 && passed<2) blocks.Add("複数試行が必要な手順では、期待値の一致が2回以上必要です。");
        if(reproduced>recipe.MaxReproductions) blocks.Add("再現数が許容上限を超えています。");
        object Present(ReviewSide s)=>new {
            s.Pick,s.Verdict,s.Reasons,s.Complete,s.Device,s.Agent,s.Trace,
            recipe=s.Recipe with {SecretRef=null},environment=s.Input?.Environment,restored=s.Input?.Restored,
            observations=s.Input?.Observations.Select(o=>new {
                o.Step,o.Actual,o.Start,o.End,o.Ready,o.Matches,
                evidence=o.Evidence is Guid id && entries.TryGetValue(id,out var e)?new {e.Id,e.Text,e.Kind}:null,
                missing=o.Evidence!=null && !entries.ContainsKey(o.Evidence.Value)
            })};
        return new(Present(a),Present(b),blocks.ToArray(),passed,reproduced,excluded,sample.ToArray());
    }

    public ReviewRecord Review(Guid project,Guid issue,Human actor,ReviewInput input)
    {
        Require(project,actor.Id,"approve");
        if(Governance(project,issue)!=null) throw new Denied(403);
        var reason=input.Reason?.Trim();
        if(input.Action is not ("approve" or "return") || string.IsNullOrWhiteSpace(reason) ||
            reason.Length>500) throw new Denied(400);
        var item=GetIssue(project,issue);
        if(item.State!="review" || item.Revision!=input.Revision) throw new Denied(409);
        var approve=input.Action=="approve";
        var preview=Compare(project,issue,actor.Id,input.Pair,approve);
        if(approve && preview.Blocks.Length!=0) throw new Denied(409);
        var next=Move(project,actor,issue,new(item.Revision,approve?"complete":"return",reason),true);
        var record=new ReviewRecord(input.Pair,actor.Id,actor.Name,DateTimeOffset.UtcNow,next.Revision,
            input.Action,reason,preview.Passed,preview.Reproduced,preview.Excluded,preview.Sample);
        var key=ReviewKey(project,issue);
        int number=checked(Count(key)+1);
        Save($"{key}/{number}",record);
        Save(key,new IssueCount(number));
        Log(project,actor.Id,"compare."+input.Action,issue,$"{input.Pair.Before.Id} → {input.Pair.After.Id} v{next.Revision}");
        return record;
    }

    public object Reviews(Guid project,Guid issue,Guid user,int? number)
    {
        Require(project,user,"read");
        GetIssue(project,issue);
        var key=ReviewKey(project,issue);
        int total=Count(key);
        if(total==0 && number==null) return new {total};
        var n=number??total;
        var record=Load<ReviewRecord>($"{key}/{n}")??throw new Denied(404);
        return new {total,number=n,record};
    }
}

