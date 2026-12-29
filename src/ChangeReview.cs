using System.Text.Json;

sealed partial class Store
{
    PrIssue PrBasis(Guid project,Guid issue)
    {
        var item=GetIssue(project,issue);
        int entries=Count($"entries/{project}/{issue}");
        var root=ReviewRoot(project,issue);
        int n=Count(root);
        var review=n==0?null:RequestAt(root,n);
        var status=review==null?null:ReviewState(project,item,entries,review);
        if(status=="answered")status=review!.Response!.Outcome;
        return new(issue,item.Number,item.Fields.Title,item.Revision,item.State,entries,status,n);
    }

    bool PrEligible(Project p,PrItem item,Guid actor,string role) =>
        actor!=item.Author && p.Members.TryGetValue(actor,out var grant) && grant.Allows(role) && grant.Allows("read") &&
        Load<Human>("user/"+grant.Name)?.Digest.Length>0 &&
        item.Issues.All(id=>GetIssue(p.Id,id) is {} issue && issue.Fields.Assignee!=actor &&
            issue.ReviewTransfer?.Implementer!=actor && !WasPullWorker(p.Id,id,actor) &&
            (Governance(p.Id,id) is not {} roles || roles.Builder.Owner!=actor && roles.Supervisor.Owner!=actor));

    PrGate PrCheck(Project p,PrRepository repo,PrItem item,PrObservation? observation,Guid actor)
    {
        var control=Control(p.Id);
        var charter=Charter(p.Id);
        var issues=item.Issues.Select(id=>PrBasis(p.Id,id)).ToArray();
        var pin=Hash(JsonSerializer.SerializeToUtf8Bytes(new {
            p.Id,p.Revision,control=control.Revision,charter=charter.Revision,policy=PolicyFor(p.Id).Revision,
            flow=Flow(p.Id).Revision,repo,pr=item.Id,item.Generation,item.Mode,item.Content,item.Title,item.Body,
            item.Reviewer,item.State,issues
        }));
        bool review=PrEligible(p,item,actor,"approve");
        bool verify=PrEligible(p,item,actor,"run");
        bool integrate=review && p.Members[actor].Allows("environment");
        List<string> blockers=[];
        var origin=observation?.Origin;
        var diff=observation?.Diff;
        string[] approved,changes;
        bool verified=item.Proof is {Action:"pass"} proof && proof.Pin==pin && PrEligible(p,item,proof.Actor,"run");
        if(item.Linked)
        {
            // A mirrored decision is never a second local vote.
            var decisions=(origin?.Remarks??[]).Where(x=>x.Kind is "approve" or "changes" or "dismissed" &&
                !string.Equals(x.Author,origin?.Author,StringComparison.OrdinalIgnoreCase))
                .OrderBy(x=>x.At).GroupBy(x=>x.Author,StringComparer.OrdinalIgnoreCase).Select(g=>g.Last()).ToList();
            approved=decisions.Where(x=>x.Kind=="approve" && (item.Receipts??[]).Any(r=>
                r.Id==x.Id && r.At==x.At && r.Author==x.Author && r.Pin==pin &&
                x.Account==r.Reviewer && PrEligible(p,item,r.Reviewer,"approve"))).Select(x=>x.Author).ToArray();
            changes=decisions.Where(x=>x.Kind=="changes").Select(x=>x.Author).ToArray();
            if(origin==null)blockers.Add("external");
            else
            {
                if(origin.Truncated)blockers.Add("truncated");
                if(!origin.Mergeable)blockers.Add("protected");
                if(origin.Checks is not ("pass" or "none"))blockers.Add("checks");
                if(origin.Remarks.Any(x=>x.Resolved==false))blockers.Add("threads");
            }
        }
        else
        {
            var votes=(item.Votes??[]).Where(x=>x.Pin==pin && PrEligible(p,item,x.Actor,"approve")).ToList();
            approved=votes.Where(x=>x.Action=="approve" && (item.Reviewer==null || x.Actor==item.Reviewer))
                .Select(x=>x.Name).ToArray();
            changes=votes.Where(x=>x.Action=="changes").Select(x=>x.Name).ToArray();
            if(item.Threads?.Any(x=>!x.Resolved)==true)blockers.Add("threads");
        }
        if(!repo.Enabled)blockers.Add("disconnected");
        if(control.Stopped)blockers.Add("stopped");
        if(item.State!="open")blockers.Add(item.State);
        if(item.Error!=null || item.Uncertain!=null)blockers.Add("stale");
        if(item.Work!=null)blockers.Add("pending");
        if(diff==null)blockers.Add("unread");
        else if(diff.Conflict || diff.Tree==null)blockers.Add("conflict");
        else if(diff.Files.Length==0 || diff.Commits.Length==0)blockers.Add("empty");
        if(approved.Length==0)blockers.Add("approval");
        if(changes.Length!=0)blockers.Add("changes");
        if(!verified)blockers.Add("proof");
        if(issues.Any(x=>x.Check is "pending" or "running" or "inconclusive" or "fail"))blockers.Add("judgement");
        return new(pin,issues,review,verify,integrate,blockers.ToArray(),approved,changes,verified);
    }

