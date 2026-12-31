record Transition(int Revision, string Action, string? Reason = null,int? FlowRevision=null,Guid? ReviewId=null,
    int? RequirementRevision=null,int? HandoffRevision=null);
record Notice(Guid Issue, int Number, int Revision, string Action, string By, DateTimeOffset At,int? Version=null,Guid? Run=null);
record Receipt(int Through,string? DocumentStamp=null);

sealed partial class Store
{
    IssueRef Summary(Issue i) => new(i.Id, i.Number, i.Fields.Title, i.Revision, i.State,
        i.Fields.Priority, i.Fields.Type, i.Fields.Assignee, i.Fields.Due, i.Fields.TargetVersion,
        i.Fields.Milestone, i.ReporterName, i.Resolution,
        EstimateHours:i.Fields.EstimateHours, RemainingHours:i.Fields.RemainingHours, Tags:i.Fields.Tags, AgentName:i.Fields.AgentName,ReviewTransfer:i.ReviewTransfer);

    Issue PersistIssue(Project p, Human? actor, Issue? old, Issue item, string action, string? reason = null, int? aiCompletionRevision=null,Guid? reviewId=null,string? triageAgent=null)
    {
        var project = p.Id;
        if(MissingAssignee(p,item))throw AssignmentBlocked();
        var finished=FinishStage(project,old,reviewId);
        var key = $"refs/{project}/{(item.Number-1)/PageSize}";
        var refs = Load<List<IssueRef>>(key) ?? [];
        Guid[] beforeTags = [];
        if (old is null)
        {
            Save($"count/{project}", new IssueCount(item.Number));
            refs.Add(Summary(item) with { Classified = item.Fields.Tags is { Length: > 0 } });
        }
        else
        {
            var index = (item.Number-1)%PageSize;
            if(AssigneeKey(old.Fields)!=AssigneeKey(item.Fields))EndHandoffKeys(project,old,actor?.Id);
            var previous = TagReference(old, refs);
            if (WaitingForInitialTags(project, old, item.State, previous))
                throw new Denied(422);
            beforeTags = previous.Tags ?? [];
            // A transition or a legacy editor must not restore the tags frozen in the old review.
            if (action != "edit" || item.Fields.Tags == null)
                item = item with { Fields = item.Fields with { Tags = previous.Tags } };
            refs[index] = Summary(item) with {
                TagRevision = previous.TagRevision,
                Classified = beforeTags.Length > 0 || item.Fields.Tags is { Length: > 0 } ? true : previous.Classified
            };
        }
        Save(key, refs);
        ChangeList(project);
        Save($"issues/{project}/{item.Id}", item);
        IndexNode(project,IssueRefOf(item.Id),item.Revision.ToString(),item.Fields.Title);
        Log(project,actor?.Id,"issue."+(old==null?"create":action),item.Id,$"v{item.Revision} {item.State}");
        var at = DateTimeOffset.UtcNow;
        var definition=Flow(project);
        GuestTransition(p,actor?.Id,old,item,at,definition,finished);
        var node=definition.Nodes.Single(n=>n.Id==item.State);
        var route=old==null?null:definition.Edges.SingleOrDefault(e=>e.From==old.State && e.To==item.State && definition.Action(e)==action);
        var step=route?.Label is {} label?label+" → "+node.Label:
            action=="authorize" || action.StartsWith("go:",StringComparison.Ordinal) || action=="return" && item.State!="working" ||
            action=="reopen" && old?.State!="done"?node.Label:null;
        var delta = TagDelta(beforeTags, item.Fields.Tags ?? [], project);
        Save($"versions/{project}/{item.Id}/{item.Revision}",
            new TimelineVersion(item,actor?.Id??Guid.Empty,at,action,reason,step,definition.Revision,delta,aiCompletionRevision,finished?.State,triageAgent));
        if(aiCompletionRevision is int rule)
            Log(project,actor?.Id,"issue.auto-transition",item.Id,$"v{item.Revision} {old!.State} -> {item.State} flow={definition.Revision} rule={rule}");
        if (delta != null) PublishTagChange(project, item.Id, new(item.Revision, null), at, delta);
        if (old == null && delta == null) QueueInitialTags(p, item, actor == null);
        if (action == "edit" && (old?.Fields.Assignee != item.Fields.Assignee ||
            old?.Fields.AgentName != item.Fields.AgentName)) action = "assigned";
        if(old?.ReviewTransfer!=item.ReviewTransfer)
        {
            var transfer=(item.ReviewTransfer??old?.ReviewTransfer)!;
            Log(project,actor?.Id,item.ReviewTransfer==null?"issue.restore":"issue.transfer",item.Id,
                $"v{item.Revision} workflow={transfer.WorkflowRevision} implementer={transfer.Implementer} agent={transfer.ImplementerAgent} coordinator={transfer.Coordinator}");
        }
        if(action=="assigned" && (old?.Fields.AgentName!=null || item.Fields.AgentName!=null))
            Log(project,actor?.Id,"issue.agent",item.Id,$"v{item.Revision} {item.Fields.Assignee} {item.Fields.AgentName??"none"}");
        if (action.StartsWith("go:",StringComparison.Ordinal) || action is "authorize" or "assigned" or "investigated" or "review" or "return" or "complete" or "reopen"
            or "duplicate" or "unneeded" or "unreproducible")
        {
            var notice = new Notice(item.Id, item.Number, item.Revision, action, triageAgent==null?actor?.Name??"PMO":"AI "+triageAgent, at);
            var recipient=node.Approver;
            foreach (var (user, grant) in p.Members)
            {
                if (!grant.Allows("read")) continue;
                if (user != recipient && user != item.Reporter && user != item.Fields.Assignee &&
                    !(action == "assigned" && user == old?.Fields.Assignee) &&
                    !(item.State=="review" && action is ("review" or "authorize") && grant.Allows("approve"))) continue;
                PushNotice(project,user,notice);
            }
        }
        return item;
    }

