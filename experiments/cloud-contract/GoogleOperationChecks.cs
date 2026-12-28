using Demiglace.Cloud;
using System.Net;

static partial class InventoryChecks
{
    static async Task GoogleOperationChecks(Action<bool,string> check)
    {
        const string project="test-project",zone="region1-a",name="operation-123";
        const string prefix="/compute/v1/projects/"+project+"/zones/"+zone;
        const string zoneUrl="https://www.googleapis.com"+prefix;
        const string operations="/operations";
        const string serial="18446744073709551615";
        var key=new Attempt(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),
            new Scope(Provider.Google,TrialPolicy.TrialAlias,"region1",zone));
        var vm=$"dg-{key.Id:N}";
        var vmPath=prefix+"/instances/"+vm;
        var plan=new Plan(key,"sku",Purchase.OnDemand,"windows","recipe","app","symbols","policy",
            Guid.NewGuid().ToString(),DateTimeOffset.UnixEpoch.AddMinutes(1),DateTimeOffset.UnixEpoch.AddMinutes(30));
        var request=new TrialRequest(plan,Payload.Binary,Payload.SanitizedLog,500,project);
        var labels=new {dg_project=key.Project.ToString("N"),dg_attempt=key.Id.ToString("N"),
            dg_run=key.Run.ToString("N"),dg_expires="1800"};