    public object ReadPr(Guid project,int number,Human actor,int? before)
    {
        var p=Require(project,actor.Id,"read");
        if(!PrVisible(p.Members[actor.Id]))throw new Denied(403);
        var item=PrRead(project,number);
        var repo=PrRepo(project,item.Repository);
        var data=PrData(project,number);
        int last=before.HasValue?before.Value-1:item.Revision;
        if(last<=0 || last>item.Revision)throw new Denied(400);
        var from=Math.Max(1,last-59);
        var events=Enumerable.Range(from,last-from+1).Select(i=>
            Load<PrEvent>($"{PrKey(project,number)}/events/{i}")??throw new Denied(503)).ToArray();
        var grant=p.Members[actor.Id];
        var gate=PrCheck(p,repo,item,data,actor.Id);
        var key=PrKey(project,number);
        var recent=Enumerable.Range(Math.Max(1,item.Edition-19),Math.Min(item.Edition,20))
            .Select(i=>Load<PrEdition>($"{key}/editions/{i}")??throw new Denied(503)).ToArray();
        var archived=data?.Diff==null && recent.Length!=0?
            Load<PrDiff>(key+"/diff/"+recent[^1].Content):null;
        return new {item,repo,data,archived,recent,gate,events,more=from>1,actor=actor.Id,stopped=Control(project).Stopped,
            canWrite=grant.Allows("write"),canManage=grant.Allows("manage"),
            canEdit=grant.Allows("write") && (item.Author==actor.Id || grant.Allows("manage")),
            reviewers=p.Members.Where(x=>PrEligible(p,item,x.Key,"approve"))
                .Select(x=>new {id=x.Key,name=x.Value.Caption()}).ToArray()};
    }

    static void RequirePrDiff(PrItem item,PrGate gate,PrCommand cmd,PrObservation? data)
    {
        if(item.State!="open" || data?.Diff==null || item.Error!=null || item.Uncertain!=null ||
           cmd.Pin!=gate.Pin || gate.Blockers.Any(b=>b is "disconnected" or "empty" or "conflict" or "truncated"))
            throw new Denied(409);
    }

