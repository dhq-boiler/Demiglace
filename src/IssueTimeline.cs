using System.Text.Json;
using System.Text.Json.Serialization;

record TimelineVersion(Issue item,Guid Id,DateTimeOffset At,string action,string? reason,string? Step=null,int FlowRevision=0,
    IssueTagDelta? TagDelta=null, int? AiCompletionRevision=null,string? ReviewFrom=null,string? TriageAgent=null);
record FieldChange(string Field,JsonElement? Before,JsonElement? After);
record TimelineEvent(DateTimeOffset At,string Kind,string? Actor,string Text,
    Entry? Entry=null,int? Sequence=null,string? Destination=null,string? DecisionNumber=null,
    FieldChange[]? Changes=null,bool CanCancel=false,PullHistoryRow? PullHistory=null,bool StateChanged=false,
    IssueTagDelta? TagDelta=null,
    [property: JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] DecisionPointer? Record=null,
    [property: JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] int? AiCompletionRevision=null,
    [property: JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] int? Handoff=null);

sealed partial class Store
{
    static FieldChange[] ChangesBetween(IssueFields previous,IssueFields current)
    {
        var before=JsonSerializer.SerializeToElement(previous,JsonSerializerOptions.Web);
        var after=JsonSerializer.SerializeToElement(current,JsonSerializerOptions.Web);
        var keys=before.EnumerateObject().Concat(after.EnumerateObject()).Select(p=>p.Name).Distinct().Where(k=>k!="tags");
        JsonElement? Value(JsonElement obj,string key)=>
            obj.TryGetProperty(key,out var v) && v.ValueKind!=JsonValueKind.Null ? v : null;
        return keys.Select(k=>new FieldChange(k,Value(before,k),Value(after,k)))
            .Where(c=>c.Before?.GetRawText()!=c.After?.GetRawText()).ToArray();
    }

