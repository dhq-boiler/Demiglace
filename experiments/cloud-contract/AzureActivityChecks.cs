using Demiglace.Cloud;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;

static partial class InventoryChecks
{
    static JsonObject AzureEvent(Attempt key,string account,string vm,Guid operation,Guid correlation,
        DateTimeOffset at,string? outcome=null)=>JsonSerializer.SerializeToNode(new{
        subscriptionId=account,resourceId=vm,operationId=operation,correlationId=correlation,
        eventDataId=Guid.NewGuid(),eventTimestamp=at.UtcDateTime,
        operationName=new{value="Microsoft.Compute/virtualMachines/write"},
        httpRequest=new{method="PUT",clientRequestId=key.Id,clientIpAddress="private-address"},
        eventName=new{value=outcome==null?"BeginRequest":"EndRequest"},
        status=new{value=outcome??"Started"}
    })!.AsObject();

    static async Task AzureHistoryChecks(Action<bool,string> check)
    {
        foreach(var outcome in new[]{CreationState.Failed,CreationState.Succeeded,CreationState.Canceled})
        {
            var clock=new Clock();
            var scope=new Scope(Provider.Azure,TrialPolicy.TrialAlias,"test","test-a");
            var key=new Attempt(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),scope);
            var quote=Guid.NewGuid();
            var refresh=Guid.NewGuid();
            var now=clock.GetUtcNow();
            var plan=new Plan(key,"vm",Purchase.OnDemand,"windows","recipe","app","symbols","policy",
                quote.ToString(),now.AddMinutes(5),now.AddMinutes(30));
            var account=Guid.NewGuid().ToString();
            var request=new TrialRequest(plan,Payload.Binary,Payload.SanitizedLog,500,account);
            var group=$"/subscriptions/{account}/resourceGroups/dg-{key.Id:N}";
            var vm=group+$"/providers/Microsoft.Compute/virtualMachines/dg-{key.Id:N}";
            var disk=group+"/providers/Microsoft.Compute/disks/os";
            var op=Guid.NewGuid();
            var corr=Guid.NewGuid();
            var begin=AzureEvent(key,account,vm,op,corr,now.AddSeconds(1));
            var end=AzureEvent(key,account,vm,op,corr,now.AddSeconds(2),outcome.ToString());
            var endpoint=$"https://management.azure.com/subscriptions/{account}/providers/Microsoft.Insights/eventtypes/management/values";
            var cursor=endpoint.ToLowerInvariant()+"?$skiptoken=more%2Bpage";
            var main=Directory.CreateTempSubdirectory("dg-activity-");
            var witness=Directory.CreateTempSubdirectory("dg-activity-proof-");
            try
            {
                var mock=new Mock();
                using var fleet=new FleetInventory(request,[vm,disk],mock,clock);
                CreationJournal Journal()=>new(main.FullName,witness.FullName,request);
                var journal=Journal();
                var handler=new Rehearsal(key,quote,refresh,"monitored");
                using var control=new HttpClient(handler){BaseAddress=new("https://offline.invalid")};
                check(await journal.TryDispatchRehearsalAsync(control,refresh,default),"accepted rehearsal");
                void Missing()=>MissingAzureVm(mock,vm);
                async Task<RecoveryResult> Probe(FleetInventory observer,CreationState expected,Next decision,string name,
                    bool remaining=false,Action? observeVm=null)
                {
                    object[] value=remaining?[new{id=disk,name="os",location="test",type="Microsoft.Compute/disks",
                        tags=new{dg_project=key.Project.ToString("N"),dg_attempt=key.Id.ToString("N"),
                            dg_run=key.Run.ToString("N"),dg_expires="1800"}}]:[];
                    mock.Page(new{value},group+"/resources?");
                    if(!remaining && expected==outcome)(observeVm??Missing)();
                    var result=await observer.ReconcileAsync(Journal(),"offline",default);
                    check(result.Progress.State==expected && result.Decision==decision && mock.Pages.Count==0 &&
                        (result.Closure(clock.GetUtcNow(),100)!=null)==(decision==Next.Closed) &&
                        (result.Progress.Activity!=null)==result.Scan.Inventory.CreationSettled,name);
                    return result;
                }
                Missing();
                await Probe(fleet,CreationState.Unknown,Next.Reconcile,"no history before monitored transfer");
                var packet=journal.RecoverLookupHandoff(refresh);
                var pin=Convert.ToHexString(SHA256.HashData(packet));
                clock.Advance(4);
                if(outcome==CreationState.Failed)
                {
                    async Task Unknown(string name,params object[] value)
                    {
                        Missing();
                        mock.Page(new{value},endpoint+"?");
                        await Probe(fleet,CreationState.Unknown,Next.Reconcile,name);
                    }
                    using(var unassigned=new FleetInventory(request,[],mock,clock))
                    {
                        Missing();
                        await Probe(unassigned,CreationState.Unknown,Next.Reconcile,"outside assigned VM list");
                    }
                    await Unknown("no operation");
                    await Unknown("end only",end);
                    await Unknown("duplicate terminal event",begin,end,end);
                    await Unknown("repeated initial event",begin,end,begin);
                    await Unknown("another write to the same VM",begin,end,
                        AzureEvent(key with {Id=Guid.NewGuid()},account,vm,Guid.NewGuid(),Guid.NewGuid(),now));
                    foreach(var (name,mutate) in new (string,Action<JsonObject>)[]{
                        ("wrong subscription",e=>e["subscriptionId"]=Guid.NewGuid()),
                        ("wrong VM",e=>e["resourceId"]=vm+"2"),
                        ("unrelated operation",e=>e["operationName"]!["value"]="anything/write"),
                        ("wrong verb",e=>e["httpRequest"]!["method"]="PATCH"),
                        ("wrong request",e=>e["httpRequest"]!["clientRequestId"]=Guid.NewGuid()),
                        ("missing request",e=>e.Remove("httpRequest")),
                        ("wrong operation ID",e=>e["operationId"]=Guid.NewGuid()),
                        ("wrong correlation ID",e=>e["correlationId"]=Guid.NewGuid()),
                        ("reused event",e=>e["eventDataId"]=begin["eventDataId"]!.DeepClone()),
                        ("unsettled",e=>e["status"]!["value"]="Accepted"),
                        ("ambiguous acceptance",e=>e["subStatus"]=new JsonObject{{"value","Accepted"}}),
                        ("before start",e=>e["eventTimestamp"]=now.UtcDateTime),
                        ("outside trial",e=>e["eventTimestamp"]=now.AddSeconds(-1).UtcDateTime),
                        ("future",e=>e["eventTimestamp"]=now.AddSeconds(6).UtcDateTime),
                        ("unknown time zone",e=>e["eventTimestamp"]="1970-01-01T00:00:02")
                    })
                    {
                        var changed=end.DeepClone().AsObject();
                        mutate(changed);
                        await Unknown(name,begin,changed);
                    }
                    foreach(var nextLink in new[]{"https://example.invalid/?$skiptoken=x",
                        endpoint+"/extra?$skiptoken=x",cursor+"&$filter=other",cursor+"#$skiptoken=x",
                        cursor+"&$skiptoken=repeat",endpoint+"?skiptoken=x",endpoint+"?$skiptoken=%zz"})
                    {
                        Missing();
                        mock.Page(new{value=new[]{begin,end},nextLink},endpoint+"?");
                        await Probe(fleet,CreationState.Unknown,Next.Reconcile,"invalid continuation");
                    }
                    Missing();
                    mock.Page(new{value=new[]{begin,end},nextLink=cursor},endpoint+"?");
                    mock.Page(new{value=Array.Empty<object>(),nextLink=cursor},cursor);
                    await Probe(fleet,CreationState.Unknown,Next.Reconcile,"cyclic continuation");
                    Missing();
                    mock.Page(new{value=new[]{begin,end},nextLink=cursor});
                    mock.Page(new{},cursor,HttpStatusCode.Forbidden);
                    await Probe(fleet,CreationState.Unknown,Next.Reconcile,"incomplete second page");
                    Missing();
                    mock.Page(new{value=new[]{begin,end},nextLink=cursor});
                    mock.Page(new{value=new[]{begin}},cursor);
                    await Probe(fleet,CreationState.Unknown,Next.Reconcile,"duplicate on later page");
                    mock.Page(new{error=new{code="ResourceGroupNotFound"}},vm+"?",HttpStatusCode.NotFound);
                    await Probe(fleet,CreationState.Unknown,Next.Reconcile,"missing resource group");
                    mock.Page(new{},vm+"?",HttpStatusCode.Forbidden);
                    await Probe(fleet,CreationState.Unknown,Next.Reconcile,"VM access denied");
                    Missing();
                    mock.Page(new{error=new{code="Partial"},value=new[]{begin,end}},endpoint+"?");
                    await Probe(fleet,CreationState.Unknown,Next.Reconcile,"provider error despite event pair");
                    Missing();
                    mock.Pages.Enqueue(_=>new(HttpStatusCode.OK){
                        Content=new StringContent("{\"value\":[],\"value\":"+JsonSerializer.Serialize(new[]{begin,end})+"}")});
                    await Probe(fleet,CreationState.Unknown,Next.Reconcile,"duplicate property");
                    Missing();
                    mock.Pages.Enqueue(_=>new(HttpStatusCode.TooManyRequests){
                        Headers={RetryAfter=new RetryConditionHeaderValue(TimeSpan.FromSeconds(31))}});
                    var delayed=await Probe(fleet,CreationState.Unknown,Next.Reconcile,"throttle");
                    check(delayed.Progress.NotBefore==now.AddSeconds(35),"retry time persisted");
                    clock.Advance(30);
                    await Probe(fleet,CreationState.Unknown,Next.Reconcile,"respect wait after restart");
                    clock.Advance(1);
                }
                Missing();
                mock.Page(new{value=new[]{begin}},endpoint+"?");
                await Probe(fleet,CreationState.Pending,Next.Reconcile,"start is not completion");
                clock.Advance(1801);
                Missing();
                mock.Page(new{value=Array.Empty<object>()},endpoint+"?");
                await Probe(fleet,CreationState.Unknown,Next.Alert,"overdue with no evidence");
                Missing();
                mock.Pages.Enqueue(uri=>{
                    var query=Uri.UnescapeDataString(uri.Query);
                    check(uri.GetLeftPart(UriPartial.Path)==endpoint &&
                        query.Contains("eventTimestamp ge '1970-01-01T00:00:00.0000000Z'") &&
                        query.Contains("eventTimestamp le '") && query.Contains("resourceUri eq '"+vm+"'") &&
                        query.Contains("$select=") && !query.Contains("claims"),"bound activity query");
                    return new(HttpStatusCode.OK){Content=JsonContent.Create(new{value=new[]{end},nextLink=cursor})};
                });
                mock.Page(new{value=new[]{begin}},cursor);
                var result=await Probe(fleet,outcome,Next.Reclaim,"residual disk requires collection",true);
                check(result.Progress.Activity is {} evidence && evidence.Operation==op && evidence.Correlation==corr &&
                    evidence.ClientRequest==key.Id && evidence.Outcome==outcome,"terminal evidence bound");
                var text=File.ReadAllText(main.GetFiles("*.json").Single().FullName);
                check(!text.Contains("private-address") && !text.Contains("offline"),"no raw events or credential");
                var replay=JsonNode.Parse(packet)!.AsObject();
                replay["activity"]=JsonNode.Parse(text)!["activity"]!.DeepClone();
                var injected=JsonSerializer.SerializeToUtf8Bytes(replay);
                try
                {
                    journal.ImportLookupHandoff(injected,Convert.ToHexString(SHA256.HashData(injected)),refresh);
                    throw new Exception("Receipt carried precomputed confirmation");
                }
                catch(InvalidDataException){check(true,"proof rejected in imported receipt");}
                journal.ImportLookupHandoff(packet,pin,refresh);
                await Probe(fleet,outcome,Next.Alert,"one empty inventory is insufficient");
                if(outcome==CreationState.Failed)
                {
                    var vmResponse=new{id=vm,location=scope.Region,properties=new{provisioningState="Succeeded"}};
                    object missingVm=new{error=new{code="ResourceNotFound"}};
                    foreach(var (status,body) in new (HttpStatusCode,object)[]{
                        (HttpStatusCode.OK,vmResponse),
                        (HttpStatusCode.Forbidden,missingVm),
                        (HttpStatusCode.TooManyRequests,missingVm),
                        (HttpStatusCode.NotFound,new{error=new{code="ResourceGroupNotFound"}})
                    })
                    {
                        clock.Advance(31);
                        var incomplete=await Probe(fleet,outcome,Next.Alert,"VM absence unconfirmed: "+status,
                            observeVm:()=>mock.Page(body,vm+"?api-version=2025-04-01",status));
                        check(!incomplete.Scan.Inventory.CompleteInventory && incomplete.Scan.FirstEmpty==null,
                            "VM lookup invalidates an empty list: "+status);
                        var recovered=await Probe(fleet,outcome,Next.Alert,"first empty scan after "+status);
                        check(recovered.Scan.FirstEmpty==clock.GetUtcNow(),"empty confirmation starts over: "+status);
                    }
                }
                using var restarted=new FleetInventory(request,[vm,disk],mock,clock);
                clock.Advance(31);
                await Probe(restarted,outcome,Next.Alert,"restart requires two new observations");
                clock.Advance(30);
                await Probe(restarted,outcome,Next.Closed,"verified absence after settled operation");
                check(!journal.TryMarkDispatch() && handler.Calls==1,"no duplicate launch");
                using var held=journal.Lock();
                var original=journal.ReadLocked();
                var activity=original.Activity!;
                foreach(var invalid in new[]{
                    activity with {ClientRequest=Guid.NewGuid()}, activity with {Operation=Guid.Empty},
                    activity with {Outcome=CreationState.Pending}, activity with {EndEvent=activity.BeginEvent},
                    activity with {Started=now.AddSeconds(-1)}, activity with {Finished=now}})
                {
                    journal.WriteLocked(original with {Activity=invalid});
                    try {journal.ReadLocked();throw new Exception("Inconsistent saved proof");}
                    catch(InvalidDataException){check(true,"saved evidence mismatch");}
                }
            }
            finally
            {
                foreach(var dir in new[]{main,witness})
                {
                    foreach(var file in dir.GetFiles())file.Delete();
                    dir.Delete();
                }
            }
        }
        Console.WriteLine("PASS Azure activity evidence, partial results, deadline alert, residual disk and restart");
    }
}
