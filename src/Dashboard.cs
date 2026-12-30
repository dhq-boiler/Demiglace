record DecisionItem(string Kind,Guid Id,string Title,string Basis,string Impact,string Options,
    DateTimeOffset? Due,long? Yen,bool Actionable,Guid? Issue=null,Guid? Finding=null,int? Revision=null,string? Number=null);
record LinkedDecision(Guid Id,int Number,string Status,Guid? Finding,string Reason);
record RequirementProgress(Guid Id,int Revision,string Title,string Status,int Linked,int Passed,LinkedDecision[] Issues);
record StoredAction(string action);

sealed partial class Store
{
    void NumberDecision(Guid project,Guid id)
    {
        var root=$"decision-number/{project}";
        var next=new IssueCount(checked(Count(root)+1));
        Save(root,next);
        Save($"{root}/{id}",next);
    }

    string DecisionNumber(Guid project,Guid id)
    {
        var n=Count($"decision-number/{project}/{id}");
        // Historical records have no counter. Use a disjoint numeric range without mutating a read.
        return n>0?n.ToString():("9"+UInt128.Parse(id.ToString("N"),System.Globalization.NumberStyles.HexNumber).ToString("D39"));
    }

    public object Dashboard(Guid project,Human actor,bool summaryOnly=false)
    {
        var p=Find(project,actor.Id);
        var grant=p.Members[actor.Id];
        bool manager=grant.Allows("manage"), legislator=grant.Allows("legislate"), read=grant.Allows("read");
        if(!manager && !legislator && !(summaryOnly && (read || grant.Allows("audit"))))throw new Denied(403);
        var now=DateTimeOffset.UtcNow;
        List<DecisionItem> pending=[];
        List<RequirementProgress> coverage=[];
        Dictionary<Guid,CurrentResult> outcomes=[];
        Dictionary<Guid,long?> costs=[];
        int returns=0,interventions=0,rework=0,completed=0;
        double elapsed=0;
        int count=Count($"count/{project}");
        for(int offset=0;offset<count;offset+=PageSize)
        {
            var refs=Load<List<IssueRef>>($"refs/{project}/{offset/PageSize}")??throw new Denied(409);
            foreach(var summary in refs)
            {
                var id=summary.Id;
                var order=LatestOrder(project,id);
                var cycle=CycleKey(project,id);
                var requests=Count(cycle);
                if(order==null && requests==0 && Governance(project,id)==null)continue;
                var issue=GetIssue(project,id);
                var title=read?$"#{issue.Number}　{issue.Fields.Title}":$"課題 #{issue.Number}";
                var current=CurrentFinding(p,issue);
                outcomes.Add(id,current);
                for(int v=2;v<=issue.Revision;v++)
                    if(Load<StoredAction>($"versions/{project}/{id}/{v}")?.action=="return")returns++;
                long? cost=null;
                HashSet<Guid> seen=[];
                for(var work=order;work!=null;work=work.Previous is Guid prev?OrderAt(project,prev):null)
                {
                    if(work.Issue!=id || !seen.Add(work.Id))throw new Denied(409);
                    if(work.Calls>0)cost=(cost??0)+work.Yen;
                    if(work.Started is {} start && work.Finished is {} finish)
                    {
                        elapsed+=Math.Max(0,(finish-start).TotalSeconds);
                        completed++;
                    }
                    rework+=Math.Max(0,work.Attempts-1);
                    if(work.Previous!=null && work.Attempts>0)rework++;
                }
                costs[id]=cost;
                if(manager && order!=null && (order.State is "blocked" or "quota_exceeded" or "expired" or "revoked" ||
                   order.State=="cancelled" && order.StopReason!="cancelled"))
                    pending.Add(new("blocked",order.Id,title,order.StopReason??order.State,
                        "作業を継続できません","実行履歴を照合して、再委託の要否を判断",order.Deadline,cost,read,id));
                for(int n=1;n<=requests;n++)
                {
                    var request=Load<Improvement>($"{cycle}/{n}")??throw new Denied(409);
                    bool appeal=request.Kind=="appeal";
                    if(appeal)interventions++;
                    if(Load<Resolution>($"{cycle}/closed/{request.Id}")!=null){interventions++;continue;}
                    bool council=request.Team=="legislature";
                    if(!council && (!current.Eligible || !manager))continue;
                    var original=FindDecision(project,id,request.Finding);
                    bool verified=current.Eligible && current.Finding is Guid latest &&
                        FindDecision(project,id,latest).At>original.At;
                    var kind=appeal?"appeal":council?"reconsider":"resolve";
                    pending.Add(new(kind,request.Id,title,request.Reason,
                        appeal?"異議の審議中は公開候補から除外":verified?"再検証済み・依頼の解決待ち":"要件の再確認と再検証が必要",
                        appeal?"異議を審議して結論を記録、または保留":verified?"合格の根拠を確認して解決、または保留":"要件の改正・再投票を検討",
                        request.Due,cost,(council?legislator:manager)&&(appeal||verified),id,appeal?null:current.Finding));
                }
            }
        }