    public object Timeline(Guid project,Guid actor,Guid issue)
    {
        var p=Require(project,actor,"read");
        var grant=p.Members[actor];
        var detail=Detail(project,actor,issue);
        var followup=FollowupForIssue(project,issue);
        var rows=new List<TimelineEvent>();
        AppendDecisionRecords(project,issue,rows);
        AppendHandoffs(project,issue,rows);
        var visiblePulls=AppendPullHistory(project,detail.GitHub,grant,rows);
        var marks=PrByIssue(project,issue)+"/marks";
        int markCount=PrVisible(grant)?Count(marks):0;
        for(int i=1;i<=markCount;i++)
        {
            var m=Load<PrMark>($"{marks}/{i}")??throw new Denied(503);
            var label=m.State switch {
                "draft"=>"下書き","open"=>"レビュー中","closed"=>"取り下げ","merged"=>"統合済み",_=>"関連付け"
            };
            rows.Add(new(m.At,"changeRequest",m.Actor,$"PR #{m.Number}　{label}",Sequence:m.Number,Destination:"pulls"));
        }
        string? Name(Guid id)=>p.Members.GetValueOrDefault(id)?.Caption();
        foreach(var mark in StageHistory(project,issue))
            rows.Add(new(mark.At,"step",mark.Actor is Guid reviewer?Name(reviewer):"司法AI",
                $"{mark.From} → {mark.To}"+(mark.Reason==null?"":"\n"+mark.Reason),StateChanged:true));
        IssueFields? previous=null;
        string? previousState=null;
        IssueFlow? historyFlow=null;
        foreach(var (n, version, tagChanges) in IssueVersionHistory(project,detail.Item,detail.TagRevision))
        {
            void AppendTags()
            {
                foreach(var tag in tagChanges)
                    rows.Add(new(tag.At,"tags",tag.AgentName == null ? Name(tag.Actor) : $"AI {tag.AgentName} ({Name(tag.Actor)})",
                        tag.Delta.MemberText(),TagDelta:tag.Delta));
            }
            if(version==null){previousState=null;AppendTags();continue;}
            var fields=version.item.Fields;
            var kind=n==1?"created":version.action;
            var text=$"第{n}版　{fields.Title}";
            if(version.Step!=null)kind=version.action=="authorize"?"authorize":"step";
            var state=version.item.State;
            bool changed=previousState!=null && previousState!=state;
            if(changed)
            {
                // Today's diagram can rename or remove either endpoint of a past transition.
                if(historyFlow?.Revision!=version.FlowRevision)
                    historyFlow=version.FlowRevision==0?DefaultFlow():Load<IssueFlow>($"{FlowPath(project)}/{version.FlowRevision}");
                string Label(string id)=>historyFlow?.Nodes.FirstOrDefault(node=>node.Id==id)?.Label??id;
                var route=historyFlow?.Edges.FirstOrDefault(e=>e.From==previousState && e.To==state &&
                    historyFlow.Action(e)==version.action);
                var from=version.ReviewFrom is {} stage?StageLabel(stage):Label(previousState!);
                text=$"{from} → {Label(state)}\n{text}";
                if(route?.Label is {} label)text+=" ／ "+label;
            }
            else if(version.Step!=null)text+=" ／ "+version.Step;
            previousState=state;
            if(previous?.Assignee!=fields.Assignee || previous?.AgentName!=fields.AgentName)
            {
                if(kind=="edit") kind="assigned";
                var owner=fields.Assignee is Guid who ? Name(who)??"元メンバー" : null;
                text+=" ／ "+(fields.AgentName is string a?$"AI　{a}（責任者 {owner}）":
                    owner==null?"未割り当て":$"人間　{owner}");
            }
            if(version.item.ReviewTransfer is {} handoff && previous?.AgentName!=PmoAgent)
                text+=" ／ 実装責任者 "+(handoff.ImplementerAgent??handoff.ImplementerName)+$" ／ 担当ルール 第{handoff.WorkflowRevision}版";
            if(!string.IsNullOrWhiteSpace(version.reason)) text+=" ／ "+version.reason;
            var by=version.TriageAgent is {} triager?$"AI {triager} ({Name(version.Id)})":
                followup!=null && n<=(followup.StartedRevision??1) ? $"AI {followup.Guard.Route.Builder.Name}" :
                version.Id==Guid.Empty && kind=="complete"?"PMO":
                version.Id==Guid.Empty && version.ReviewFrom==AiStage?"司法AI":Name(version.Id);
            rows.Add(new(version.At,kind,by,text,Changes:
                previous!=null && (version.action=="edit" || previous.Assignee!=fields.Assignee ||
                    previous.AgentName!=fields.AgentName) ? ChangesBetween(previous,fields) : null,StateChanged:changed,AiCompletionRevision:version.AiCompletionRevision));
            previous=fields;
            AppendTags();
        }
        // Detail already enforces attachment visibility and expiry. Journal rows can reveal hidden files.
        foreach(var e in detail.Entries)
            rows.Add(new(e.At,e.Kind==null?"comment":"attachment",e.Id==followup?.Report?$"AI {e.Name}":Name(e.Author)??e.Name,e.Text,e));
        var recipes=RecipeKey(project,issue);
        var latest=Load<RecipeBook>(recipes)?.Latest??0;
        for(int v=1;v<=latest;v++)
        {
            var recipe=Published(recipes,v);
            if(recipe.ApprovedAt is {} published)
                rows.Add(new(published,"published",recipe.ApprovedBy,$"再現手順 第{v}版"));
            var trials=$"{recipes}/manual/{v}";
            int total=Count(trials);
            for(int n=1;n<=total;n++)
            {
                var trial=Load<TrialRecord>($"{trials}/{n}")??throw new Denied(409);
                rows.Add(new(trial.Recorded,"manual",trial.Actor,$"再現手順 第{v}版 ／ 第{n}回 ／ {trial.Result.Verdict}"));
            }
        }
        var cycles=CycleKey(project,issue);
        int changes=Count(cycles);
        for(int n=1;n<=changes;n++)
        {
            var change=Load<Improvement>($"{cycles}/{n}")??throw new Denied(409);
            var title=$"改善 #{n}";
            rows.Add(new(change.Created,"improvement","システム",title));
            if(Load<Resolution>($"{cycles}/closed/{change.Id}") is {} close)
                rows.Add(new(close.At,"resolved","システム",title));
        }
        if(grant.Allows("manage"))
        {
            var seen=new HashSet<Guid>();
            for(var work=LatestOrder(project,issue);work!=null;work=work.Previous is Guid prev?OrderAt(project,prev):null)
            {
                if(!seen.Add(work.Id)||work.Project!=project||work.Issue!=issue)throw new Denied(409);
                var title=$"課題 第{work.Revision}版";
                rows.Add(new(work.Created,"order","監督AI",title));
                if(work.Started is {} started)rows.Add(new(started,"claimed","実装AI",title));
                if(work.Submission is {} submitted)rows.Add(new(submitted.At,"submitted","実装AI",title));
                else if(work.Finished is {} finished)rows.Add(new(finished,"workStop","システム",title));
            }
            var findings=CourtRoot(project,issue)+"/findings";
            int total=Count(findings);
            for(int n=1;n<=total;n++)
            {
                var f=Load<Finding>($"{findings}/{n}")??throw new Denied(409);
                rows.Add(new(f.At,"finding","司法AI",$"第{n}回 ／ {f.Status}"));
            }
        }
        var root=ReviewRoot(project,issue);
        int count=Count(root);
        var entries=Count($"entries/{project}/{issue}");
        var governed=Governance(project,issue)!=null;
        var pending=false;
        for(int n=1;n<=count;n++)
        {
            var r=RequestAt(root,n);
            pending=n==count && ReviewState(project,detail.Item,entries,r) is "pending" or "running";
            var label=$"第{n}回 ／ 課題 第{r.Revision}版";
            rows.Add(new(r.Requested,"recheck",r.Name,label+
                (r.CancelledBy!=null && r.CancelledAt==null?"（取消済み）":""),Sequence:n,
                CanCancel:pending && !governed && (r.Requester==actor || grant.Allows("manage"))));
            if(r.CancelledBy is Guid by && r.CancelledAt is {} at)
                rows.Add(new(at,"cancelled",Name(by),label,Sequence:n));
            if(r.Response is {} a)
            {
                var result=a.Outcome switch {"pass"=>"テスト範囲で充足","fail"=>"未達",_=>"証拠不足"};
                var total=r.Criteria?.Length??0;
                var passed=a.Findings?.Count(f=>f.Status=="pass")??0;
                rows.Add(new(a.At,"rechecked",a.Account,$"{label} ／ {result}"+
                    (total>0?$"（{passed} / {total} 充足）":"")+ReviewPullSummary(a,visiblePulls),Sequence:n));
            }
        }
        if(grant.Allows("manage"))
        {
            var key=WordmarkRoot(project,actor);
            int last=Count(key);
            for(int n=1;n<=last;n++)
            {
                var c=Load<WordmarkChoice>($"{key}/{n}")??throw new Denied(409);
                if(c.Issue!=issue)continue;
                var title=$"{c.Prompt?.Title??"Demiglace のロゴ書体"} ／ 課題 第{c.Revision}版";
                const string link="decisions";
                rows.Add(new(c.Requested,"decision",c.Name,title,Destination:link,DecisionNumber:DecisionNumber(project,c.Id)));
                if(c.Decided is {} whenDecided)
                {
                    var answer=c.Prompt?.Resolve(c.Option)?.Label ?? c.Option switch {"playfairdisplay"=>"Playfair Display",
                        "cormorantgaramond"=>"Cormorant Garamond Italic","bodonimoda"=>"Bodoni Moda",
                        "parisienne"=>"Parisienne",_=>throw new Denied(409)};
                    rows.Add(new(whenDecided,"decided",c.Name,title+" ／ "+answer,Destination:link,DecisionNumber:DecisionNumber(project,c.Id)));
                }
            }
        }
        if(grant.Allows("legislate"))
        foreach(var id in RequirementIndex(ImpactKey(project,issue)).Items)
        {
            var last=Count(BillKey(project,id));
            for(int n=1;n<=last;n++)
            {
                var bill=ReadBill(project,id,n);
                if(!bill.Text.Issues.Contains(issue))continue;
                var label=$"{bill.Text.Title} ／ 第{n}版";
                rows.Add(new(bill.Created,"proposal",bill.AuthorName,label,Destination:"chamber"));
                foreach(var vote in bill.Ballots)
                    rows.Add(new(vote.At,"vote",Name(vote.Voter),label,Destination:"chamber"));
            }
        }
        var stopped=Control(project).Stopped;
        bool transferBlocked=!IssueTransferAllowed(project,detail.Item);
        bool assigneeBlocked=ReviewNeedsAssignee(project,detail.Item);
        return new {items=rows.OrderBy(x=>x.At).ToArray(),revision=detail.Item.Revision,entries,sequence=count,
            followup=FollowupIssueView(followup,actor),
            governed,pending,stopped,assigneeBlocked,transferBlocked,transferRestriction=AiRestriction(project,detail.Item.Id),
            canRequest=!assigneeBlocked && !transferBlocked && !stopped && grant.Allows("write") && !governed && detail.Item.State=="review" && !pending && detail.Item.ReviewStage==null};
    }
}
