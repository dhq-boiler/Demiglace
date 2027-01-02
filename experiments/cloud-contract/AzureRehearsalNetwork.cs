using Demiglace.Cloud;

static partial class InventoryChecks
{
    // This is a second in-memory inventory. A subnet inherits its scope from the trial VNet.
    sealed class RehearsalNetwork
    {
        internal sealed record Item(string Kind,string Id,Attempt Owner);
        internal sealed record Listing(TrialRequest Trial,Item[] Items,bool Complete=true,bool Settled=true);
        readonly TrialRequest trial;
        readonly Item[] order;
        readonly Item[] retained;
        readonly HashSet<Item> live;
        int removed;

        public RehearsalNetwork(TrialRequest request)
        {
            trial=request;
            var key=trial.Plan.Key;
            var groups=$"/subscriptions/{trial.AccountId}/resourceGroups";
            var network=$"{groups}/dg-net-{key.Id:N}";
            var prefix=network+"/providers/Microsoft.Network";
            var vnet=prefix+"/virtualNetworks/isolated";
            order=[
                new("Subnet",vnet+"/subnets/work",key),
                new("VirtualNetwork",vnet,key),
                new("NetworkSecurityGroup",prefix+"/networkSecurityGroups/work",key),
                new("ServiceEndpointPolicy",prefix+"/serviceEndpointPolicies/storage",key),
                new("WorkloadGroup",$"{groups}/dg-{key.Id:N}",key),
                new("NetworkGroup",network,key)
            ];
            retained=[new("Evidence",groups+"/archive",key),new("Monitor",groups+"/control",key)];
            live=[..order,..retained];
        }

        public Listing Read()=>new(trial,[..live]);
        public int Count=>order.Length;
        public IEnumerable<string> Removed=>order.Take(removed).Select(i=>i.Kind);
        public IEnumerable<string> Preserved=>retained.Where(live.Contains).Select(i=>i.Kind);

        bool Matches(Listing scan)=>scan.Trial==trial && scan.Complete && scan.Settled &&
            scan.Items.Length==live.Count && live.SetEquals(scan.Items);

        public bool Absent(TrialRequest request,Listing scan)=>request==trial && Matches(scan) &&
            removed==order.Length && live.SetEquals(retained);

        public bool RemoveNext(RecoveryResult workload,Listing scan)
        {
            if(workload.Progress.Request!=trial || !workload.Progress.Confirmed || workload.Decision!=Next.Reconcile ||
                workload.Scan is not {Status:"dependencies",FirstEmpty:null,Inventory:
                {Presence:Presence.Unknown,CreationSettled:true,Resources.Count:0}} ||
                !Matches(scan) || removed==order.Length || !live.Remove(order[removed]))return false;
            removed++;
            return true;
        }
    }

    static async Task AzureNetworkChecks(Action<bool,string> check)
    {
        var clock=new Clock();
        var key=new Attempt(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),
            new(Provider.Azure,TrialPolicy.TrialAlias,"test","test-a"));
        var start=clock.GetUtcNow();
        var plan=new Plan(key,"sku",Purchase.OnDemand,"image","recipe","app","symbols","policy",
            "quote",start.AddMinutes(10),start.AddMinutes(30));
        var trial=new TrialRequest(plan,Payload.Binary,Payload.SanitizedLog,95,Guid.NewGuid().ToString());
        var network=new RehearsalNetwork(trial);
        var group=$"/subscriptions/{trial.AccountId}/resourceGroups/dg-{key.Id:N}";
        var vm=$"{group}/providers/Microsoft.Compute/virtualMachines/dg-{key.Id:N}";
        var mock=new Mock();
        var listing=network.Read();
        using var fleet=new FleetInventory(trial,[vm],mock,clock){
            AzureDependenciesAbsent=request=>network.Absent(request,listing)};
        async Task<InventoryResult> Probe(string status)
        {
            mock.Page(new{value=Array.Empty<object>()},group+"/resources?");
            MissingAzureVm(mock,vm);
            var result=await fleet.InspectAsync("offline",true,default);
            check(result.Status==status && mock.Pages.Count==0,"Azure workload and network joint scan "+status);
            return result;
        }

        var progress=new CreationProgress(trial,null,null,CreationState.Succeeded);
        var waiting=new RecoveryResult(progress,await Probe("dependencies"),Next.Reconcile);
        check(waiting.Scan.FirstEmpty==null &&
            !network.RemoveNext(waiting with {Scan=waiting.Scan with {Status="remaining"}},listing),
            "Azure network waits for VM and NIC removal");
        foreach(var changed in new[]{
            waiting with {Progress=progress with {Request=trial with {Retry=1}}},
            waiting with {Progress=progress with {State=CreationState.Unknown}},
            waiting with {Decision=Next.Alert},waiting with {Decision=Next.Reclaim}
        })
            check(!network.RemoveNext(changed,listing),"Azure network requires an exact settled workload");
        var parts=listing.Items;
        var other=key with {Id=Guid.NewGuid()};
        foreach(var invalid in new[]{
            listing with {Complete=false},listing with {Settled=false},
            listing with {Trial=trial with {AccountId=Guid.NewGuid().ToString()}},
            listing with {Trial=trial with {Plan=plan with {Deadline=plan.Deadline.AddSeconds(1)}}},
            listing with {Items=parts[1..]},listing with {Items=[..parts,parts[0]]},
            listing with {Items=[..parts[..^1],parts[0]]},
            listing with {Items=[parts[0] with {Owner=other},..parts[1..]]},
            listing with {Items=[parts[0] with {Id=vm},..parts[1..]]},
            listing with {Items=[parts[0] with {Kind="Evidence"},..parts[1..]]}
        })
            check(!network.RemoveNext(waiting,invalid) && !network.Removed.Any(),
                "Azure changed ownership, scope or partial network listing prevents removal");
        var before=listing;
        for(int i=0;i<network.Count;i++)
        {
            check(network.RemoveNext(waiting,listing) && !network.RemoveNext(waiting,listing),
                "Azure network never removes a second item from a stale scan");
            listing=network.Read();
            if(i+1<network.Count)waiting=waiting with {Scan=await Probe("dependencies")};
        }
        check(network.Preserved.SequenceEqual(["Evidence","Monitor"]) &&
            !network.RemoveNext(waiting,listing) && !network.Absent(trial with {Retry=1},listing),
            "Azure network retains evidence and control and is bound to the same trial");
        foreach(var invalid in new[]{before,listing with {Complete=false},listing with {Settled=false},
                    listing with {Items=[..listing.Items,parts[0] with {Owner=other}]}})
        {
            var clean=network.Read();
            await Probe("confirming");
            clock.Advance(30);
            listing=invalid;
            check((await Probe("dependencies")).FirstEmpty==null,"Azure network resets workload empty interval");
            listing=clean;
            var first=await Probe("confirming");
            clock.Advance(29);
            await Probe("confirming");
            clock.Advance(1);
            check((await Probe("absent")).FirstEmpty==first.FirstEmpty,"Azure combined scans require 30 seconds");
            listing=invalid;
            await Probe("dependencies");
            listing=clean;
        }
    }
}
