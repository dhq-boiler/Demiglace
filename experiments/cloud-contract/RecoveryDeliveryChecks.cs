using Demiglace.Cloud;
using System.Net;
using System.Net.Http.Json;
using System.Text.Json;

static partial class InventoryChecks
{
    sealed class WatchedMonitor(Attempt key):HttpMessageHandler
    {
        internal readonly List<(string Reason,DateTimeOffset Observed)> Reports=[];
        internal DateTimeOffset? FirstEmpty;
        internal bool LoseProgress;
        internal bool LoseClosure;

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            var body=await request.Content!.ReadFromJsonAsync<JsonElement>(token);
            if(request.Method!=HttpMethod.Post ||
                body.GetProperty("attempt").GetGuid()!=key.Id ||
                body.GetProperty("run").GetGuid()!=key.Run ||
                body.GetProperty("region").GetString()!=key.Scope.Region ||
                body.GetProperty("provider").GetString()!=(key.Scope.Provider==Provider.Azure?"azure":"gcp"))
                throw new InvalidDataException("Wrong monitor identity");
            var observed=body.GetProperty("observed").GetDateTimeOffset();
            var route=request.RequestUri!.AbsolutePath;
            if(route=="/api/projects/recovery-progress")
            {
                FirstEmpty??=observed;
                Reports.Add(("progress",observed));
                if(LoseProgress)
                {
                    LoseProgress=false;
                    throw new HttpRequestException("Lost progress acknowledgement");
                }
                return new(HttpStatusCode.NoContent);
            }
            if(route!="/api/projects/recovery-alerts")throw new InvalidDataException("Wrong monitor route");
            var reason=body.GetProperty("reason").GetString()!;
            if(reason=="resources-present" && body.GetProperty("remaining").Deserialize<string[]>() is not ["Disk"])
                throw new InvalidDataException("Missing residual disk evidence");
            Reports.Add((reason,observed));
            if(reason=="closed")
            {
                if(body.GetProperty("firstEmpty").GetDateTimeOffset()!=FirstEmpty ||
                    !body.GetProperty("creationSettled").GetBoolean() ||
                    body.GetProperty("remaining").GetArrayLength()!=0)
                    return new(HttpStatusCode.Conflict);
                if(LoseClosure)
                {
                    LoseClosure=false;
                    throw new HttpRequestException("Lost closure acknowledgement");
                }
            }
            else if(observed>=FirstEmpty)FirstEmpty=null;
            return new(HttpStatusCode.NoContent);
        }
    }

    static async Task RecoveryDeliveryChecks(Action<bool,string> check)
    {
        foreach(var provider in new[]{Provider.Azure,Provider.Google})
        {
            var azure=provider==Provider.Azure;
            var clock=new Clock();
            var mock=new Mock();
            var key=new Attempt(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),
                new Scope(provider,TrialPolicy.TrialAlias,"region1","region1-a"));
            var plan=new Plan(key,"sku",Purchase.OnDemand,"windows","recipe","app","symbols","policy",
                Guid.NewGuid().ToString(),clock.GetUtcNow().AddMinutes(5),clock.GetUtcNow().AddMinutes(30));
            var account=azure?Guid.NewGuid().ToString():"dedicated-test";
            var request=new TrialRequest(plan,Payload.Binary,Payload.SanitizedLog,500,account);
            var group=$"/subscriptions/{account}/resourceGroups/dg-{key.Id:N}";
            var vm=group+$"/providers/Microsoft.Compute/virtualMachines/dg-{key.Id:N}";
            var zone=$"https://compute.googleapis.com/compute/v1/projects/{account}/zones/{key.Scope.Zone}";
            var operation=azure
                ?$"https://management.azure.com/subscriptions/{account}/providers/Microsoft.Compute/locations/{key.Scope.Region}/operations/{Guid.NewGuid()}?api-version=2025-04-01"
                :"operation-123";
            var root=Directory.CreateTempSubdirectory("dg-watch-");
            var witness=Directory.CreateTempSubdirectory("dg-watch-proof-");
            try
            {
                var journal=new CreationJournal(root.FullName,witness.FullName,request);
                check(journal.TryMarkDispatch(),"watched trial occupies its attempt");
                journal.RecordOperation(operation);
                using var fleet=new FleetInventory(request,azure?[vm]:[],mock,clock);
                using var handler=new WatchedMonitor(key);
                using var monitor=new HttpClient(handler){BaseAddress=new("https://control.invalid")};
                var operationSettled=false;
                void Operation(bool done)
                {
                    operationSettled=done;
                    if(azure)mock.Page(new {name=new Uri(operation).Segments[^1],status=done?"Succeeded":"InProgress"},
                        operation);
                    else mock.Page(new {
                        kind="compute#operation",operationType="insert",clientOperationId=key.Id,name=operation,
                        id="123",targetId="456",zone,selfLink=zone+"/operations/"+operation,
                        targetLink=zone+"/instances/dg-"+key.Id.ToString("N"),status=done?"DONE":"RUNNING"
                    },zone+"/operations/"+operation);
                }
                void Inventory(string state)
                {
                    if(state=="incomplete")
                    {
                        mock.Page(new{},status:HttpStatusCode.ServiceUnavailable);
                        return;
                    }
                    string name="disk";
                    if(azure)
                    {
                        const string type="Microsoft.Compute/disks";
                        object[] rows=state=="disk"?
                            [new {name,type,id=group+"/providers/"+type+"/"+name,location=key.Scope.Region}]:[];
                        mock.Page(new {value=rows},group+"/resources?");
                        if(operationSettled && state=="empty")MissingAzureVm(mock,vm);
                        return;
                    }
                    mock.Page(new {kind="compute#instanceAggregatedList",warning=new{code="NO_RESULTS_ON_PAGE"}},
                        "/aggregated/instances");
                    if(state=="disk")
                        mock.Page(new {kind="compute#diskAggregatedList",items=new Dictionary<string,object>{
                            ["zones/"+key.Scope.Zone]=new {disks=new[]{new {name,id="987",selfLink=zone+"/disks/"+name}}}
                        }},"/aggregated/disks");
                    else mock.Page(new {kind="compute#diskAggregatedList",warning=new{code="NO_RESULTS_ON_PAGE"}},
                        "/aggregated/disks");
                    mock.Page(new {kind="compute#addressAggregatedList",warning=new{code="NO_RESULTS_ON_PAGE"}},
                        "/aggregated/addresses");
                    mock.Page(new {kind="compute#snapshotList",items=Array.Empty<object>()},"/global/snapshots");
                }
                async Task Probe(string title,string state="empty",bool closed=false,Exception? failure=null,int advance=1)
                {
                    clock.Advance(advance);
                    Inventory(state);
                    try
                    {
                        var delivered=await fleet.ReconcileAndReportAsync(journal,"offline",monitor,100,true,default);
                        check(failure==null && delivered==closed,title);
                    }
                    catch(HttpRequestException e) when(failure is HttpRequestException expected)
                    {
                        check(e.StatusCode==expected.StatusCode,title);
                    }
                    check(mock.Pages.Count==0,"watched inventory responses consumed");
                }

                Operation(false);
                await Probe("pending operation sends no warning");
                check(handler.Reports.Count==0,"pending is not invalid inventory");
                Operation(true);
                await Probe("first complete empty is sent as progress");
                check(handler.FirstEmpty==clock.GetUtcNow(),"Web receives the local first empty timestamp");
                await Probe("remaining disk invalidates the pair","disk");
                check(handler.Reports[^1].Reason=="resources-present" && handler.FirstEmpty==null,"Web clears its first scan after disk");
                await Probe("empty after disk starts a new pair",advance:31);
                await Probe("incomplete inventory invalidates the pair","incomplete");
                check(handler.Reports[^1].Reason=="invalid-input" && handler.FirstEmpty==null,"Web clears first scan after incomplete inventory");

                handler.LoseProgress=true;
                await Probe("uncertain progress delivery is surfaced",failure:new HttpRequestException());
                await Probe("uncertain progress is invalidated before new observation",advance:31);
                check(handler.Reports[^2].Reason=="invalid-input" && handler.Reports[^1].Reason=="progress" &&
                    handler.FirstEmpty==clock.GetUtcNow(),"fresh pulse follows invalidation");
                handler.FirstEmpty=clock.GetUtcNow().AddSeconds(-1);
                await Probe("Web rejects conflicting first scan",failure:new HttpRequestException(null,null,HttpStatusCode.Conflict),
                    advance:30);
                await Probe("first fresh empty after conflict",advance:31);
                check(handler.FirstEmpty==clock.GetUtcNow(),"Web tracks the new first scan");
                await Probe("less than 30 seconds remains progress",advance:29);
                handler.LoseClosure=true;
                await Probe("uncertain closure acknowledgement is surfaced",failure:new HttpRequestException());
                var first=handler.FirstEmpty;
                await Probe("new complete scan retries closure after acknowledgement loss",closed:true);
                check(handler.FirstEmpty==first && handler.Reports[^1].Reason=="closed","closure acknowledgement loss preserves proof");
            }
            finally {root.Delete(true);witness.Delete(true);}
        }
        Console.WriteLine("PASS Azure and Google monitored recovery progress, invalidation, conflict and acknowledgement loss");
    }
}