        Dictionary<string,object> Operation(string status="DONE")=>new() {
            ["kind"]="compute#operation",["operationType"]="insert",["clientOperationId"]=key.Id,
            ["targetLink"]="https://compute.googleapis.com"+vmPath,["zone"]=zoneUrl,["name"]=name,
            ["selfLink"]=zoneUrl+operations+"/"+name,["id"]="42",["targetId"]=serial,["status"]=status
        };
        foreach(bool lookup in new[]{true,false})
        {
            var mock=new Mock();
            var clock=new Clock();
            var root=Directory.CreateTempSubdirectory("dg-google-op-");
            var witness=Directory.CreateTempSubdirectory("dg-google-receipt-");
            try
            {
                CreationJournal Journal()=>new(root.FullName,witness.FullName,request);
                var journal=Journal();
                check(journal.TryMarkDispatch(),"G1 dispatch");
                if(!lookup)journal.RecordOperation(name);
                FleetInventory Observer()=>new(request,[vmPath+"#"+serial,vmPath+"#8",prefix+"/disks/root#9"],mock,clock);
                using var observer=Observer();
                void Reply(object row)
                {
                    if(lookup)mock.Page(new{kind="compute#operationList",items=new[]{row}},prefix+operations);
                    else mock.Page(row,prefix+operations+"/"+name);
                }
                async Task Probe(string test,CreationState expected=CreationState.Unknown,Next decision=Next.Reconcile,
                    string? instance=null,bool disk=false,FleetInventory? reader=null)
                {
                    void Collection(string singular,string plural,object? item)
                    {
                        var kind="compute#"+singular+"AggregatedList";
                        if(item==null)mock.Page(new{kind,warning=new{code="NO_RESULTS_ON_PAGE"}},"aggregated/"+plural);
                        else mock.Page(new{kind,items=new Dictionary<string,object>{
                            ["zones/"+zone]=new Dictionary<string,object>{[plural]=new[]{item}}}},"aggregated/"+plural);
                    }
                    Collection("instance","instances",instance==null?null:new{id=instance,name=vm,
                        selfLink=zoneUrl+"/instances/"+vm,labels});
                    Collection("disk","disks",disk?new{id="9",name="root",selfLink=zoneUrl+"/disks/root",labels}:null);
                    Collection("address","addresses",null);
                    mock.Page(new{kind="compute#snapshotList",items=Array.Empty<object>()},"global/snapshots");
                    var result=await (reader??observer).ReconcileAsync(Journal(),"offline",default);
                    check(mock.Pages.Count==0 && result.Progress.State==expected && result.Decision==decision &&
                        (result.Closure(clock.GetUtcNow(),100)!=null)==(decision==Next.Closed),
                        $"{test} lookup={lookup} expected {expected}/{decision}, got {result.Progress.State}/{result.Decision}");
                }

                foreach(var (field,value) in new (string,object?)[]{
                    ("zone",zoneUrl+"-other"),("selfLink",zoneUrl+operations+"/different"),
                    ("zone",null),("selfLink",null),("id",null),("clientOperationId",null),
                    ("region",zoneUrl),("targetLink",zoneUrl+"/instances/other"),("clientOperationId",Guid.NewGuid()),
                    ("operationType","delete"),("name",null),("name","../unsafe"),("id","0"),("id","01"),
                    ("id","18446744073709551616"),("targetId",null),("targetId","0"),("targetId",42),
                    ("status","UNKNOWN"),("error",new{}),("error",new{errors=Array.Empty<object>()}),
                    ("error",new{errors=new[]{new{code=" "}}}),("httpErrorStatusCode",200),
                    ("httpErrorMessage","ambiguous failure")})
                {
                    var row=Operation();
                    if(value==null)row.Remove(field);else row[field]=value;
                    Reply(row);
                    await Probe("G1/G2 reject "+field);
                }
                var prematureError=Operation("RUNNING");
                prematureError["httpErrorStatusCode"]=503;
                Reply(prematureError);
                await Probe("G2 failure before completion");
                if(lookup)
                {
                    mock.Page(new{kind="compute#operationList",items=new[]{Operation()},nextPageToken="next"});
                    mock.Page(new{kind="compute#operationList",items=new[]{Operation()}},"pageToken=next");
                    await Probe("G1 duplicate on page two");
                    mock.Page(new{kind="compute#operationList",items=new[]{Operation()},nextPageToken="missing"});
                    mock.Page(new{},"pageToken=missing",HttpStatusCode.ServiceUnavailable);
                    await Probe("G1 interrupted after match");
                    mock.Page(new{kind="compute#operationList",items=new[]{Operation()},selfLink=zoneUrl+"-other/operations"});
                    await Probe("G1 mixed zone list");
                }

                var pending=Operation("PENDING");
                pending.Remove("targetId");
                Reply(pending);
                await Probe("G3 queued before target allocation",CreationState.Pending);
                Reply(Operation("RUNNING"));
                await Probe("G3 running pins target",CreationState.Pending);
                using var restarted=Observer();
                foreach(var field in new[]{"id","targetId","name"})
                {
                    var changed=Operation();
                    changed[field]=field=="name"?"operation-456":"8";
                    if(field=="name")changed["selfLink"]=zoneUrl+operations+"/operation-456";
                    Reply(changed);
                    await Probe("G3 switched "+field,reader:restarted);
                }
                check(!Journal().TryMarkDispatch(),"G3 no resubmission");
                using(var held=journal.Lock())
                {
                    var saved=journal.ReadLocked();
                    check(saved is {State:CreationState.Unknown,Google:{Name:name,Id:"42",TargetId:serial,Outcome:CreationState.Pending}},
                        "G3 interruption preserves pending identity");
                    var other=saved with {Google=saved.Google! with {Zone="region1-b"}};
                    journal.WriteLocked(other);
                    try {journal.ReadLocked();throw new Exception("Mismatched zone accepted");}
                    catch(InvalidDataException){check(true,"G3 foreign zone rejected even with matching witness");}
                    journal.WriteLocked(saved);
                }
                if(lookup)
                {
                    try {journal.RecordOperation("late-id");throw new Exception("G3 late reply rebound operation");}
                    catch(InvalidOperationException){check(true,"G3 late reply cannot replace observation");}
                }
                Reply(Operation());
                await Probe("G4 retained disk",CreationState.Succeeded,Next.Reclaim,disk:true,reader:restarted);
                await Probe("G4 different generation",CreationState.Succeeded,Next.Alert,instance:"8",reader:restarted);
                await Probe("G4 exact generation",CreationState.Succeeded,Next.Reclaim,instance:serial,reader:restarted);
                await Probe("G5 first empty",CreationState.Succeeded,reader:restarted);
                clock.Advance(29);
                await Probe("G5 too soon",CreationState.Succeeded,reader:restarted);
                clock.Advance(1);
                using var final=Observer();
                await Probe("G5 restart resets empty interval",CreationState.Succeeded,reader:final);
                clock.Advance(30);
                await Probe("G5 two confirmed scans",CreationState.Succeeded,Next.Closed,reader:final);
                using(var held=journal.Lock())
                {
                    var saved=journal.ReadLocked();
                    check(saved.Google is {Outcome:CreationState.Succeeded,TargetId:serial},"G5 persisted operation");
                    journal.WriteLocked(saved with {Google=null});
                }
                using var legacy=Observer();
                mock.Page(new{},prefix+operations,HttpStatusCode.NotFound);
                await Probe("G5 old journal without proof cannot confirm absence",reader:legacy);
                var failure=Operation();
                failure.Remove("targetId");
                failure["httpErrorStatusCode"]=409;
                failure["httpErrorMessage"]="CONFLICT";
                Reply(failure);
                await Probe("G2 failure without allocation",CreationState.Failed,Next.Alert,instance:serial,reader:legacy);
                await Probe("G5 failed creation still requires two scans",CreationState.Failed,reader:legacy);
                clock.Advance(30);
                await Probe("G5 confirmed failed creation",CreationState.Failed,Next.Closed,reader:legacy);
            }
            finally {root.Delete(true);witness.Delete(true);}
        }
        Console.WriteLine("PASS G1-G5 Google zone operation scope, terminal evidence, restart, target generation and closure");
    }
}
