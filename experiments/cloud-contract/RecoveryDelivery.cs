using System.Net;
using System.Net.Http.Json;

namespace Demiglace.Cloud;

public sealed partial class FleetInventory
{
    readonly SemaphoreSlim deliveryGate=new(1);
    DateTimeOffset? reportedFirstEmpty,reportedObservation,invalidatedAt;
    (string Reason,string[] Remaining,DateTimeOffset Observed)? pendingInvalidation;

    public Task<bool> ReconcileAndReportAsync(CreationJournal journal,string inventoryToken,
        HttpClient monitor,int elapsedSeconds,CancellationToken token)=>
        ReconcileAndReportAsync(journal,inventoryToken,monitor,elapsedSeconds,false,token);

    public async Task<bool> ReconcileAndReportAsync(CreationJournal journal,string inventoryToken,
        HttpClient monitor,int elapsedSeconds,bool watchSilence,CancellationToken token)
    {
        if(monitor.BaseAddress?.Scheme!=Uri.UriSchemeHttps || elapsedSeconds<0)
            throw new ArgumentException("Invalid monitor configuration");

        await deliveryGate.WaitAsync(token);
        try
        {
            if(watchSilence && pendingInvalidation!=null)
            {
                using(journal.Lock())
                    if(journal.ReadLocked().Request!=trial)throw new InvalidDataException("Wrong trial");
                await InvalidateEmptyAsync(monitor,elapsedSeconds,token);
            }
            var result=await ReconcileAsync(journal,inventoryToken,token);
            var report=result.Closure(clock.GetUtcNow(),elapsedSeconds);
            if(!watchSilence)
            {
                if(report==null)return false;
                await PostRecoveryAsync(monitor,"recovery-alerts",report,token);
                return true;
            }

            var scan=result.Scan;
            if(scan.FirstEmpty is not {} first || scan.Observed is not {} observed)
            {
                if(reportedFirstEmpty!=null)
                {
                    var complete=scan.Inventory.CompleteInventory && scan.Inventory.CreationSettled;
                    string[] remaining=complete?scan.Inventory.Resources
                        .Select(resource=>resource.Kind==ResourceKind.Other?"Unknown":resource.Kind.ToString())
                        .Distinct().ToArray():[];
                    var present=remaining.Any(kind=>kind!="Unknown");
                    pendingInvalidation=(present?"resources-present":"invalid-input",
                        present?remaining:["Unknown"],clock.GetUtcNow());
                    await InvalidateEmptyAsync(monitor,elapsedSeconds,token);
                }
                return false;
            }

            if(first<=invalidatedAt)
            {
                await ClearEmptyAsync(token);
                return false;
            }
            if(report!=null && reportedFirstEmpty==first)
            {
                try {await PostRecoveryAsync(monitor,"recovery-alerts",report,token);}
                catch(HttpRequestException e) when(e.StatusCode==HttpStatusCode.Conflict)
                {
                    pendingInvalidation=("invalid-input",["Unknown"],observed);
                    throw;
                }
                return true;
            }

            var stamp=reportedFirstEmpty==first?observed:first;
            if(stamp<=reportedObservation)return false;
            var key=plan.Key;
            // A lost progress acknowledgement can leave a first scan recorded on only one side.
            pendingInvalidation=("invalid-input",["Unknown"],stamp);
            await PostRecoveryAsync(monitor,"recovery-progress",new {
                attempt=key.Id,run=key.Run,region=key.Scope.Region,provider=RecoveryProvider,observed=stamp
            },token);
            reportedFirstEmpty=first;
            reportedObservation=stamp;
            pendingInvalidation=null;
            return false;
        }
        finally {deliveryGate.Release();}
    }

    string RecoveryProvider=>plan.Key.Scope.Provider==Provider.Azure?"azure":"gcp";

    async Task InvalidateEmptyAsync(HttpClient monitor,int elapsedSeconds,CancellationToken token)
    {
        var invalid=pendingInvalidation!.Value;
        var key=plan.Key;
        await PostRecoveryAsync(monitor,"recovery-alerts",new {
            attempt=key.Id,run=key.Run,region=key.Scope.Region,provider=RecoveryProvider,
            reason=invalid.Reason,remaining=invalid.Remaining,at=clock.GetUtcNow(),elapsedSeconds,
            observed=invalid.Observed
        },token);
        await ClearEmptyAsync(token);
        reportedFirstEmpty=null;
        reportedObservation=null;
        invalidatedAt=invalid.Observed;
        pendingInvalidation=null;
    }

    async Task ClearEmptyAsync(CancellationToken token)
    {
        await gate.WaitAsync(token);
        try {firstEmpty=null;firstTick=null;}
        finally {gate.Release();}
    }

    static async Task PostRecoveryAsync<T>(HttpClient monitor,string route,T report,CancellationToken token)
    {
        using var response=await monitor.PostAsJsonAsync("/api/projects/"+route,report,token);
        if(response.StatusCode!=HttpStatusCode.NoContent)
            throw new HttpRequestException("Recovery report not acknowledged",null,response.StatusCode);
    }
}