        foreach(var id in RequirementIndex("requirements/"+project).Items)
        {
            var bill=ReadBill(project,id);
            var tally=Tally(p,bill);
            interventions+=bill.Ballots.Count;
            for(int v=1;v<bill.Revision;v++)interventions+=ReadBill(project,id,v).Ballots.Count;
            var links=bill.Text.Issues;
            var title=legislator?bill.Text.Title:$"要件 {id.ToString()[..8]}";
            if(tally.Status=="pending")
            {
                bool canVote=legislator && bill.Text.Voters.Contains(actor.Id) && !tally.Invalid.Contains(actor.Id) &&
                    !bill.Ballots.Any(b=>b.Voter==actor.Id);
                var estimates=links.Select(x=>costs.GetValueOrDefault(x)).ToArray();
                pending.Add(new("vote",id,title,tally.Basis,links.Length==0?"関連課題なし":$"関連課題 {links.Length}件・承認まで着手保留",
                    canVote?"賛成・反対・保留・異議":legislator?"議決状況を確認・改正を提案":"議員による審議待ち",
                    null,estimates.Length>0 && estimates.All(x=>x.HasValue)?estimates.Sum():null,legislator,Revision:bill.Revision));
                continue;
            }
            if(tally.Status!="approved")continue;
            var results=links.Select(x=>outcomes.GetValueOrDefault(x)).ToArray();
            var passed=results.Count(x=>x?.Eligible==true);
            var status=links.Length>0 && passed==links.Length?"合格":
                results.Any(x=>x?.Status=="不合格")?"不合格":
                results.Any(x=>x?.Status=="再審議")?"再審議":
                results.Any(x=>x?.Status=="判定不能")?"判定不能":"未実施";
            var linked=read?links.Select(issueId=>{
                var result=outcomes.GetValueOrDefault(issueId);
                return new LinkedDecision(issueId,GetIssue(project,issueId).Number,
                    result?.Status??"未判定",result?.Finding,result?.Reason??"no_finding");
            }).ToArray():Array.Empty<LinkedDecision>();
            coverage.Add(new(id,bill.Revision,title,status,links.Length,passed,linked));
        }
        int required=coverage.Count, satisfied=coverage.Count(x=>x.Status=="合格");
        if(summaryOnly)return new {required,satisfied,returns,interventions,
            pendingVotes=pending.Count(x=>x.Kind=="vote"),failed=coverage.Count(x=>x.Status=="不合格"),
            untested=coverage.Count(x=>x.Status=="未実施")};
        return new {asOf=now,required,satisfied,followups=manager && read && !summaryOnly?MyFollowups(project,actor.Id):null,
            wordmark=manager && read ? MyWordmark(project,actor) : null,
            percent=required==0?(double?)null:Math.Round(100d*satisfied/required,1,MidpointRounding.AwayFromZero),
            untested=coverage.Count(x=>x.Status=="未実施"),inconclusive=coverage.Count(x=>x.Status=="判定不能"),
            failed=coverage.Count(x=>x.Status=="不合格"),reconsider=coverage.Count(x=>x.Status=="再審議"),
            returns,interventions,rework,completed,elapsedSeconds=completed>0?(double?)Math.Round(elapsed,1):null,
            yen=costs.Values.Any(x=>x.HasValue)?costs.Values.Sum():null,
            coverage,items=pending.OrderBy(x=>x.Due??DateTimeOffset.MaxValue).ThenByDescending(x=>x.Actionable)
                .ThenBy(x=>x.Id).Select(x=>x with {Number=DecisionNumber(project,x.Id)}).ToArray()};
    }
}
