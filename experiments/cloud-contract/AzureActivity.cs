using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace Demiglace.Cloud;

public sealed record AzureActivity(Guid ClientRequest,Guid Operation,Guid Correlation,
    Guid BeginEvent,Guid EndEvent,DateTimeOffset Started,DateTimeOffset Finished,CreationState Outcome)
{
    internal bool ValidFor(CreationProgress progress)
    {
        var plan=progress.Request.Plan;
        return progress.LookupOnly && plan.Key.Scope.Provider==Provider.Azure && ClientRequest==plan.Key.Id &&
            Operation!=Guid.Empty && Correlation!=Guid.Empty && BeginEvent!=Guid.Empty &&
            EndEvent!=Guid.Empty && BeginEvent!=EndEvent && Started<=Finished && Started<=plan.Deadline &&
            plan.Deadline-Started<=TrialPolicy.Duration && progress.State==Outcome &&
            Outcome is CreationState.Succeeded or CreationState.Failed or CreationState.Canceled;
    }
}

public sealed partial class FleetInventory
{
    const string ActivityFields="subscriptionId,resourceId,operationName,httpRequest,eventName,status,subStatus,"+
        "eventTimestamp,eventDataId,operationId,correlationId";
    const string ActivityVersion="2015-04-01";
    static Uri ActivityNext(string raw,string endpoint,string filter)
    {
        // A continuation can carry an opaque cursor, not a new origin, subscription, or resource filter.
        if(raw.Length>8192 || !raw.StartsWith(endpoint+"?",StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException();
        var seen=new HashSet<string>();
        foreach(var part in raw[(endpoint.Length+1)..].Split('&'))
        {
            var fields=part.Split('=',2);
            if(fields.Length!=2 || fields[1].Length==0)throw new InvalidDataException();
            var key=Uri.UnescapeDataString(fields[0]);
            bool valid=key switch
            {
                "$skiptoken"=>Regex.IsMatch(fields[1],@"\A(?:[a-zA-Z0-9_./+=~-]|%[0-9a-fA-F]{2})+\z",
                    RegexOptions.NonBacktracking),
                "api-version"=>fields[1]==ActivityVersion,
                "$filter"=>Uri.UnescapeDataString(fields[1])==filter,
                "$select"=>Uri.UnescapeDataString(fields[1])==ActivityFields,
                _=>false
            };
            if(!valid || !seen.Add(key))throw new InvalidDataException();
        }
        if(!seen.Contains("$skiptoken"))throw new InvalidDataException();
        return new Uri(raw);
    }

    static Guid ActivityId(JsonElement row,string name)=>
        Guid.TryParseExact(Field(row,name),"D",out var id) && id!=Guid.Empty?id:throw new InvalidDataException();

    async Task<CreationState> AzureHistory(string vm,string bearer,Action<DateTimeOffset> defer,
        Action<AzureActivity> record,CancellationToken token)
    {
        var until=clock.GetUtcNow();
        var since=plan.Deadline.ToUniversalTime()-TrialPolicy.Duration;
        if(until<since)return CreationState.Unknown;
        static string Stamp(DateTimeOffset time)=>time.UtcDateTime.ToString("O",CultureInfo.InvariantCulture);
        var endpoint=$"https://management.azure.com/subscriptions/{account}/providers/Microsoft.Insights/eventtypes/management/values";
        var filter=$"eventTimestamp ge '{Stamp(since)}' and eventTimestamp le '{Stamp(until)}' and resourceUri eq '{vm}'";
        var page=new Uri($"{endpoint}?api-version={ActivityVersion}&$filter={Uri.EscapeDataString(filter)}&$select={ActivityFields}");
        var seen=new HashSet<Uri>();
        var subscription=Guid.Parse(account);
        Guid? operation=null,correlation=null;
        (Guid Id,DateTimeOffset At)? begin=null,end=null;
        var outcome=CreationState.Unknown;
        int count=0;
        while(true)
        {
            if(seen.Count>=64 || !seen.Add(page))throw new InvalidDataException();
            using var doc=await PageAsync(page,bearer,token,defer);
            var root=doc.RootElement;
            if(root.TryGetProperty("error",out _) || !root.TryGetProperty("value",out var rows))
                return CreationState.Unknown;
            foreach(var item in rows.EnumerateArray())
            {
                if(++count>2048 || ActivityId(item,"subscriptionId")!=subscription ||
                    !Field(item,"resourceId").Equals(vm,StringComparison.OrdinalIgnoreCase) ||
                    !item.TryGetProperty("operationName",out var action))return CreationState.Unknown;
                var operationName=Field(action,"value");
                if(!operationName.Equals("Microsoft.Compute/virtualMachines/write",StringComparison.OrdinalIgnoreCase))
                {
                    if(operationName.Equals("Microsoft.Compute/virtualMachines/delete",StringComparison.OrdinalIgnoreCase))
                        continue;
                    return CreationState.Unknown;
                }
                // VM names are reusable. A second write to this VM, even with another request ID, is ambiguous.
                if(!item.TryGetProperty("httpRequest",out var request) || Field(request,"method")!="PUT" ||
                    ActivityId(request,"clientRequestId")!=plan.Key.Id ||
                    !item.TryGetProperty("eventName",out var kind) || !item.TryGetProperty("status",out var state) ||
                    !item.TryGetProperty("eventTimestamp",out var timestamp) ||
                    !timestamp.TryGetDateTimeOffset(out var at) || !Field(item,"eventTimestamp").EndsWith('Z') ||
                    at<since || at>until)return CreationState.Unknown;
                var id=ActivityId(item,"eventDataId");
                var op=ActivityId(item,"operationId");
                var group=ActivityId(item,"correlationId");
                operation??=op;
                correlation??=group;
                if(op!=operation || group!=correlation)return CreationState.Unknown;
                var status=Field(state,"value");
                switch(Field(kind,"value"))
                {
                    case "BeginRequest" when begin==null && status=="Started" && at<=plan.Deadline:
                        begin=(id,at);
                        break;
                    case "EndRequest" when end==null:
                        end=(id,at);
                        outcome=status switch
                        {
                            "Succeeded"=>CreationState.Succeeded,
                            "Failed"=>CreationState.Failed,
                            "Canceled"=>CreationState.Canceled,
                            _=>CreationState.Unknown
                        };
                        if(item.TryGetProperty("subStatus",out var sub) && sub.ValueKind!=JsonValueKind.Null &&
                            sub.TryGetProperty("value",out var code) && code.GetString() is "Accepted" or "202")
                            return CreationState.Unknown;
                        break;
                    default:return CreationState.Unknown;
                }
            }
            if(!root.TryGetProperty("nextLink",out var next) || next.ValueKind==JsonValueKind.Null)break;
            page=ActivityNext(Field(root,"nextLink"),endpoint,filter);
        }
        if(begin==null)return CreationState.Unknown;
        if(end==null)return CreationState.Pending;
        if(!Settled(outcome) || begin.Value.Id==end.Value.Id || begin.Value.At>end.Value.At ||
            clock.GetUtcNow()<until)return CreationState.Unknown;
        record(new(plan.Key.Id,operation!.Value,correlation!.Value,begin.Value.Id,end.Value.Id,
            begin.Value.At,end.Value.At,outcome));
        return outcome;
    }
}
