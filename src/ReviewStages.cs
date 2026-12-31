record ReviewStage(string State,Guid Id,DateTimeOffset At,Guid? Reviewer=null,string? Name=null);
record ReviewLock(ReviewStage Stage,int Revision,int Sequence,Guid Term);
record ReviewMark(DateTimeOffset At,string From,string To,Guid? Actor,string? Reason);

sealed partial class Store
{
    const string AiStage="review-ai",HumanStage="review-human";
    const string ReviewProjects="review-stage/active";
    static string ReviewKey(Guid project)=>$"review-stage/{project}";
    static string ReviewMarks(Guid project,Guid issue)=>$"{ReviewKey(project)}/history/{issue}";
    ReviewSettings? StageSettings(Guid project)=>Load<ReviewSettings>(ReviewKey(project));
    bool HasReviewStages(Guid project)=>StageSettings(project)?.Enabled==true;
    static string StageLabel(string state)=>state switch {
        AiStage=>"レビュー中（AI）",HumanStage=>"レビュー中（人間）",_=>throw new Denied(409)
    };

    ReviewSettings? SaveReviewSettings(Guid project,Guid actor,IssueFlow flow,bool unchanged)
    {
        var current=StageSettings(project);
        var input=flow.ReviewStages;
        if(input!=null && input.Revision!=(current?.Revision??0))throw new Denied(409);
        var enabled=input?.Enabled??current?.Enabled??false;
        if(enabled && (!flow.Edges.Any(e=>e.From=="review" && e.To=="working") ||
            flow.Nodes.Any(n=>n.Label==StageLabel(AiStage) || n.Label==StageLabel(HumanStage))))
            throw new Denied(422);
        if((!unchanged || enabled!=(current?.Enabled??false)) && ActiveReviews(project).Count>0)
            throw new Denied(409);
        if(enabled==(current?.Enabled??false))return current;
        if(enabled && RunnerHasLease(project))throw new Denied(409);
        var key=ReviewKey(project);
        var next=new ReviewSettings(checked((current?.Revision??0)+1),enabled);
        Save(key,next);
        Save($"{key}/settings/{next.Revision}",next);
        ChangeList(project);
        Log(project,actor,"workflow.review-stages",project,$"v{next.Revision} enabled={enabled}");
        return next;
    }

    bool RunnerHasLease(Guid project)
    {
        var root=RunnerRoot(project);
        int head=Count(root+"/cursor")+1;
        if(head>Count(root))return false;
        var job=Load<ReviewJob>($"{root}/{head}")??throw new Denied(409);
        var key=ReviewRoot(project,job.Issue);
        var request=RequestAt(key,Count(key));
        return request.Id==job.Request && request.Lease!=null &&
            ReviewState(project,GetIssue(project,job.Issue),Count($"entries/{project}/{job.Issue}"),request)=="running";
    }

    // A review is pinned to the exact revision it checks. Taking it cannot create a new issue revision.
    Dictionary<Guid,ReviewLock> ActiveReviews(Guid project)=>
        Load<Dictionary<Guid,ReviewLock>>(ReviewKey(project)+"/active")??[];
    ReviewLock? ActiveReview(Guid project,Issue item)=>
        item.State=="review"?ActiveReviews(project).GetValueOrDefault(item.Id):null;

    void SetReviewLock(Guid project,Guid issue,ReviewLock? next)
    {
        var active=ActiveReviews(project);
        bool wasEmpty=active.Count==0;
        if(next==null?!active.Remove(issue):!active.TryAdd(issue,next))throw new Denied(409);
        Save(ReviewKey(project)+"/active",active);
        if(wasEmpty!=(active.Count==0))
        {
            var projects=Load<HashSet<Guid>>(ReviewProjects)??[];
            if(wasEmpty)projects.Add(project);
            else projects.Remove(project);
            Save(ReviewProjects,projects);
        }
        ChangeList(project);
    }

    IEnumerable<ReviewMark> StageHistory(Guid project,Guid issue)
    {
        string key=ReviewMarks(project,issue);
        int count=Count(key);
        for(int i=1;i<=count;i++)yield return Load<ReviewMark>($"{key}/{i}")??throw new Denied(409);
    }