    void PrAllowExternal(Project p,PrItem item,Guid actor,PrGate gate,PrCommand cmd,PrObservation? data)
    {
        var grant=p.Members[actor];
        bool edit=grant.Allows("write") && (actor==item.Author || grant.Allows("manage"));
        if(cmd.Pin!=gate.Pin || cmd.Action!="sync" && (!cmd.Confirm || item.Uncertain!=null))throw new Denied(409);
        if(cmd.Action is not ("merge" or "sync") && !item.Linked)throw new Denied(400);
        if(cmd.Action is not ("sync" or "publish") && item.Error!=null)throw new Denied(409);
        if(item.Linked && cmd.Action is not ("sync" or "publish") && data?.Origin==null)throw new Denied(409);
        switch(cmd.Action)
        {
            case "sync":
                if(!grant.Allows("write") && !grant.Allows("approve") && !grant.Allows("run"))throw new Denied(403);
                if(item.State=="merged" || item.Linked && item.External==null && item.Uncertain==null)throw new Denied(409);
                break;
            case "publish":
                if(item.Author!=actor || !grant.Allows("write"))throw new Denied(403);
                if(item.External!=null || item.State!="draft")throw new Denied(409);
                break;
            case "merge":
                if(!gate.CanMerge)throw new Denied(403);
                if(gate.Blockers.Length!=0)throw new Denied(409);
                PrText(cmd.Text,500);
                break;
            case "approve":case "changes":
                if(!gate.CanReview)throw new Denied(403);
                RequirePrDiff(item,gate,cmd,data);
                PrText(cmd.Text,2000,cmd.Action=="approve");
                break;
            case "comment":case "inline":
                if(!grant.Allows("write") && !grant.Allows("approve"))throw new Denied(403);
                if(!item.Active)throw new Denied(409);
                if(cmd.Action=="inline")PrLine(data?.Diff,cmd.Position);
                PrText(cmd.Text,2000);
                break;
            case "ready":case "close":case "reopen":
                if(!edit)throw new Denied(403);
                if(cmd.Action=="ready" && item.State!="draft" || cmd.Action=="reopen" && item.State!="closed" ||
                   cmd.Action=="close" && !item.Active)throw new Denied(409);
                if(cmd.Action=="reopen")PrUnique(p.Id,item.Repository,item.Source,item.External,item.Number);
                break;
            default:throw new Denied(400);
        }
    }

