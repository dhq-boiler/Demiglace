record AutomationControl(int Revision=0,bool Stopped=false,DateTimeOffset? ChangedAt=null);
record AutomationChange(int Revision,string Action);

sealed partial class Store
{
    static string AutomationKey(Guid project)=>$"automation/{project}/control";
    AutomationControl Control(Guid project)=>Load<AutomationControl>(AutomationKey(project))??new();

    public object ReadControl(Guid project,Human actor)
    {
        var p=Require(project,actor.Id,"read");
        var control=Control(project);
        if(!p.Members[actor.Id].Allows("manage"))return control;
        return ManagerControl(project,control);
    }

    object ManagerControl(Guid project,AutomationControl control)
    {
        // Keep unresolved runs visible across resume. A lease timeout is not a release receipt.
        var pendingReplays=Index().Active.Select(Batch)
            .Where(b=>b.Project==project && (b.Agent!=null || b.ClientId!=null)
                && b.State is "stopping" or "blocked")
            .OrderBy(b=>b.Runs[^1].Started)
            .Select(b=>new {
                issueNumber=GetIssue(project,b.Issue).Number,
                b.Version,b.Number,b.DeviceName,b.State,b.Runs[^1].Started
            }).ToArray();
        return new {control.Revision,control.Stopped,control.ChangedAt,pendingReplays};
    }

    public object ChangeControl(Guid project,Human actor,AutomationChange change)
    {
        var p=Require(project,actor.Id,"manage");
        var current=Control(project);
        if(change.Action is not ("stop" or "resume"))throw new Denied(400);
        bool stop=change.Action=="stop";
        if(current.Revision!=change.Revision || current.Stopped==stop)throw new Denied(409);
        var next=new AutomationControl(checked(current.Revision+1),stop,DateTimeOffset.UtcNow);
        Save(AutomationKey(project),next);
        if(stop)
        {
            // A generic integration key can also be used by an unattended process.
            foreach(var id in p.Members.Keys) InvalidateClients(project,id,actor.Id);
            foreach(var pointer in ActiveOrders().Where(x=>x.Project==project))
                Reconcile(p,OrderAt(project,pointer.Id));
            SweepQueue(onlyProject:project);
            StopFollowups(project,actor.Id);
            ReconcileReviews(p,stop:true);
            var root=RunnerRoot(project);
            Save(root+"/cursor",new IssueCount(Count(root)));
        }
        Log(project,actor.Id,"automation."+change.Action,project,$"v{next.Revision}");
        return ManagerControl(project,next);
    }
}
