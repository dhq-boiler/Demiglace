using Demiglace.Cloud;

if(args is ["--recover-handoff"])
{
    DispatchLoopback.Recover();
    return;
}

if(args is ["--dispatch-loopback"])
{
    await DispatchLoopback.Run();
    return;
}

if(args is ["--dispatch-fixture",var nonce,var cloud])
{
    DispatchChecks.Child(Guid.ParseExact(nonce,"N"),Enum.Parse<Provider>(cloud));
    return;
}

var count = 0;
void Check(bool ok, string name)
{
    if (!ok) throw new Exception(name);
    count++;
}
await DispatchChecks.Run(Check);
var now = DateTimeOffset.UnixEpoch;
foreach (var provider in new[] { Provider.Aws, Provider.Azure, Provider.Google })
{
    var key = new Attempt(Guid.NewGuid(), Guid.NewGuid(), Guid.NewGuid(), new(provider,"test","region","zone"));
    var plan = new Plan(key,"sku",Purchase.OnDemand,"image","recipe","app","pdb","policy","quote",
        now.AddMinutes(1),now.AddMinutes(10));
    var fresh = new State(Authorized:true);
    var sent = fresh with { Dispatched=true };
    var unknown = new Observation(Presence.Unknown,false,false,[]);
    var gone = new Observation(Presence.ConfirmedAbsent,true,true,[]);
    var vm = new Resource("vm",ResourceKind.Vm,key);
    var disk = new Resource("disk",ResourceKind.Disk,key);
    var ready = new Observation(Presence.Present,true,true,[vm,disk],true);
    var done = sent with { Finished=true };
    void Expect(Next expected, State state, Observation obs, int minute=0) =>
        Check(Lifecycle.Decide(plan,state,obs,now.AddMinutes(minute))==expected, $"{provider} {expected}");

    Expect(Next.Hold,new(),unknown);
    Expect(Next.Hold,fresh,unknown,1);
    Expect(Next.Hold,fresh with { Stop=true },unknown);
    Expect(Next.DispatchOnce,fresh,unknown);
    Expect(Next.Reconcile,sent,unknown);
    Expect(Next.Reconcile,sent,gone with { CreationSettled=false });
    Expect(Next.Reconcile,sent,gone with { CompleteInventory=false });
    Expect(Next.Reconcile,sent,ready with { GuestReady=false });
    Expect(Next.Run,sent,ready,2);
    Expect(Next.Collect,done,ready);
    Expect(Next.Collect,sent with { Stop=true },ready);
    Expect(Next.Reclaim,done with { Evidence=Evidence.Failed },ready);
    Expect(Next.Reclaim,done with { Evidence=Evidence.Stored },ready);
    Expect(Next.Reclaim,done with { Evidence=Evidence.Uploading },ready,10);
    Expect(Next.Reclaim,sent with { Authorized=false },ready);
    Expect(Next.Reclaim,sent with { Reclaiming=true },ready);
    Expect(Next.Reclaim,sent,ready with { Resources=[disk] });
    Expect(Next.Alert,sent,ready with { Resources=[vm,vm with { Id="other" }] });
    Expect(Next.Alert,sent,ready with { Resources=[vm with { Owner=key with { Id=Guid.NewGuid() } }] });
    Expect(Next.Alert,sent,unknown,10);
    Expect(Next.Alert,sent with { Overdue=true },ready);
    Expect(Next.Reclaim,done,ready with { Resources=[disk] });
    Expect(Next.Alert,sent,ready with { Resources=[disk with { Kind=ResourceKind.Unknown }] });
    Expect(Next.Alert,sent,ready with { Resources=[disk with { Owner=null }] });
    Expect(Next.Closed,done,gone);
}
var run = Guid.NewGuid();
var filter = new DebugOutput(run,12,0,200);
Check(filter.Allowed(run,4,4,12),"interactive");
Check(!filter.Allowed(run,0,0,12),"service");
Check(!filter.Allowed(run,4,5,12),"other desktop");
Check(!filter.Allowed(run,4,4,13),"other process");
Check(!filter.Allowed(Guid.NewGuid(),4,4,12),"other run");
Check(!(filter with { Limit=201 }).Allowed(run,4,4,12),"limit");
Check(Diagnostics.Name=="get_debug_output" &&
    Diagnostics.RelativePath(filter,run,4,4,12)=="api/desktop/diag/debug-output?pid=12&sinceUnixMs=0&limit=200","route");
try
{
    Diagnostics.RelativePath(filter,run,4,5,12);
    throw new Exception("mismatched session forwarded");
}
catch (InvalidOperationException) { count++; }
TrialChecks.Run(Check);
await InventoryChecks.Run(Check);
Console.WriteLine($"PASS {count} offline checks");
