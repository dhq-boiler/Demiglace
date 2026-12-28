using System.Text.Json;
using System.Text.RegularExpressions;

namespace Demiglace.Cloud;

public sealed partial class FleetInventory
{
    static string AzurePrefix(TrialRequest input)=>
        $"https://management.azure.com/subscriptions/{input.AccountId}/providers/Microsoft.Compute/locations/{input.Plan.Key.Scope.Region}/operations/";

    internal static bool AllowedOperation(TrialRequest input,string operation)
    {
        if(string.IsNullOrEmpty(operation) || operation.Length>1024)return false;
        return input.Plan.Key.Scope.Provider switch {
            Provider.Google=>Regex.IsMatch(operation,@"\A[a-z0-9][a-z0-9-]{0,255}\z"),
            Provider.Azure=>operation.StartsWith(AzurePrefix(input),StringComparison.OrdinalIgnoreCase) &&
                Regex.IsMatch(operation[AzurePrefix(input).Length..],
                    @"\A[0-9a-fA-F-]{36}\?api-version=[0-9]{4}-[0-9]{2}-[0-9]{2}\z") &&
                Guid.TryParseExact(operation[AzurePrefix(input).Length..].Split('?')[0],"D",out var id) && id!=Guid.Empty,
            _=>false
        };
    }

    public async Task<RecoveryResult> ReconcileAsync(CreationJournal journal,string bearer,CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        using var held=journal.Lock();
        var current=journal.ReadLocked();
        if(current.Request!=trial)throw new InvalidDataException("Wrong trial");
        if(!Settled(current.State) && !(current.NotBefore>clock.GetUtcNow()))
        {
            var next=current with {State=CreationState.Unknown,NotBefore=null};
            using var budget=CancellationTokenSource.CreateLinkedTokenSource(token);
            budget.CancelAfter(TimeSpan.FromSeconds(10));
            void Defer(DateTimeOffset at)=>next=next with {NotBefore=at};
            try
            {
                if(string.IsNullOrWhiteSpace(bearer))throw new InvalidDataException();
                var state=plan.Key.Scope.Provider==Provider.Azure
                    ?await AzureCreation(current,bearer,Defer,proof=>next=next with {Activity=proof},budget.Token)
                    :await GoogleCreation(current.Operation,bearer,Defer,budget.Token);
                next=next with {State=state};
            }
            catch(Exception e) when(e is HttpRequestException or IOException or InvalidDataException or
                OperationCanceledException or JsonException or FormatException or InvalidOperationException)
            {
                token.ThrowIfCancellationRequested();
            }
            if(current!=next)journal.WriteLocked(next);
            current=next;
        }
        var scan=await InspectAsync(bearer,Settled(current.State),token);
        // Reconciliation can only observe or drain an existing attempt. Never dispatch from a missing reply.
        var decision=Lifecycle.Decide(plan,new State(Dispatched:true,Reclaiming:true),scan.Inventory,clock.GetUtcNow());
        return new(current,scan,decision);
    }

    static bool Settled(CreationState state)=>state is CreationState.Succeeded or CreationState.Failed or CreationState.Canceled;

