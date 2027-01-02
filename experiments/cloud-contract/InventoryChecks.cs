using Demiglace.Cloud;
using System.Net;
using System.Text;
using System.Text.Json;

static partial class InventoryChecks
{
    sealed class Clock:TimeProvider
    {
        long seconds;
        public override long TimestampFrequency=>1;
        public override long GetTimestamp()=>seconds;
        public override DateTimeOffset GetUtcNow()=>DateTimeOffset.UnixEpoch.AddSeconds(seconds);
        public void Advance(int by)=>seconds+=by;
    }
    sealed class Mock:HttpMessageHandler
    {
        public readonly Queue<Func<Uri,HttpResponseMessage>> Pages=new();
        public void Page(object body,string? contains=null,HttpStatusCode status=HttpStatusCode.OK)
        {
            var json=JsonSerializer.Serialize(body);
            Pages.Enqueue(uri=>{
                if(contains!=null && !uri.AbsoluteUri.Contains(contains))throw new Exception("Wrong request "+uri);
                if(uri.AbsolutePath.Contains("/aggregated/") && !uri.Query.Contains("includeAllScopes=true"))
                    throw new Exception("Scope coverage not requested");
                return new(status){Content=new StringContent(json,Encoding.UTF8,"application/json")};
            });
        }
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken token)
        {
            if(req.Method!=HttpMethod.Get || req.Headers.Authorization?.ToString()!="Bearer offline" ||
                Pages.Count==0)throw new Exception("Unexpected request");
            return Task.FromResult(Pages.Dequeue()(req.RequestUri!));
        }
    }

    static void MissingAzureVm(Mock mock,string vm)=>
        mock.Page(new{error=new{code="ResourceNotFound"}},vm+"?api-version=2025-04-01",HttpStatusCode.NotFound);

    public static async Task Run(Action<bool,string> check)
    {
        AzureReclamationChecks(check);
        await AzureContinuationChecks(check);
        await AzureNetworkChecks(check);
        await AzureHistoryChecks(check);
        await GoogleOperationChecks(check);
        await RecoveryDeliveryChecks(check);
        foreach(var provider in new[]{Provider.Azure,Provider.Google})
        {
            await CreationChecks(provider,check);
            await DispatchLoss(provider,check);
        }
        foreach(var provider in new[]{Provider.Azure,Provider.Google})
        {
            bool azure=provider==Provider.Azure;
            var clock=new Clock();
            var mock=new Mock();
            var scope=new Scope(provider,TrialPolicy.TrialAlias,"region1","region1-a");
            var key=new Attempt(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),scope);
            var plan=new Plan(key,"sku",Purchase.OnDemand,"image","recipe","app","symbols","policy",
                "quote",clock.GetUtcNow().AddMinutes(10),clock.GetUtcNow().AddMinutes(30));
            var account=azure?Guid.NewGuid().ToString():"dedicated-test";
            var request=new TrialRequest(plan,Payload.Binary,Payload.SanitizedLog,500,account);
            var labels=new Dictionary<string,string>{
                ["dg_project"]=key.Project.ToString("N"),["dg_run"]=key.Run.ToString("N"),
                ["dg_attempt"]=key.Id.ToString("N"),["dg_expires"]="1800"};
            var group=$"/subscriptions/{account}/resourceGroups/dg-{key.Id:N}";
            var arm="https://management.azure.com"+group+"/resources?api-version=2021-04-01";
            var vmName=$"dg-{key.Id:N}";
            var prefix="/compute/v1/projects/"+account+"/";
            var kinds=new[]{ResourceKind.Vm,ResourceKind.Disk,ResourceKind.Address,ResourceKind.Snapshot,ResourceKind.NetworkInterface};
            string[] types=["Microsoft.Compute/virtualMachines","Microsoft.Compute/disks",
                "Microsoft.Network/publicIPAddresses","Microsoft.Compute/snapshots","Microsoft.Network/networkInterfaces"];
            string[] collections=["instances","disks","addresses","snapshots"];
            string[] buckets=["zones/region1-a","regions/region1","regions/region1","global"];
            string PathFor(int i)=>azure?group+"/providers/"+types[i]+"/"+(i==0?vmName:"sample"):
                prefix+buckets[i]+"/"+collections[i]+"/sample";
            string Id(int i)=>PathFor(i)+(azure?"":"#123");
            var size=azure?5:4;
            var assigned=Enumerable.Range(0,size).Select(Id).ToArray();
            var vm=PathFor(0);
            using var fleet=new FleetInventory(request,assigned,mock,clock);

            object ResourceAt(int i,string serial="123")=>azure
                ?new{id=PathFor(i),name=i==0?vmName:"sample",location="region1",type=types[i],tags=labels}
                :new{id=serial,name="sample",selfLink="https://www.googleapis.com"+PathFor(i),labels};
            string[] responseKinds=["compute#instanceAggregatedList","compute#diskAggregatedList",
                "compute#addressAggregatedList","compute#snapshotList"];
            string Kind(int i)=>responseKinds[i];
            void GooglePage(int i,object[] rows,string? next=null,string? query=null)
            {
                object items=i==3?rows:new Dictionary<string,object>{
                    [buckets[i]]=rows.Length==0?new{warning=new{code="NO_RESULTS_ON_PAGE"}}:
                    new Dictionary<string,object>{[collections[i]]=rows}};
                var page=new Dictionary<string,object>{{"kind",Kind(i)},{"items",items}};
                if(next!=null)page.Add("nextPageToken",next);
                mock.Page(page,query??(prefix+(i==3?"global/":"aggregated/")+collections[i]+"?"));
            }
            void Inventory(params int[] resources)
            {
                if(azure)mock.Page(new{value=resources.Select(i=>ResourceAt(i)).ToArray()},arm);
                else for(int i=0;i<4;i++)GooglePage(i,resources.Contains(i)?[ResourceAt(i)]:[]);
            }
            async Task<Observation> Expect(string status,Next next,bool settled=true)
            {
                if(azure && status is ("confirming" or "absent"))MissingAzureVm(mock,vm);
                var result=await fleet.InspectAsync("offline",settled,default);
                var state=new State(Dispatched:true,Authorized:true,Reclaiming:true);
                var action=Lifecycle.Decide(plan,state,result.Inventory,clock.GetUtcNow());
                check(result.Status==status && action==next && mock.Pages.Count==0,
                    $"{provider} {status} expected {next}, got {result.Status} {action}");
                return result.Inventory;
            }

            Inventory(Enumerable.Range(0,size).ToArray());
            var full=await Expect("remaining",Next.Reclaim);
            check(full.Resources.Select(r=>r.Kind).SequenceEqual(kinds.Take(size)),provider+" resources");
            Inventory();
            await Expect("creation",Next.Reconcile,false);
            Inventory();
            await Expect("confirming",Next.Reconcile);
            clock.Advance(29);
            Inventory();
            await Expect("confirming",Next.Reconcile);
            clock.Advance(1);
            if(azure)
            {
                mock.Page(new{value=Array.Empty<object>(),nextLink=arm+"&$skiptoken=next"},arm);
                mock.Page(new{value=new[]{ResourceAt(1)}},"$skiptoken=next");
            }
            else
            {
                GooglePage(0,[]);
                GooglePage(1,[],"next&more");
                GooglePage(1,[ResourceAt(1)],null,"pageToken=next%26more");
                GooglePage(2,[]);
                GooglePage(3,[]);
            }
            var disk=await Expect("remaining",Next.Reclaim);
            check(disk.Resources.Single().Kind==ResourceKind.Disk,provider+" late disk");
            Inventory();
            await Expect("confirming",Next.Reconcile);
            clock.Advance(30);
            mock.Page(new{},status:HttpStatusCode.Forbidden);
            await Expect("incomplete",Next.Reconcile);
            Inventory();
            await Expect("confirming",Next.Reconcile);
            clock.Advance(30);
            Inventory();
            await Expect("absent",Next.Closed);
            using(var restarted=new FleetInventory(request,assigned,mock,clock))
            {
                Inventory();
                if(azure)MissingAzureVm(mock,vm);
                var result=await restarted.InspectAsync("offline",true,default);
                check(result.Status=="confirming" && result.Inventory.Presence==Presence.Unknown &&
                    mock.Pages.Count==0,provider+" fresh after restart");
            }
            foreach(var name in labels.Keys.ToArray())
            {
                var original=labels[name];
                labels[name]="other";
                Inventory(2);
                labels[name]=original;
                await Expect("ownership",Next.Alert);
            }
            if(azure)
            {
                using(var unassigned=new FleetInventory(request,[],mock,clock))
                {
                    Inventory();
                    var result=await unassigned.InspectAsync("offline",true,default);
                    check(!result.Inventory.CompleteInventory && result.FirstEmpty==null && mock.Pages.Count==0,
                        "cannot confirm absence of an unassigned VM");
                }
                foreach(string link in new[]{arm,arm.Replace("management.azure.com","example.invalid")+"&$skiptoken=x",
                    arm.Replace(group,group+"-other")+"&$skiptoken=x",arm+"&$filter=hidden"})
                {
                    mock.Page(new{value=Array.Empty<object>(),nextLink=link});
                    await Expect("incomplete",Next.Reconcile);
                }
                mock.Page(new{value=new[]{ResourceAt(1)},nextLink=arm+"&$skiptoken=x"});
                mock.Pages.Enqueue(_=>throw new HttpRequestException());
                var partial=await Expect("incomplete",Next.Reconcile);
                check(!partial.CompleteInventory && partial.Resources.Count==1,"partial inventory retained");
            }
            else
            {
                mock.Page(new{kind=Kind(0),items=new{},unreachables=new[]{"zones/other"}});
                await Expect("incomplete",Next.Reconcile);
                mock.Page(new{kind=Kind(0),warning=new{code="PARTIAL_SUCCESS"}});
                await Expect("incomplete",Next.Reconcile);
                string api="https://compute.googleapis.com"+prefix;
                string listing=api+"aggregated/instances";
                foreach(string link in new[]{listing.Replace(account,"other-project"),
                    api+"aggregated/disks",listing.Replace("compute.googleapis.com","example.invalid"),
                    listing+"#wrong",listing+"?pageToken=token#wrong"})
                {
                    Inventory();
                    await Expect("confirming",Next.Reconcile);
                    clock.Advance(30);
                    GooglePage(0,[],"token");
                    mock.Page(new{kind=Kind(0),selfLink=link,warning=new{code="NO_RESULTS_ON_PAGE"}},"pageToken=token");
                    await Expect("incomplete",Next.Reconcile);
                    Inventory();
                    await Expect("confirming",Next.Reconcile);
                    Inventory(0);
                    await Expect("remaining",Next.Reclaim);
                }
                for(int i=0;i<4;i++)
                {
                    string path=(i==3?"global/":"aggregated/")+collections[i];
                    mock.Page(new{kind=Kind(i),selfLink=(i%2==0?api:api.Replace("compute.","www."))+path+
                        "?returnPartialSuccess=false",warning=new{code="NO_RESULTS_ON_PAGE"}},path);
                }
                await Expect("confirming",Next.Reconcile);
                clock.Advance(30);
                for(int i=0;i<3;i++)GooglePage(i,[]);
                mock.Page(new{kind=Kind(3),selfLink=api+"global/not-snapshots",items=Array.Empty<object>()});
                await Expect("incomplete",Next.Reconcile);
                Inventory();
                await Expect("confirming",Next.Reconcile);
                GooglePage(0,[],"loop");
                GooglePage(0,[],"loop");
                await Expect("incomplete",Next.Reconcile);
                GooglePage(0,[ResourceAt(0,"456")]);
                for(int i=1;i<4;i++)GooglePage(i,[]);
                await Expect("ownership",Next.Alert);
                GooglePage(0,[]);
                GooglePage(1,[ResourceAt(1)]);
                GooglePage(2,[]);
                mock.Page(new{},status:HttpStatusCode.ServiceUnavailable);
                await Expect("incomplete",Next.Reconcile);
            }
            if(azure)Inventory(1,1);
            else GooglePage(0,[ResourceAt(0),ResourceAt(0)]);
            await Expect("incomplete",Next.Reconcile);
            mock.Pages.Enqueue(_=>throw new TaskCanceledException());
            await Expect("incomplete",Next.Reconcile);
            mock.Page(new{});
            await Expect("incomplete",Next.Reconcile);
            mock.Page(new{},status:HttpStatusCode.Redirect);
            await Expect("incomplete",Next.Reconcile);
            clock.Advance(1800);
            mock.Page(new{},status:HttpStatusCode.TooManyRequests);
            await Expect("incomplete",Next.Alert);
            Console.WriteLine($"PASS {provider} offline inventory, ownership, partial responses and two-pass closure");
        }
    }
}
