using System.Collections.Concurrent;

sealed partial class Store
{
    // Never hold the project gate, a transaction or a database connection while a browser waits.
    sealed record PendingList(Task Signal) : IResult
    {
        public async Task ExecuteAsync(HttpContext context)
        {
            try { await Signal.WaitAsync(TimeSpan.FromSeconds(6),context.RequestAborted); }
            catch(TimeoutException) {}
            catch(OperationCanceledException) when(context.RequestAborted.IsCancellationRequested) { return; }
            await Results.Json(Signal.IsCompleted).ExecuteAsync(context);
        }
    }

    static readonly ConcurrentDictionary<Guid,TaskCompletionSource> listSignals=new();
    HashSet<Guid>? changedLists;
    Guid ListStamp(Guid project)=>Load<GuidRef>($"list-version/{project}")?.Id??Guid.Empty;

    void ChangeList(Guid project)
    {
        if((changedLists??=[]).Add(project))
            Save($"list-version/{project}",new GuidRef(Guid.NewGuid()));
    }

    void NotifyLists()
    {
        if(changedLists==null)return;
        foreach(var project in changedLists)
            if(listSignals.TryRemove(project,out var source))source.TrySetResult();
        changedLists=null;
    }

    public IResult WaitForList(Guid project,Guid actor,Guid since,bool summary)
    {
        if(summary)
        {
            var g=Find(project,actor).Members[actor];
            if(!g.Allows("manage") && !g.Allows("audit"))throw new Denied(403);
        }
        else Require(project,actor,"read");
        var signal=listSignals.GetOrAdd(project,static _=>new(TaskCreationOptions.RunContinuationsAsynchronously));
        return since==ListStamp(project)?new PendingList(signal.Task):Results.Json(true);
    }
}