    void StageEvent(Project p,Issue item,ReviewStage stage,bool start,string? reason=null)
    {
        string key=ReviewMarks(p.Id,item.Id);
        var n=checked(Count(key)+1);
        var at=start?stage.At:DateTimeOffset.UtcNow;
        var label=StageLabel(stage.State);
        var waiting=Flow(p.Id).Node("review").Label;
        var change=new ReviewMark(at,start?waiting:label,start?label:waiting,stage.Reviewer,reason);
        Save($"{key}/{n}",change);
        Save(key,new IssueCount(n));
        Log(p.Id,stage.Reviewer,start?"review.start":"review.release",item.Id,$"{stage.State} {stage.Id} v{item.Revision}");
        if(!IsGuestProject(p.Id) || ActiveGuestBook(p.Id) is not {} book ||
           book.Items.GetValueOrDefault(item.Id) is not {Ticket:{} ticket} row)return;
        var step=new GuestEvent(at,"step",change.From,change.To);
        book.Items[item.Id]=row with {Ticket=ticket with {Events=[..ticket.Events,step]}};
        SaveGuestChange(p,book,stage.Reviewer,item.Id,"guest.state");
    }

    bool HumanReviewer(Project p,Issue item,Guid actor)=>
        DocumentReviewer(p,actor,"approve") && item.Fields.Assignee!=actor &&
        item.ReviewTransfer?.Implementer!=actor && item.ReviewTransfer?.Coordinator!=actor &&
        !WasPullWorker(p.Id,item.Id,actor) && Governance(p.Id,item.Id)==null;
    bool CurrentReviewer(Project p,Issue item,ReviewLock held,Guid actor)=>
        held.Revision==item.Revision && held.Stage.Reviewer==actor &&
        held.Term==TermFor(p.Id,actor,"approve") && HumanReviewer(p,item,actor);

    void TakeHumanReview(Project p,Issue item,Human user,int sequence,ReviewRequest? prior)
    {
        if(!HasReviewStages(p.Id) || item.Resolution!=null || AcceptanceDependency(p.Id,item,prior)!=null)
            throw new Denied(409);
        if(MissingAssignee(p,item))throw AssignmentBlocked();
        if(!HumanReviewer(p,item,user.Id))throw new Denied(403);
        var stage=new ReviewStage(HumanStage,Guid.NewGuid(),DateTimeOffset.UtcNow,user.Id,p.Members[user.Id].Caption());
        SetReviewLock(p.Id,item.Id,new(stage,item.Revision,sequence,TermFor(p.Id,user.Id,"approve")));
        StageEvent(p,item,stage,true);
    }

    void StartAiReview(Project p,Issue item,ReviewRequest request)
    {
        if(!HasReviewStages(p.Id))return;
        if(MissingAssignee(p,item))throw AssignmentBlocked();
        var stage=new ReviewStage(AiStage,request.Id,DateTimeOffset.UtcNow);
        SetReviewLock(p.Id,item.Id,new(stage,item.Revision,request.Sequence,Guid.Empty));
        StageEvent(p,item,stage,true);
    }

    void ReleaseReview(Project p,Issue item,ReviewLock held,string reason)
    {
        SetReviewLock(p.Id,item.Id,null);
        StageEvent(p,item,held.Stage,false,reason);
    }

    Guid? AuthorizeReviewMove(Project p,Issue item,Human actor,Transition change)
    {
        if(item.State!="review" || !HasReviewStages(p.Id) || Governance(p.Id,item.Id)!=null)
        {
            if(change.ReviewId!=null)throw new Denied(409);
            return null;
        }
        var held=ActiveReview(p.Id,item);
        if(held==null || held.Stage.Id!=change.ReviewId || held.Stage.State!=HumanStage)throw new Denied(409);
        if(!CurrentReviewer(p,item,held,actor.Id) || change.Action is not ("complete" or "return"))throw new Denied(403);
        return held.Stage.Id;
    }

