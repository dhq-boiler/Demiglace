using Demiglace.Cloud;
using System.Net;
using System.Net.Http.Headers;

static partial class InventoryChecks
{
    sealed class MonitorStub:HttpMessageHandler
    {
        public int Posts {get;private set;}
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken token)
        {
            var body=await req.Content!.ReadAsStringAsync(token);
            if(req.Method!=HttpMethod.Post || req.RequestUri?.AbsoluteUri!="https://control.invalid/api/projects/recovery-alerts" ||
                req.Headers.Authorization?.ToString()!="Bearer monitor-only" || body.Contains("offline") ||
                !body.Contains("\"creationSettled\":true") || !body.Contains("\"reason\":\"closed\""))
                throw new Exception("Unexpected monitor request");
            return new(++Posts switch
            {
                1=>HttpStatusCode.ServiceUnavailable,
                2=>HttpStatusCode.OK,
                3=>HttpStatusCode.NoContent,
                _=>throw new Exception("Unexpected retry")
            });
        }
    }

    static async Task CreationChecks(Provider provider,Action<bool,string> check)
    {
        var azure=provider==Provider.Azure;
        foreach(bool lost in new[]{true,false})
        {
            var folder=Directory.CreateTempSubdirectory("dg-dispatch-");
            var witness=Directory.CreateTempSubdirectory("dg-receipt-");
            try
            {
                var time=new Clock();
                var mock=new Mock();
                var scope=new Scope(provider,TrialPolicy.TrialAlias,"region1","region1-a");
                var key=new Attempt(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),scope);
                var plan=new Plan(key,"sku",Purchase.OnDemand,"image","recipe","app","symbols","policy",
                    "quote",time.GetUtcNow().AddMinutes(10),time.GetUtcNow().AddMinutes(30));
                var account=azure?Guid.NewGuid().ToString():"dedicated-test";
                var request=new TrialRequest(plan,Payload.Binary,Payload.SanitizedLog,500,account);
                var name="dg-"+key.Id.ToString("N");
                var group=$"/subscriptions/{account}/resourceGroups/{name}";
                var prefix="/compute/v1/projects/"+account+"/zones/"+scope.Zone;
                var target="https://www.googleapis.com"+prefix+"/instances/"+name;
                var vm=group+"/providers/Microsoft.Compute/virtualMachines/"+name;
                var disk=azure?group+"/providers/Microsoft.Compute/disks/root":prefix+"/disks/root";
                var labels=new {dg_project=key.Project.ToString("N"),dg_run=key.Run.ToString("N"),
                    dg_attempt=key.Id.ToString("N"),dg_expires="1800"};
                string[] ids=[vm,azure?disk:disk+"#123"];
                var opId=Guid.NewGuid().ToString();
                var op=azure?$"https://management.azure.com/subscriptions/{account}/providers/Microsoft.Compute/locations/region1/operations/{opId}?api-version=2025-04-01":"operation-123";
                var journal=new CreationJournal(folder.FullName,witness.FullName,request);
                var contenders=Enumerable.Range(0,4).Select(_=>Task.Run(()=>
                {
                    try {return new CreationJournal(folder.FullName,witness.FullName,request).TryMarkDispatch();}
                    catch(IOException){return false;}
                }));
                check((await Task.WhenAll(contenders)).Count(marked=>marked)==1,"one dispatch intent");
                var conflict=new CreationJournal(folder.FullName,witness.FullName,request with {Plan=plan with {Sku="changed"}});
                try {conflict.TryMarkDispatch();throw new Exception("changed dispatch accepted");}
                catch(InvalidDataException){check(true,"plan mismatch");}
                journal=new CreationJournal(folder.FullName,witness.FullName,request);
                check(!journal.TryMarkDispatch(),"no duplicate after lost response");
                using var fleet=new FleetInventory(request,ids,mock,time);

                void Inventory(bool diskPresent=false)
                {
                    if(azure)
                    {
                        object[] values=diskPresent?[new{id=disk,name="root",type="Microsoft.Compute/disks",
                            location=scope.Region,tags=labels}]:[];
                        mock.Page(new{value=values},group+"/resources?");
                        return;
                    }
                    mock.Page(new{kind="compute#instanceAggregatedList",warning=new{code="NO_RESULTS_ON_PAGE"}},"aggregated/instances");
                    if(diskPresent)
                    {
                        var item=new{id="123",name="root",selfLink="https://www.googleapis.com"+disk,labels};
                        mock.Page(new{kind="compute#diskAggregatedList",items=new Dictionary<string,object>{
                            ["zones/"+scope.Zone]=new{disks=new[]{item}}}},"aggregated/disks");
                    }
                    else mock.Page(new{kind="compute#diskAggregatedList",warning=new{code="NO_RESULTS_ON_PAGE"}},"aggregated/disks");
                    mock.Page(new{kind="compute#addressAggregatedList",warning=new{code="NO_RESULTS_ON_PAGE"}},"aggregated/addresses");
                    mock.Page(new{kind="compute#snapshotList",items=Array.Empty<object>()},"global/snapshots");
                }
                object Operation(string status,string link)=>new{kind="compute#operation",operationType="insert",
                    name=op,id="99",targetId="41",zone="https://www.googleapis.com"+prefix,
                    selfLink="https://www.googleapis.com"+prefix+"/operations/"+op,clientOperationId=key.Id,targetLink=link,status};
                async Task Expect(CreationState state,Next action,bool diskPresent=false,FleetInventory? reader=null)
                {
                    Inventory(diskPresent);
                    if(azure && !diskPresent && state is (CreationState.Succeeded or CreationState.Failed))
                        MissingAzureVm(mock,vm);
                    var result=await (reader??fleet).ReconcileAsync(journal,"offline",default);
                    var report=result.Closure(time.GetUtcNow(),100);
                    if(action==Next.Closed)
                    {
                        check(report is {CreationSettled:true,Remaining.Length:0,Reason:"closed"} &&
                            report.Attempt==key.Id && report.Run==key.Run && report.Region==scope.Region &&
                            report.Provider==(azure?"azure":"gcp") && report.Observed-report.FirstEmpty==TimeSpan.FromSeconds(30),
                            "fresh closure after two scans");
                        check(result.Closure(time.GetUtcNow().AddSeconds(30),130)==null,"expired closure");
                    }
                    else check(report==null,"no closure on uncertain or residual inventory");
                    check(result.Progress.State==state && result.Decision==action &&
                        result.Scan.Inventory.Resources.Count==(diskPresent?1:0) && mock.Pages.Count==0,
                        $"{provider} lost={lost} expected {state}/{action}, got {result.Progress.State}/{result.Decision} "+
                        $"scan={result.Scan.Status} resources={result.Scan.Inventory.Resources.Count} pages left={mock.Pages.Count}");
                }

                foreach(string bad in new[]{"https://example.invalid/operations/test",op+"?secret=untrusted","../x"})
                {
                    try {journal.RecordOperation(bad);throw new Exception("Invalid reference accepted");}
                    catch(InvalidOperationException){check(true,"operation scope");}
                }
                if(lost)
                {
                    if(azure)mock.Page(new{},vm,HttpStatusCode.NotFound);
                    else mock.Page(new{kind="compute#operationList",items=Array.Empty<object>()},prefix+"/operations");
                    await Expect(CreationState.Unknown,Next.Reconcile);
                    time.Advance(31);
                    if(!azure)
                    {
                        mock.Page(new{kind="compute#operationList",items=new[]{Operation("DONE",target)},
                            unreachables=new[]{"unavailable"}});
                        await Expect(CreationState.Unknown,Next.Reconcile);
                        mock.Page(new{kind="compute#operationList",items=new[]{Operation("DONE",target)},
                            warning=new{code="NO_RESULTS_ON_PAGE"}});
                        await Expect(CreationState.Unknown,Next.Reconcile);
                    }
                    if(azure)mock.Page(new{id=vm,location=scope.Region,tags=new{},properties=new{provisioningState="Succeeded"}});
                    else mock.Page(new{kind="compute#operationList",items=new[]{Operation("DONE",target),Operation("DONE",target)}});
                    await Expect(CreationState.Unknown,Next.Reconcile,true);
                    if(azure)mock.Page(new{id=vm,location=scope.Region,tags=labels,properties=new{provisioningState="Creating"}});
                    else mock.Page(new{kind="compute#operationList",items=new[]{Operation("RUNNING",target)}});
                    await Expect(CreationState.Pending,Next.Reconcile);
                    if(azure)mock.Page(new{id=vm,location=scope.Region,tags=labels,properties=new{provisioningState="Succeeded"}});
                    else
                    {
                        mock.Page(new{kind="compute#operationList",items=Array.Empty<object>(),nextPageToken="more+1"});
                        mock.Page(new{kind="compute#operationList",items=new[]{Operation("DONE",target)}},"pageToken=more%2B1");
                    }
                    await Expect(CreationState.Succeeded,Next.Reclaim,true);
                }
                else
                {
                    journal.RecordOperation(op,time.GetUtcNow().AddSeconds(20));
                    await Expect(CreationState.Unknown,Next.Reconcile);
                    time.Advance(20);
                    mock.Pages.Enqueue(uri=>{
                        if(azure?uri.AbsoluteUri!=op:!uri.AbsolutePath.EndsWith("/operations/"+op))
                            throw new Exception("Operation URL");
                        var reply=new HttpResponseMessage(HttpStatusCode.TooManyRequests);
                        reply.Headers.RetryAfter=new RetryConditionHeaderValue(TimeSpan.FromSeconds(15));
                        return reply;
                    });
                    await Expect(CreationState.Unknown,Next.Reconcile);
                    time.Advance(14);
                    await Expect(CreationState.Unknown,Next.Reconcile);
                    time.Advance(1);
                    if(azure)mock.Page(new{name="unrelated",status="Succeeded"});
                    else mock.Page(Operation("DONE",target+"-other"));
                    await Expect(CreationState.Unknown,Next.Reconcile);
                    if(azure)mock.Page(new{name=opId,status="Failed"});
                    else mock.Page(new{kind="compute#operation",operationType="insert",name=op,clientOperationId=key.Id,
                        id="99",zone="https://www.googleapis.com"+prefix,selfLink="https://www.googleapis.com"+prefix+"/operations/"+op,
                        targetLink=target,status="DONE",error=new{errors=new[]{new{code="CAPACITY"}}}});
                    await Expect(CreationState.Failed,Next.Reclaim,true);
                }
                var terminal=lost?CreationState.Succeeded:CreationState.Failed;
                await Expect(terminal,Next.Reconcile);
                time.Advance(31);
                journal=new CreationJournal(folder.FullName,witness.FullName,request);
                using var restarted=new FleetInventory(request,ids,mock,time);
                await Expect(terminal,Next.Reconcile,reader:restarted);
                time.Advance(30);
                await Expect(terminal,Next.Closed,reader:restarted);
                var receiver=new MonitorStub();
                using var monitor=new HttpClient(receiver){BaseAddress=new Uri("https://control.invalid")};
                monitor.DefaultRequestHeaders.Authorization=new("Bearer","monitor-only");
                async Task<bool> Deliver(bool disk=false)
                {
                    Inventory(disk);
                    if(azure && !disk)MissingAzureVm(mock,vm);
                    return await restarted.ReconcileAndReportAsync(journal,"offline",monitor,100,default);
                }
                foreach(var status in new[]{HttpStatusCode.ServiceUnavailable,HttpStatusCode.OK})
                {
                    try {await Deliver();throw new Exception("Invalid acknowledgement accepted");}
                    catch(HttpRequestException error) when(error.StatusCode==status){check(true,"explicit acknowledgement required");}
                }
                check(!await Deliver(true) && receiver.Posts==2,"residual disk prevents stale redelivery");
                check(!await Deliver() && receiver.Posts==2,"repeat scan after failed delivery");
                time.Advance(30);
                check(await Deliver() && receiver.Posts==3 && mock.Pages.Count==0,"fresh scans allow acknowledged delivery");
                check(!journal.TryMarkDispatch(),"closed dispatch not reusable");
                var path=folder.GetFiles("*.json").Single().FullName;
                var nextPlan=plan with {Key=key with {Id=Guid.NewGuid()}};
                var nextRequest=request with {Plan=nextPlan};
                var next=new CreationJournal(folder.FullName,witness.FullName,nextRequest);
                check(next.TryMarkDispatch(),"separate attempt");
                using var uncertain=new FleetInventory(nextRequest,[],mock,time);
                time.Advance(1801);
                mock.Page(new{},status:HttpStatusCode.NotFound);
                if(azure)mock.Page(new{value=Array.Empty<object>()},$"/resourceGroups/dg-{nextPlan.Key.Id:N}/resources?");
                else Inventory();
                var overdue=await uncertain.ReconcileAsync(next,"offline",default);
                check(overdue.Decision==Next.Alert && !overdue.Scan.Inventory.CreationSettled &&
                    overdue.Scan.Inventory.CompleteInventory && mock.Pages.Count==0,"lost operation after deadline");
                check(!File.ReadAllText(path).Contains("offline"),"no credentials persisted");
                File.WriteAllText(path,"{");
                try {journal.TryMarkDispatch();throw new Exception("corrupt journal reused");}
                catch(InvalidDataException){check(true,"corrupt dispatch");}
            }
            finally
            {
                foreach(var file in folder.GetFiles())file.Delete();
                folder.Delete();
                foreach(var file in witness.GetFiles())file.Delete();
                witness.Delete();
            }
        }
        Console.WriteLine($"PASS {provider} operation identity, lost response, retry timing, restart and residual disk");
    }
}