    void PushNotice(Guid project,Guid user,Notice notice)
    {
        var inbox=$"inbox/{project}/{user}";
        int n=checked(Count(inbox)+1);
        Save($"{inbox}/{n}",notice);
        Save(inbox,new IssueCount(n));
    }

    public Issue Move(Guid project, Human actor, Guid id, Transition change,bool compared=false)
        => MoveCore(project,actor,id,change,compared,null);

    Issue MoveCore(Guid project, Human actor, Guid id, Transition change,bool compared,ClientKey? session,int? aiCompletionRevision=null,string? triageAgent=null)
    {
        var permission = change.Action switch
        {
            "start" or "review" or "reopen" => "write",
            string a when a.StartsWith("go:",StringComparison.Ordinal) => "write",
            "investigated" => "run",
            "authorize" or "return" or "complete" or "duplicate" or "unneeded" or "unreproducible" => "approve",
            _ => throw new Denied(400)
        };
        Find(project,actor.Id);
        var old = GetIssue(project, id);
        var flow=Flow(project);
        var edge=session==null?flow.Edges.SingleOrDefault(e=>e.From==old.State && flow.Action(e)==change.Action):null;
        var p=Require(project,actor.Id,edge==null?permission:flow.Permission(edge));
        CheckTransition(project,old,actor,change,session);
        if (old.Revision != change.Revision) throw new Denied(409);
        var reviewId=AuthorizeReviewMove(p,old,actor,change);
        var approver=flow.Nodes.Single(n=>n.Id==old.State).Approver;
        if(approver!=null && (actor.Id!=approver || change.Action is not ("authorize" or "return")))
            throw new Denied(403);
        if(change.Action=="authorize" && (approver==null || change.FlowRevision!=flow.Revision))
            throw new Denied(409);
        if((change.Action=="authorize" || change.Action=="complete" && old.State=="review" && flow.Nodes.Any(n=>n.Approver!=null)) &&
            Load<TimelineVersion>($"versions/{project}/{id}/{old.Revision}")?.FlowRevision!=flow.Revision)
            throw new Denied(409);
        if(session==null && change.FlowRevision!=null && change.FlowRevision!=flow.Revision)throw new Denied(409);
        if(edge!=null && !compared && change.FlowRevision==null &&
           (change.Action.StartsWith("go:",StringComparison.Ordinal)||edge.Role!=null||edge.Label!=null||
            edge.RequireReason||change.Action is "return" or "reopen" && edge.To!="working"))throw new Denied(409);
        var state = edge?.To ?? (old.State, change.Action) switch
        {
            ("open","start") or ("review","return") when session!=null => "working",
            ("working","review") when session!=null => "review",
            ("working","investigated") => "working",
            (_, "duplicate" or "unneeded" or "unreproducible") when !flow.End(old.State) => "done",
            _ => throw new Denied(409)
        };
        // The sample teaches a second review. Closing from the list must not bypass the missing case.
        if(flow.End(state) && LocalReviewSample(old) &&
           (change.Action!="complete" || SampleStep(project,old)!="ready"))throw new Denied(409);
        var reason = change.Reason?.Trim();
        if (reason?.Length > 500 || ((edge?.RequireReason==true || state == "done" || change.Action is "return" or "authorize") &&
            string.IsNullOrWhiteSpace(reason))) throw new Denied(400);
        var next = old with { State=state, Resolution=state == "done" ? (compared?"verified":change.Action) : flow.End(state)?"closed":null,
            Reason=flow.End(state) || change.Action == "return" ? reason : null, Revision=old.Revision+1 };
        next=AssignOnMove(p,actor,old,next,change);
        next=TransferOnTransition(p,actor,old,next);
        var saved=PersistIssue(p, actor, old, next, change.Action, reason, aiCompletionRevision, reviewId, triageAgent);
        if(saved.State=="review" && old.State!="review" &&
           (saved.ReviewTransfer==null || Handoffs(project).StartReview))StartRegisteredAcceptance(p,saved);
        if(old.Resolution==null && saved.Resolution!=null)ResumePmo(p,id);
        return saved;
    }

    public object Inbox(Guid project, Guid user, int? before)
    {
        Require(project, user, "read");
        var key = $"inbox/{project}/{user}";
        var total = Count(key);
        var seen = Count(key+"/seen");
        var top = before is null ? total : Math.Clamp(before.Value,1,Math.Max(1,total))-1;
        int bottom = Math.Max(0,top-20);
        var items = new List<object>();
        for (int n=top; n>bottom; n--)
            items.Add(new { seq=n, notice=Load<Notice>($"{key}/{n}") });
        return new {total, seen, items, more=bottom>0};
    }

    public void ReadThrough(Guid project, Guid user, int through)
    {
        Require(project, user, "read");
        var key = $"inbox/{project}/{user}";
        if (through < 0 || through > Count(key)) throw new Denied(400);
        if (through > Count(key+"/seen")) Save(key+"/seen", new IssueCount(through));
    }
}