    ReviewStage? FinishStage(Guid project,Issue? old,Guid? reviewId)
    {
        if(old==null || ActiveReview(project,old) is not {} held)
        {
            if(reviewId!=null)throw new Denied(409);
            return null;
        }
        if(held.Stage.Id!=reviewId || held.Revision!=old.Revision)throw new Denied(409);
        SetReviewLock(project,old.Id,null);
        Log(project,held.Stage.Reviewer,"review.finish",old.Id,$"{held.Stage.State} {reviewId} v{old.Revision}");
        return held.Stage;
    }

    void FinishAiReview(Project p,Issue item,ReviewRequest request,string? interruption=null)
    {
        if(ActiveReview(p.Id,item) is not {Stage.State:AiStage} held || held.Stage.Id!=request.Id)return;
        var result=request.Result?.State??request.Response?.Outcome;
        var reason=interruption??(result switch {
            "fail"=>"要件適合チェックで未達の項目があります。",
            "inconclusive"=>"要件適合チェックの証拠が不足しているか、検証対象が一致しません。",
            "improvement"=>"未解決の改善依頼があります。",
            _=>null
        });
        if(reason==null)
        {
            // A reference check cannot stand in for a registered PMO acceptance.
            ReleaseReview(p,item,held,result switch {
                "dependency"=>"全項目合格。先行課題の解決後にPMOが完了条件を再確認します。",
                "pass"=>"参考チェックに合格。完了には別途受入れが必要です。",
                _=>"完了条件の確認が必要です。"
            });
            return;
        }
        var explanation=$"要件適合チェック 第{request.Sequence}回 ／ {reason}";
        var next=item with {Revision=checked(item.Revision+1),State="working",Resolution=null};
        if(item.ReviewTransfer is {} handoff)
        {
            var restore=ActiveImplementer(p,handoff.Implementer,handoff.ImplementerAgent);
            if(!restore)explanation+=" 実装担当が失効したため、再割り当てが必要です。";
            next=next with {ReviewTransfer=null,Fields=item.Fields with {
                Assignee=restore?handoff.Implementer:null,AgentName=restore?handoff.ImplementerAgent:null}};
        }
        if(MissingAssignee(p,next))
        {
            ReleaseReview(p,item,held,explanation+" 有効な担当者を確認してから差し戻してください。");
            return;
        }
        if(WaitingForInitialTags(p.Id,item,next.State))
        {
            ReleaseReview(p,item,held,explanation+" 初回タグの登録後に差し戻してください。");
            return;
        }
        Save($"{ReviewRoot(p.Id,item.Id)}/{request.Sequence}",request with {ReturnedRevision=next.Revision});
        PersistIssue(p,null,item,next with {Reason=explanation},"return",explanation,reviewId:held.Stage.Id);
    }

    void ReconcileReviews(Project p,bool stop=false)
    {
        foreach(var (id,held) in ActiveReviews(p.Id))
        {
            var item=GetIssue(p.Id,id);
            if(held.Stage.Reviewer is Guid actor)
            {
                if(!CurrentReviewer(p,item,held,actor))
                    ReleaseReview(p,item,held,"引受者の権限が失効したため、引受けを解除しました。");
                continue;
            }
            var request=RequestAt(ReviewRoot(p.Id,id),held.Sequence);
            var state=ReviewState(p.Id,item,Count($"entries/{p.Id}/{id}"),request);
            if(!stop && state=="running" && AutomaticReview(p.Id,out var judge) && !p.Members.ContainsKey(judge) &&
                !WasPullWorker(p.Id,id,judge) && Governance(p.Id,id)==null && DocumentReviewer(p,request.Requester,"write"))
                continue;
            var reason=stop?"緊急停止によりAIレビューを中断しました。":
                state=="expired"?"AIレビューが制限時間を超えました。":"検証条件または権限の変更によりAIレビューを中断しました。";
            FinishAiReview(p,item,request,reason);
        }
    }

    public void CheckReviewStages()
    {
        BeginAccess();
        var projects=Load<HashSet<Guid>>(ReviewProjects);
        FinishAccess();
        if(projects==null)return;
        foreach(var project in projects)
        {
            try
            {
                using var session=new Store();
                session.BeginAccess();
                if(session.Load<Project>($"project/{project}") is {} p)session.ReconcileReviews(p);
                session.FinishAccess();
            }
            catch(Exception error) { Console.Error.WriteLine($"Project review retry: {error.GetType().Name}"); }
        }
    }
}
