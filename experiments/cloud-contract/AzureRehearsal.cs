using Demiglace.Cloud;
using System.Net.Http.Json;
using System.Text.Json;

static partial class InventoryChecks
{
    // Only the disposable local Web receives progress. All Azure responses come from Mock.
    internal static async Task VerifyAzureRehearsal(TrialRequest trial,CreationJournal journal,HttpClient monitor,
        string? recordingSha256)
    {
        var plan=trial.Plan;
        var key=plan.Key;
        using var limit=new CancellationTokenSource(TimeSpan.FromSeconds(55));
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

        var group=$"/subscriptions/{trial.AccountId}/resourceGroups/dg-{key.Id:N}";
        var vm=group+$"/providers/Microsoft.Compute/virtualMachines/dg-{key.Id:N}";
        if(recordingSha256!=null && (recordingSha256.Length!=64 ||
            recordingSha256.AsSpan().IndexOfAnyExcept("0123456789abcdef".AsSpan())>=0))
            throw new InvalidDataException("Invalid recording receipt");
        var evidence=recordingSha256==null?Evidence.Failed:Evidence.Stored;
        var finished=new State(Dispatched:true,Authorized:true,Finished:true,Evidence:evidence);
        var running=new Observation(Presence.Present,true,true,[new(vm,ResourceKind.Vm,key)],GuestReady:true);
        var now=DateTimeOffset.UtcNow;
        if(Lifecycle.Decide(plan,finished with {Evidence=Evidence.Uploading},running,now)!=Next.Collect ||
            Lifecycle.Decide(plan,finished,running,now)!=Next.Reclaim)
            throw new InvalidDataException("Unexpected VM release decision");
        var types=new[]{"Microsoft.Compute/disks","Microsoft.Network/networkInterfaces",
            "Microsoft.Compute/snapshots","Microsoft.Network/publicIPAddresses"};
        string Id(string type)=>group+$"/providers/{type}/leftover";
        object Item(string type,Guid owner)=>new{id=Id(type),name="leftover",type,location=key.Scope.Region,
            tags=new{dg_project=key.Project.ToString("N"),dg_run=key.Run.ToString("N"),
                dg_attempt=owner.ToString("N"),dg_expires=plan.Deadline.ToUnixTimeSeconds().ToString(
                    System.Globalization.CultureInfo.InvariantCulture)}};
        var mock=new Mock();
        using var fleet=new FleetInventory(trial,types.Select(Id).Append(vm),mock,TimeProvider.System);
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

        // An empty group while the write event is delayed cannot start the 30-second interval.
        History();
        Resources();
        await Probe(CreationState.Unknown,Next.Reconcile);
        History(begin);
        Resources();
        await Probe(CreationState.Pending,Next.Reconcile);
        History(end,begin);
        Resources(Item(types[0],Guid.NewGuid()));
        var unrelated=await Probe(CreationState.Succeeded,Next.Alert);
        if(unrelated.Progress.Activity is not {Outcome:CreationState.Succeeded} proof ||
            proof.Operation!=operation || proof.Correlation!=correlation ||
            unrelated.Scan.Inventory.Resources.Single().Owner!=null)
            throw new InvalidDataException("Unexpected recovery ownership");

        var remaining=types.Select(t=>Item(t,key.Id)).ToArray();
        Resources(remaining);
        var owned=await Probe(CreationState.Succeeded,Next.Reclaim);
        var resources=owned.Scan.Inventory.Resources;
        if(resources.Any(r=>r.Owner!=key) || resources.Count!=types.Length ||
            !resources.Select(r=>r.Kind).ToHashSet().SetEquals([ResourceKind.Disk,ResourceKind.Address,
                ResourceKind.NetworkInterface,ResourceKind.Snapshot]))
            throw new InvalidDataException("Incomplete Azure inventory");

        Empty();
        await Report(false);
        // The first empty group listing was incomplete. A later listing must invalidate it.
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
        var recovery=new {activity=proof.Outcome.ToString(),foreignResource=unrelated.Decision.ToString(),
            evidence=evidence.ToString(),residuals=resources.Select(r=>r.Kind.ToString()).Order(StringComparer.Ordinal)};
        Console.WriteLine(JsonSerializer.Serialize(new {firstEmpty=first,attempt=key.Id,run=key.Run,refresh,
            project=key.Project,quote=plan.QuoteId,artifact=plan.ArtifactDigest,symbols=plan.SymbolDigest,
            recipe=plan.RecipeDigest,simulationOnly=true,recordingSha256,recovery}));
    }
}