    public object ChangePr(Guid project,int number,Human actor,PrCommand cmd)
    {
        var p=Require(project,actor.Id,"read");
        var grant=p.Members[actor.Id];
        if(!PrVisible(grant))throw new Denied(403);
        var item=PrRead(project,number);
        var repo=PrRepo(project,item.Repository);
        if(item.Revision!=cmd.Revision)throw new Denied(409);
        if(cmd.Action=="cancel")return CancelPr(p,repo,item,actor);
        if(Control(project).Stopped || item.Work!=null)throw new Denied(409);
        var data=PrData(project,number);
        var gate=PrCheck(p,repo,item,data,actor.Id);
        if(cmd.Action is "sync" or "merge" || item.Linked &&
            (cmd.Action=="publish" || data?.Origin!=null && cmd.Action is "approve" or "changes" or "comment" or "inline" or "ready" or "close" or "reopen"))
        {
            PrAllowExternal(p,item,actor.Id,gate,cmd,data);
            return SubmitPr(project,repo,item,actor,cmd);
        }
        bool edit=grant.Allows("write") && (actor.Id==item.Author || grant.Allows("manage"));
        string? text=null;
        PrPosition? position=null;
        int? thread=null;
        var pin=gate.Pin;
        var at=DateTimeOffset.UtcNow;
        if(item.Uncertain!=null && cmd.Action!="acknowledge")throw new Denied(409);
        switch(cmd.Action)
        {
            case "acknowledge":
                if(!grant.Allows("manage") || !grant.Allows("environment"))throw new Denied(403);
                if(item.Uncertain is not {Checked:true} || !cmd.Confirm || cmd.Pin!=pin)throw new Denied(409);
                text=PrText(cmd.Text,500);
                item=item with {Uncertain=null,Error=null};
                break;
            case "link":
                if(!grant.Allows("write"))throw new Denied(403);
                if(cmd.Issue is not Guid issue || item.Issues.Length>=16)throw new Denied(400);
                var target=GetIssue(project,issue);
                PrAttach(project,item,issue);
                text=$"#{target.Number}";
                item=item with {Issues=[..item.Issues,issue],Generation=item.Generation+1};
                break;
            case "bind":
                if(!edit)throw new Denied(403);
                if(!item.Linked || !item.Active || data?.Origin!=null || cmd.External is not >0 ||
                   item.External==cmd.External)throw new Denied(409);
                PrUnique(project,repo.Id,item.Source,cmd.External,number);
                item=item with {External=cmd.External,Generation=item.Generation+1,Error=null};
                text=$"#{cmd.External}";
                break;
            case "edit":
                if(!edit)throw new Denied(403);
                if(!item.Active || item.Linked && item.External!=null)throw new Denied(409);
                item=item with {Title=PrTitle(cmd.Title),Body=PrText(cmd.Text,6000,true),Generation=item.Generation+1};
                text=item.Title;
                break;
            case "reviewer":
                if(!edit)throw new Denied(403);
                if(item.Linked || !item.Active)throw new Denied(409);
                if(cmd.Reviewer is Guid who && !PrEligible(p,item,who,"approve"))throw new Denied(403);
                text=cmd.Reviewer is Guid id?p.Members[id].Caption():"指定なし";
                if(cmd.Reviewer==item.Reviewer)throw new Denied(409);
                if(cmd.Reviewer is Guid assigned)
                {
                    var main=GetIssue(project,item.Issues[0]);
                    PushNotice(project,assigned,new(main.Id,main.Number,main.Revision,"prReview",actor.Name,at,item.Number));
                }
                item=item with {Reviewer=cmd.Reviewer,Generation=item.Generation+1};
                break;
            case "ready":case "close":case "reopen":
                if(!edit)throw new Denied(403);
                if(cmd.Action=="ready" && (item.Linked || item.State!="draft") || cmd.Action=="reopen" && item.State!="closed" ||
                    cmd.Action=="close" && !item.Active)throw new Denied(409);
                if(cmd.Action=="reopen")PrUnique(project,repo.Id,item.Source,item.External,item.Number);
                text=PrText(cmd.Text,500,cmd.Action=="ready");
                item=item with {State=cmd.Action=="close"?"closed":item.Linked?"draft":"open",Generation=item.Generation+1};
                break;
            case "approve":case "changes":
                if(!gate.CanReview)throw new Denied(403);
                if(item.Linked)throw new Denied(409);
                RequirePrDiff(item,gate,cmd,data);
                text=PrText(cmd.Text,2000,cmd.Action=="approve");
                var votes=(item.Votes??[]).Where(x=>x.Actor!=actor.Id && x.Pin==pin);
                item=item with {Votes=[..votes,new(actor.Id,actor.Name,cmd.Action,pin,at)]};
                break;
            case "pass":case "fail":
                if(!gate.CanVerify)throw new Denied(403);
                RequirePrDiff(item,gate,cmd,data);
                text=PrText(cmd.Text,2000);
                item=item with {Proof=new(actor.Id,actor.Name,cmd.Action,pin,at)};
                break;
            case "comment":case "inline":case "reply":case "resolve":case "unresolve":
                if(!grant.Allows("write") && !grant.Allows("approve"))throw new Denied(403);
                if(item.Linked || !item.Active)throw new Denied(409);
                text=PrText(cmd.Text,2000,cmd.Action is "resolve" or "unresolve");
                if(cmd.Action=="comment")break;
                var threads=(item.Threads??[]).ToList();
                if(cmd.Action=="inline")
                {
                    if(cmd.Pin!=pin || item.Error!=null || threads.Count>=100)throw new Denied(409);
                    position=PrLine(data?.Diff,cmd.Position);
                    thread=item.Revision+1;
                    threads.Add(new(thread.Value,actor.Id,actor.Name,position,pin,data!.Diff!.Head,item.Edition));
                }
                else
                {
                    var row=threads.SingleOrDefault(t=>t.Number==cmd.Thread)??throw new Denied(404);
                    thread=row.Number;
                    if(cmd.Action!="reply")
                    {
                        if(actor.Id!=row.Actor && !gate.CanReview)throw new Denied(403);
                        if(row.Resolved==(cmd.Action=="resolve"))throw new Denied(409);
                        threads[threads.IndexOf(row)]=row with {Resolved=!row.Resolved};
                    }
                }
                item=item with {Threads=threads.ToArray()};
                break;
            default:throw new Denied(400);
        }
        return PrSave(project,actor,item,cmd.Action,text,pin,position,thread);
    }
}
