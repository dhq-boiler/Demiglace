using Demiglace.Cloud;
using System.Net.Http.Json;
using System.Text.Json;

static partial class InventoryChecks
{
    // A canned empty reply could pass even if the observer skipped reclamation.
    sealed class RehearsalInventory(Attempt owner,IEnumerable<Resource> initial)
    {
        readonly Dictionary<string,Resource> live=initial.ToDictionary(r=>r.Id,StringComparer.OrdinalIgnoreCase);
        public IEnumerable<Resource> Owned=>live.Values.Where(r=>r.Owner==owner);
        public bool Only(Resource other)=>live.Count==1 && live.GetValueOrDefault(other.Id)==other;

        public bool Reclaim(Next action,Observation scan)
        {
            if(action!=Next.Reclaim || !scan.CompleteInventory || !scan.CreationSettled ||
                scan.Presence!=Presence.Present || scan.Resources.Count==0)return false;
            var ids=new HashSet<string>(live.Comparer);
            foreach(var resource in scan.Resources)
                if(resource.Owner!=owner || !ids.Add(resource.Id) ||
                    live.GetValueOrDefault(resource.Id)!=resource)return false;
            foreach(var id in ids)live.Remove(id);
            return true;
        }
    }

    static void AzureReclamationChecks(Action<bool,string> check)
    {
        var key=new Attempt(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),new(Provider.Azure,"test","test","a"));
        var disk=new Resource("disk",ResourceKind.Disk,key);
        var other=new Resource("other",ResourceKind.Disk,key with {Id=Guid.NewGuid()});
        var inventory=new RehearsalInventory(key,[disk,other]);
        var full=new Observation(Presence.Present,true,true,[disk]);
        foreach(var scan in new[]{
            full with {Resources=[disk,other]},full with {Resources=[disk,disk]},
            full with {Resources=[other with {Owner=key}]},full with {Resources=[disk with {Kind=ResourceKind.Vm}]},
            full with {CompleteInventory=false},full with {CreationSettled=false},full with {Presence=Presence.Unknown}})
            check(!inventory.Reclaim(Next.Reclaim,scan) && inventory.Owned.Single()==disk,
                "Azure partial, duplicate or foreign scan cannot drain a trial");
        check(!inventory.Reclaim(Next.Alert,full) && !inventory.Reclaim(Next.Collect,full),
            "Azure observation alone does not authorize removal");
        check(inventory.Reclaim(Next.Reclaim,full) && !inventory.Reclaim(Next.Reclaim,full) && inventory.Only(other),
            "Azure drain is one-shot and retains the unrelated resource");
    }

    static async Task<bool> SingleContinuation(TextReader input,string nonce,string digest,
        DateTimeOffset deadline,TimeProvider clock,CancellationToken token)
    {
        // Read one extra character to reject both a duplicate and an unterminated request before reclamation.
        var expected=nonce+"|"+digest+"\n";
        var buffer=new char[expected.Length+1];
        var count=await input.ReadBlockAsync(buffer.AsMemory(),token);
        return count==expected.Length && buffer.AsSpan(0,count).SequenceEqual(expected) &&
            !token.IsCancellationRequested && clock.GetUtcNow()<deadline;
    }

    static async Task AzureContinuationChecks(Action<bool,string> check)
    {
        var clock=new Clock();
        var nonce=new string('a',32);
        var digest=new string('B',64);
        var line=nonce+"|"+digest+"\n";
        var deadline=clock.GetUtcNow().AddTicks(1);
        Task<bool> Accept(string message)=>SingleContinuation(new StringReader(message),nonce,digest,
            deadline,clock,CancellationToken.None);
        check(await Accept(line),"Azure continuation one tick before deadline");
        foreach(var invalid in new[]{"",line[..^1],line+line,line+"\n",line+"x",line.Replace('a','b'),line.Replace('B','A')})
            check(!await Accept(invalid),"Azure missing, truncated, duplicated or mismatched continuation");
        deadline=clock.GetUtcNow();
        check(!await Accept(line),"Azure cannot resume at the original deadline");
        clock.Advance(1);
        check(!await Accept(line),"Azure cannot resume after the original deadline");
    }

    // Only the disposable local Web receives progress. All Azure responses come from Mock.
    internal static async Task VerifyAzureRehearsal(TrialRequest trial,CreationJournal journal,HttpClient monitor,
        string? recordingSha256,string? standbyDigest,bool windowOnly=false)
    {
        var plan=trial.Plan;
        var key=plan.Key;
        using var limit=new CancellationTokenSource(TimeSpan.FromSeconds(standbyDigest==null?55:85));
        var token=limit.Token;
        Guid refresh;
        using(journal.Lock())
        {
            var entry=journal.ReadLocked();
            if(!entry.LookupOnly || entry.MonitorRun!=key.Run || entry.AcceptedRefresh is not Guid accepted)
                throw new InvalidDataException("Missing monitored dispatch");
            refresh=accepted;
        }
        if(journal.TryMarkDispatch())throw new InvalidOperationException("Unexpected second dispatch");
        using var response=await monitor.PostAsJsonAsync("/api/projects/recovery-deadline",new {
            attempt=key.Id,run=key.Run,region=key.Scope.Region,provider="azure",refresh
        },token);
        response.EnsureSuccessStatusCode();
        var timing=await response.Content.ReadFromJsonAsync<JsonElement>(token);
        var start=timing.GetProperty("submittedAt").GetDateTimeOffset();
        var deadline=timing.GetProperty("deadline").GetDateTimeOffset();
        if(deadline-start!=TrialPolicy.Duration || start<plan.Deadline-TrialPolicy.Duration)
            throw new InvalidDataException("Unexpected rehearsal window");
        if(windowOnly)
        {
            var observedAt=DateTimeOffset.UtcNow;
            if(observedAt<start || observedAt>=deadline)throw new InvalidDataException("Inactive rehearsal");
            Console.WriteLine(JsonSerializer.Serialize(new {submittedAt=start,deadline}));
            return;
        }

        var group=$"/subscriptions/{trial.AccountId}/resourceGroups/dg-{key.Id:N}";
        const string vmType="Microsoft.Compute/virtualMachines",diskType="Microsoft.Compute/disks";
        var vmName=$"dg-{key.Id:N}";
        string Id(string type)=>group+$"/providers/{type}/"+(type==vmType?vmName:"leftover");
        var vm=Id(vmType);
        if(recordingSha256!=null && (recordingSha256.Length!=64 ||
            recordingSha256.AsSpan().IndexOfAnyExcept("0123456789abcdef".AsSpan())>=0))
            throw new InvalidDataException("Invalid recording receipt");
        var evidence=recordingSha256==null?Evidence.Failed:Evidence.Stored;
        var finished=new State(Dispatched:true,Authorized:true,Finished:true,Evidence:evidence);
        var machine=new Resource(vm,ResourceKind.Vm,key);
        var types=new Dictionary<string,ResourceKind>{
            [diskType]=ResourceKind.Disk,["Microsoft.Network/networkInterfaces"]=ResourceKind.NetworkInterface,
            ["Microsoft.Compute/snapshots"]=ResourceKind.Snapshot,["Microsoft.Network/publicIPAddresses"]=ResourceKind.Address};
        var foreign=key with {Id=Guid.NewGuid()};
        var other=new Resource($"/subscriptions/{trial.AccountId}/resourceGroups/dg-{foreign.Id:N}/providers/{diskType}/leftover",
            ResourceKind.Disk,foreign);
        var inventory=new RehearsalInventory(key,types.Select(pair=>new Resource(Id(pair.Key),pair.Value,key))
            .Append(machine).Append(other));
        object Item(string type,Guid owner)=>new{id=Id(type),name=type==vmType?vmName:"leftover",type,location=key.Scope.Region,
            tags=new{dg_project=key.Project.ToString("N"),dg_run=key.Run.ToString("N"),
                dg_attempt=owner.ToString("N"),dg_expires=plan.Deadline.ToUnixTimeSeconds().ToString(
                    System.Globalization.CultureInfo.InvariantCulture)}};
        var mock=new Mock();
        var network=new RehearsalNetwork(trial);
        RehearsalNetwork.Listing? listing=null;
        using var fleet=new FleetInventory(trial,types.Keys.Select(Id).Append(vm),mock,TimeProvider.System){
            AzureDependenciesAbsent=request=>network.Absent(request,listing=network.Read())};
        var operation=Guid.NewGuid();
        var correlation=Guid.NewGuid();
        var begin=AzureEvent(key,trial.AccountId,vm,operation,correlation,start);
        var end=AzureEvent(key,trial.AccountId,vm,operation,correlation,DateTimeOffset.UtcNow,"Succeeded");

        void History(params object[] events)
        {
            MissingAzureVm(mock,vm);
            mock.Page(new{value=events},"/Microsoft.Insights/eventtypes/management/values?");
        }
        void Resources(params object[] items)=>mock.Page(new{value=items},group+"/resources?");
        void Empty()
        {
            if(inventory.Owned.Any() || !inventory.Only(other))
                throw new InvalidDataException("Rehearsal inventory did not drain cleanly");
            Resources();
            MissingAzureVm(mock,vm);
        }
        async Task<RecoveryResult> Probe(CreationState expected,Next next)
        {
            var result=await fleet.ReconcileAsync(journal,"offline",token);
            if(result.Progress.State!=expected || result.Decision!=next || mock.Pages.Count!=0 ||
                result.Scan.FirstEmpty!=null && !result.Progress.Confirmed)
                throw new InvalidDataException("Unexpected recovery observation");
            return result;
        }
        async Task Report(bool closed)
        {
            var elapsed=(int)(DateTimeOffset.UtcNow-start).TotalSeconds;
            if(await fleet.ReconcileAndReportAsync(journal,"offline",monitor,elapsed,true,token)!=closed ||
                mock.Pages.Count!=0)throw new InvalidDataException("Unexpected recovery delivery");
        }

        // Keep this negative control isolated: a later valid listing cannot resolve an ownership alert.
        var conflict=new Mock();
        conflict.Page(new{value=new[]{Item(diskType,foreign.Id)}},group+"/resources?");
        using var isolated=new FleetInventory(trial,[Id(diskType)],conflict,TimeProvider.System);
        var mismatch=(await isolated.InspectAsync("offline",true,token)).Inventory;
        var alert=Lifecycle.Decide(plan,finished,mismatch,DateTimeOffset.UtcNow);
        if(alert!=Next.Alert || mismatch.Resources.Single().Owner!=null || inventory.Reclaim(alert,mismatch))
            throw new InvalidDataException("Unexpected recovery ownership");

        // An empty group while the write event is delayed cannot start the 30-second interval.
        History();
        Resources();
        await Probe(CreationState.Unknown,Next.Reconcile);
        History(begin);
        Resources();
        await Probe(CreationState.Pending,Next.Reconcile);
        History(end,begin);
        Resources(Item(vmType,key.Id));
        var created=await Probe(CreationState.Succeeded,Next.Reclaim);
        if(created.Progress.Activity is not {Outcome:CreationState.Succeeded} proof ||
            proof.Operation!=operation || proof.Correlation!=correlation || created.Scan.Inventory.Resources.Single()!=machine)
            throw new InvalidDataException("Unverified VM or operation");
        var running=created.Scan.Inventory;
        var now=DateTimeOffset.UtcNow;
        var collecting=Lifecycle.Decide(plan,finished with {Evidence=Evidence.Uploading},running,now);
        if(collecting!=Next.Collect || inventory.Reclaim(collecting,running) ||
            !inventory.Reclaim(Lifecycle.Decide(plan,finished,running,now),running))
            throw new InvalidDataException("Unexpected VM release decision");

        // The local provider outlives both observers. Replaying the fixture on takeover would recreate the VM.
        if(standbyDigest!=null)
        {
            var nonce=Guid.NewGuid().ToString("N");
            var pending=inventory.Owned.Select(r=>r.Kind.ToString()).Order(StringComparer.Ordinal).ToArray();
            if(inventory.Owned.Any(r=>r.Kind==ResourceKind.Vm) || pending.Length!=types.Count)
                throw new InvalidDataException("Unexpected standby inventory");
            Console.WriteLine(JsonSerializer.Serialize(new {nonce,attempt=key.Id,run=key.Run,refresh,
                submittedAt=start,deadline,vmReleasedAt=DateTimeOffset.UtcNow,recordingSha256,pending}));
            await Console.Out.FlushAsync(token);
            if(!await SingleContinuation(Console.In,nonce,standbyDigest,deadline,TimeProvider.System,token))
                throw new InvalidDataException("Unconfirmed standby");
        }
        var remaining=types.Keys.Where(t=>inventory.Owned.Any(r=>r.Id==Id(t))).Select(t=>Item(t,key.Id)).ToArray();
        Resources(remaining);
        var owned=await Probe(CreationState.Succeeded,Next.Reclaim);
        var resources=owned.Scan.Inventory.Resources;
        if(resources.Count!=types.Count || !resources.Select(r=>r.Kind).ToHashSet().SetEquals(types.Values) ||
            !inventory.Reclaim(owned.Decision,owned.Scan.Inventory))
            throw new InvalidDataException("Incomplete Azure inventory");

        for(int i=0;i<network.Count;i++)
        {
            listing=null;
            Empty();
            var workload=await Probe(CreationState.Succeeded,Next.Reconcile);
            if(listing==null || !network.RemoveNext(workload,listing))
                throw new InvalidDataException("Unconfirmed network dependency");
        }
        var released=DateTimeOffset.UtcNow;
        Empty();
        await Report(false);
        // A delayed nonempty listing must invalidate the first scan, without a duplicate removal.
        Resources(remaining);
        await Report(false);
        await Task.Delay(50,token);
        Empty();
        var clean=await Probe(CreationState.Succeeded,Next.Reconcile);
        var first=clean.Scan.FirstEmpty??throw new InvalidDataException("Missing first complete empty scan");
        Empty();
        await Report(false);
        await Task.Delay(TimeSpan.FromSeconds(30.2),token);
        Empty();
        await Report(true);
        var recovery=new {activity=proof.Outcome.ToString(),foreignResource=alert.ToString(),
            evidence=evidence.ToString(),residuals=resources.Select(r=>r.Kind.ToString()).Order(StringComparer.Ordinal)};
        var infrastructure=new {releasedAt=released,removed=network.Removed,preserved=network.Preserved};
        Console.WriteLine(JsonSerializer.Serialize(new {firstEmpty=first,infrastructure,attempt=key.Id,run=key.Run,refresh,
            project=key.Project,quote=plan.QuoteId,artifact=plan.ArtifactDigest,symbols=plan.SymbolDigest,
            recipe=plan.RecipeDigest,simulationOnly=true,recordingSha256,recovery,
            reclaimed=resources.Append(machine).Select(r=>r.Kind.ToString()).Order(StringComparer.Ordinal),
            foreignPreserved=inventory.Only(other)}));
    }
}