    async Task<CreationState> AzureCreation(CreationProgress current,string bearer,Action<DateTimeOffset> defer,
        Action<AzureActivity> record,CancellationToken token)
    {
        var operation=current.Operation;
        var name=$"dg-{plan.Key.Id:N}";
        string vmId=$"/subscriptions/{account}/resourceGroups/{name}/providers/Microsoft.Compute/virtualMachines/{name}";
        var uri=new Uri(operation??$"https://management.azure.com{vmId}?api-version=2025-04-01");
        using var doc=await ReadPage(uri,bearer,token,defer,current.LookupOnly && assigned.Contains(vmId));
        if(doc==null)return await AzureHistory(vmId,bearer,defer,record,token);
        var row=doc.RootElement;
        string status;
        if(operation==null)
        {
            if(!Field(row,"id").Equals(vmId,StringComparison.OrdinalIgnoreCase) ||
                !Field(row,"location").Equals(plan.Key.Scope.Region,StringComparison.OrdinalIgnoreCase) ||
                !row.TryGetProperty("properties",out var properties))return CreationState.Unknown;
            var verified=new List<Resource>();
            Add(verified,vmId,ResourceKind.Vm,row,"tags",true);
            if(verified.Single().Owner!=plan.Key)return CreationState.Unknown;
            status=Field(properties,"provisioningState");
        }
        else
        {
            if(row.TryGetProperty("name",out var nameField) &&
                !string.Equals(nameField.GetString(),uri.Segments[^1],StringComparison.OrdinalIgnoreCase))
                return CreationState.Unknown;
            status=Field(row,"status");
        }
        return status switch {
            "Succeeded" when !row.TryGetProperty("error",out _)=>CreationState.Succeeded,
            "Failed"=>CreationState.Failed,
            "Canceled"=>CreationState.Canceled,
            "Creating" or "Updating" or "InProgress" or "Running" or "Accepted"=>CreationState.Pending,
            _=>CreationState.Unknown
        };
    }

    async Task<CreationState> GoogleCreation(string? operation,string bearer,Action<DateTimeOffset> defer,CancellationToken token)
    {
        var zone=$"/compute/v1/projects/{account}/zones/{plan.Key.Scope.Zone}";
        var endpoint="https://compute.googleapis.com"+zone+"/operations";
        var target=$"{zone}/instances/dg-{plan.Key.Id:N}";
        bool Matches(JsonElement row)=>row.TryGetProperty("clientOperationId",out var id) &&
            Guid.TryParseExact(id.GetString(),"D",out var uuid) && uuid==plan.Key.Id;
        CreationState Result(JsonElement row)
        {
            if(!Matches(row) || Field(row,"kind")!="compute#operation" || Field(row,"operationType")!="insert" ||
                operation!=null && Field(row,"name")!=operation)return CreationState.Unknown;
            var link=Field(row,"targetLink");
            if(link!="https://www.googleapis.com"+target && link!="https://compute.googleapis.com"+target)
                return CreationState.Unknown;
            return Field(row,"status") switch {
                "DONE" when row.TryGetProperty("error",out _) || row.TryGetProperty("httpErrorStatusCode",out _)
                    =>CreationState.Failed,
                "DONE"=>CreationState.Succeeded,
                "PENDING" or "RUNNING"=>CreationState.Pending,
                _=>CreationState.Unknown
            };
        }

        if(operation!=null)
        {
            using var doc=await PageAsync(new Uri(endpoint+"/"+operation),bearer,token,defer);
            return Result(doc.RootElement);
        }
        // An empty operation list can mean retention elapsed. Absence never proves rejection.
        string cursor="";
        CreationState? match=null;
        var seen=new HashSet<string>();
        do
        {
            if(seen.Count>=64 || !seen.Add(cursor) || cursor.Length>8192)throw new InvalidDataException();
            var uri=new Uri(endpoint+(cursor==""?"":"?pageToken="+Uri.EscapeDataString(cursor)));
            using var doc=await PageAsync(uri,bearer,token,defer);
            var root=doc.RootElement;
            if(Field(root,"kind")!="compute#operationList" || root.TryGetProperty("error",out _) ||
                root.TryGetProperty("unreachables",out var failed) && failed.GetArrayLength()!=0)
                return CreationState.Unknown;
            bool empty=EmptyWarning(root);
            if(root.TryGetProperty("items",out var rows))
            {
                if(empty && rows.GetArrayLength()!=0)return CreationState.Unknown;
                foreach(var row in rows.EnumerateArray())
                {
                    if(!Matches(row))continue;
                    if(match!=null)return CreationState.Unknown;
                    match=Result(row);
                }
            }
            else if(!empty)return CreationState.Unknown;
            cursor=root.TryGetProperty("nextPageToken",out _)?Field(root,"nextPageToken"):"";
        }while(cursor!="");
        return match??CreationState.Unknown;
    }
}
