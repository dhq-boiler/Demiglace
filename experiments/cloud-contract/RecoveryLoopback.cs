using Demiglace.Cloud;
using System.Diagnostics;

static partial class InventoryChecks
{
    internal static async Task VerifyDelivery(TrialRequest request,CreationJournal journal,string reference,HttpClient monitor)
    {
        var key=request.Plan.Key;
        var azure=key.Scope.Provider==Provider.Azure;
        var mock=new Mock();
        var op=azure?new Uri(reference).Segments[^1]:reference;
        var group=$"/subscriptions/{request.AccountId}/resourceGroups/dg-{key.Id:N}";
        var zone=$"/compute/v1/projects/{request.AccountId}/zones/{key.Scope.Zone}";
        using var fleet=new FleetInventory(request,[],mock,TimeProvider.System);
        using var limit=new CancellationTokenSource(TimeSpan.FromSeconds(52));
        var elapsed=Stopwatch.StartNew();
        async Task Probe(bool expected)
        {
            if(azure)mock.Page(new{value=Array.Empty<object>()},group+"/resources?");
            else
            {
                foreach(var kind in new[]{"instance","disk","address"})
                    mock.Page(new{kind="compute#"+kind+"AggregatedList",warning=new{code="NO_RESULTS_ON_PAGE"}});
                mock.Page(new{kind="compute#snapshotList",items=Array.Empty<object>()},"global/snapshots");
            }
            bool sent=await fleet.ReconcileAndReportAsync(journal,"offline",monitor,
                (int)elapsed.Elapsed.TotalSeconds,limit.Token);
            if(sent!=expected || mock.Pages.Count!=0)throw new InvalidOperationException("Unexpected delivery");
        }
        void Operation(bool done)
        {
            if(azure)mock.Page(new{name=op,status=done?"Succeeded":"InProgress"},reference);
            else mock.Page(new{kind="compute#operation",operationType="insert",name=op,clientOperationId=key.Id,
                targetLink="https://www.googleapis.com"+zone+"/instances/dg-"+key.Id.ToString("N"),
                status=done?"DONE":"RUNNING"},zone+"/operations/"+op);
        }
        Operation(false);
        await Probe(false);
        Operation(true);
        await Probe(false);
        await Probe(false);
        await Task.Delay(TimeSpan.FromSeconds(30.2),limit.Token);
        await Probe(true);
    }
}
