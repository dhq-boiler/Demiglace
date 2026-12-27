using System.Net;
using System.Net.Http.Json;

namespace Demiglace.Cloud;

public sealed partial class FleetInventory
{
    public async Task<bool> ReconcileAndReportAsync(CreationJournal journal,string inventoryToken,
        HttpClient monitor,int elapsedSeconds,CancellationToken token)
    {
        if(monitor.BaseAddress?.Scheme!=Uri.UriSchemeHttps || elapsedSeconds<0)
            throw new ArgumentException("Invalid monitor configuration");
        var result=await ReconcileAsync(journal,inventoryToken,token);
        var report=result.Closure(clock.GetUtcNow(),elapsedSeconds);
        if(report==null)return false;
        using var response=await monitor.PostAsJsonAsync("/api/projects/recovery-alerts",report,token);
        if(response.StatusCode!=HttpStatusCode.NoContent)
            throw new HttpRequestException("Recovery report not acknowledged",null,response.StatusCode);
        return true;
    }
}
