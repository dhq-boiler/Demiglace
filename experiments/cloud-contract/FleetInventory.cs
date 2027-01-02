using System.Globalization;
using System.Net;
using System.Net.Http.Headers;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace Demiglace.Cloud;

public sealed record InventoryResult(Observation Inventory, string Status, DateTimeOffset? FirstEmpty=null,
    DateTimeOffset? Observed=null);

// One instance per creation attempt. Losing a first empty scan on restart requires two new scans.
public sealed partial class FleetInventory : IDisposable
{
    readonly HttpClient client;
    readonly TimeProvider clock;
    readonly Plan plan;
    readonly TrialRequest trial;
    readonly string account;
    readonly HashSet<string> assigned;
    // The workload allowlist cannot vouch for resources in a separate trial network group.
    internal Func<TrialRequest,bool>? AzureDependenciesAbsent {get;init;}
    string AzureVmId=>$"/subscriptions/{account}/resourceGroups/dg-{plan.Key.Id:N}/providers/Microsoft.Compute/virtualMachines/dg-{plan.Key.Id:N}";
    Uri AzureVmUri=>new($"https://management.azure.com{AzureVmId}?api-version=2025-04-01");
    readonly SemaphoreSlim gate=new(1);
    DateTimeOffset? firstEmpty;
    long? firstTick;
    static readonly TimeSpan Interval=TimeSpan.FromSeconds(30);
    static readonly Dictionary<string,ResourceKind> AzureTypes=new(StringComparer.OrdinalIgnoreCase)
    {
        ["Microsoft.Compute/virtualMachines"]=ResourceKind.Vm,
        ["Microsoft.Compute/disks"]=ResourceKind.Disk,
        ["Microsoft.Compute/snapshots"]=ResourceKind.Snapshot,
        ["Microsoft.Network/networkInterfaces"]=ResourceKind.NetworkInterface,
        ["Microsoft.Network/publicIPAddresses"]=ResourceKind.Address
    };
    static readonly (string Collection,ResourceKind Kind)[] GoogleTypes=
        [("instances",ResourceKind.Vm),("disks",ResourceKind.Disk),
         ("addresses",ResourceKind.Address),("snapshots",ResourceKind.Snapshot)];

    public FleetInventory(TrialRequest request,IEnumerable<string> resourceIds)
        :this(request,resourceIds,new SocketsHttpHandler{AllowAutoRedirect=false,UseCookies=false},TimeProvider.System) {}

    internal FleetInventory(TrialRequest request,IEnumerable<string> resourceIds,HttpMessageHandler transport,TimeProvider time)
    {
        trial=request;
        plan=request.Plan;
        account=request.AccountId;
        var key=plan.Key;
        var scope=key.Scope;
        bool valid=scope.Provider switch {
            Provider.Azure=>Guid.TryParseExact(account,"D",out var subscription) && subscription!=Guid.Empty &&
                Regex.IsMatch(scope.Region,@"\A[a-z0-9-]{1,64}\z"),
            Provider.Google=>account!=TrialPolicy.TrialAlias && Regex.IsMatch(account,@"\A[a-z][a-z0-9-]{4,28}[a-z0-9]\z")
                && scope.Zone.StartsWith(scope.Region+"-",StringComparison.Ordinal)
                && Regex.IsMatch(scope.Zone,@"\A[a-z0-9-]{1,64}\z"),
            _=>false
        };
        if(!valid || scope.AccountRef!=TrialPolicy.TrialAlias || key.Project==Guid.Empty ||
            key.Run==Guid.Empty || key.Id==Guid.Empty || string.IsNullOrWhiteSpace(scope.Region))
            throw new ArgumentException("Invalid inventory scope");
        assigned=new(resourceIds,scope.Provider==Provider.Azure?StringComparer.OrdinalIgnoreCase:StringComparer.Ordinal);
        client=new(transport){MaxResponseContentBufferSize=4*1024*1024};
        clock=time;
    }

    internal async Task<InventoryResult> InspectAsync(string accessToken,bool creationSettled,CancellationToken token,
        GoogleOperation? google=null)
    {
        await gate.WaitAsync(token);
        try
        {
            var prior=firstEmpty;
            var priorTick=firstTick;
            firstEmpty=null;
            firstTick=null;
            var started=clock.GetUtcNow();
            var tick=clock.GetTimestamp();
            var found=new List<Resource>();
            bool dependenciesClear=true;
            using var budget=CancellationTokenSource.CreateLinkedTokenSource(token);
            budget.CancelAfter(Interval);
            try
            {
                if(string.IsNullOrWhiteSpace(accessToken))throw new InvalidDataException();
                if(plan.Key.Scope.Provider==Provider.Azure)
                {
                    await AzureAsync(accessToken,found,budget.Token);
                    if(creationSettled && found.Count==0)
                    {
                        // The group list can lag behind the compute resource lookup.
                        if(!assigned.Contains(AzureVmId))throw new InvalidDataException();
                        using var vm=await ReadPage(AzureVmUri,accessToken,budget.Token,null,true);
                        if(vm!=null)throw new InvalidDataException();
                        dependenciesClear=AzureDependenciesAbsent?.Invoke(trial)??true;
                    }
                }
                else
                    await GoogleAsync(accessToken,found,budget.Token,google);
                token.ThrowIfCancellationRequested();
                if(clock.GetElapsedTime(tick)>=Interval || clock.GetUtcNow()<started)
                    throw new InvalidDataException();
            }
            catch(Exception e) when(e is HttpRequestException or IOException or InvalidDataException or
                OperationCanceledException or JsonException or FormatException or InvalidOperationException)
            {
                token.ThrowIfCancellationRequested();
                return new(new(Presence.Unknown,false,creationSettled,found),"incomplete");
            }
            if(!dependenciesClear)return new(new(Presence.Unknown,false,true,[]),"dependencies");
            if(found.Count!=0)
                return new(new(Presence.Present,true,creationSettled,found),
                    found.Any(r=>r.Owner==null)?"ownership":"remaining");
            if(!creationSettled)return new(new(Presence.Unknown,true,false,[]),"creation");
            // Two distinct complete passes must be separated even when the system clock changes.
            firstEmpty=prior??clock.GetUtcNow();
            firstTick=priorTick??clock.GetTimestamp();
            bool confirmed=prior is {} at && priorTick is {} t && started-at>=Interval &&
                clock.GetElapsedTime(t,tick)>=Interval;
            return new(new(confirmed?Presence.ConfirmedAbsent:Presence.Unknown,true,true,[]),
                confirmed?"absent":"confirming",firstEmpty,clock.GetUtcNow());
        }
        finally {gate.Release();}
    }

    async Task<JsonDocument> PageAsync(Uri uri,string bearer,CancellationToken token,Action<DateTimeOffset>? defer=null)=>
        await ReadPage(uri,bearer,token,defer,false)??throw new InvalidDataException();

    async Task<JsonDocument?> ReadPage(Uri uri,string bearer,CancellationToken token,Action<DateTimeOffset>? defer,bool probeVm)
    {
        using var req=new HttpRequestMessage(HttpMethod.Get,uri);
        req.Headers.Authorization=new AuthenticationHeaderValue("Bearer",bearer);
        using var response=await client.SendAsync(req,token);
        if(defer!=null && response.Headers.RetryAfter is {} retry)
            defer(retry.Date??clock.GetUtcNow().Add(retry.Delta??TimeSpan.Zero));
        if(probeVm && response.StatusCode==HttpStatusCode.NotFound && response.Headers.RetryAfter==null)
        {
            using var error=JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync(token),
                new JsonDocumentOptions{MaxDepth=48,AllowDuplicateProperties=false});
            if(error.RootElement.TryGetProperty("error",out var problem) &&
                Field(problem,"code")=="ResourceNotFound")return null;
        }
        if(response.StatusCode!=HttpStatusCode.OK)throw new InvalidDataException();
        var data=await response.Content.ReadAsByteArrayAsync(token);
        return JsonDocument.Parse(data,new JsonDocumentOptions{MaxDepth=48,AllowDuplicateProperties=false});
    }

    static string Field(JsonElement item,string name)=>
        item.TryGetProperty(name,out var prop) && prop.GetString() is {Length:>0} value
            ?value:throw new InvalidDataException();

    void Add(List<Resource> found,string id,ResourceKind type,JsonElement item,string field,bool inScope)
    {
        if(found.Count>=256 || found.Any(r=>assigned.Comparer.Equals(r.Id,id)))throw new InvalidDataException();
        var key=plan.Key;
        bool owned=inScope && type!=ResourceKind.Unknown && assigned.Contains(id)
            && item.TryGetProperty(field,out var tags) && tags.ValueKind==JsonValueKind.Object
            && Matches(tags,"dg_project",key.Project.ToString("N"))
            && Matches(tags,"dg_run",key.Run.ToString("N"))
            && Matches(tags,"dg_attempt",key.Id.ToString("N"))
            && Matches(tags,"dg_expires",plan.Deadline.ToUnixTimeSeconds().ToString(CultureInfo.InvariantCulture));
        found.Add(new(id,type,owned?key:null));
        static bool Matches(JsonElement tags,string k,string v)=>tags.TryGetProperty(k,out var tag)
            && tag.ValueKind==JsonValueKind.String && tag.GetString()==v;
    }

    async Task AzureAsync(string bearer,List<Resource> found,CancellationToken token)
    {
        var group=$"/subscriptions/{account}/resourceGroups/dg-{plan.Key.Id:N}";
        var endpoint=new Uri($"https://management.azure.com{group}/resources?api-version=2021-04-01");
        var next=endpoint;
        var seen=new HashSet<Uri>();
        while(seen.Count<64 && seen.Add(next))
        {
            using var doc=await PageAsync(next,bearer,token);
            var root=doc.RootElement;
            if(root.TryGetProperty("error",out _) || !root.TryGetProperty("value",out var values))
                throw new InvalidDataException();
            foreach(var item in values.EnumerateArray())
            {
                string id=Field(item,"id"),type=Field(item,"type");
                bool match=id.Equals($"{group}/providers/{type}/{Field(item,"name")}",StringComparison.OrdinalIgnoreCase)
                    && Field(item,"location").Equals(plan.Key.Scope.Region,StringComparison.OrdinalIgnoreCase);
                Add(found,id,AzureTypes.GetValueOrDefault(type),item,"tags",match);
            }
            if(!root.TryGetProperty("nextLink",out var link) || link.ValueKind==JsonValueKind.Null)return;
            // A continuation must never carry a bearer token to a different origin or group.
            next=new Uri(Field(root,"nextLink"),UriKind.Absolute);
            if(next.Scheme!=endpoint.Scheme || next.Host!=endpoint.Host || !next.IsDefaultPort ||
                next.AbsolutePath!=endpoint.AbsolutePath || next.Fragment!="" || next.UserInfo!="" ||
                next.Query.Length is 0 or >8192)throw new InvalidDataException();
            var parts=next.Query[1..].Split('&');
            if(parts.Length!=2 || !parts.Contains("api-version=2021-04-01") ||
                !parts.Any(x=>Regex.IsMatch(x,@"^(?:\$|%24)?skiptoken=.+$",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant)))
                throw new InvalidDataException();
        }
        throw new InvalidDataException();
    }

    static bool EmptyWarning(JsonElement item)
    {
        if(!item.TryGetProperty("warning",out var warning))return false;
        if(Field(warning,"code")!="NO_RESULTS_ON_PAGE")throw new InvalidDataException();
        return true;
    }

    async Task GoogleAsync(string bearer,List<Resource> found,CancellationToken token,GoogleOperation? operation)
    {
        var scope=plan.Key.Scope;
        string prefix=$"/compute/v1/projects/{account}/";
        foreach(var (collection,kind) in GoogleTypes)
        {
            bool global=kind==ResourceKind.Snapshot;
            var path=prefix+(global?"global/":"aggregated/")+collection;
            var url="https://compute.googleapis.com"+path+"?returnPartialSuccess=false"+
                (global?"":"&includeAllScopes=true");
            var seen=new HashSet<string>();
            string cursor="";
            do
            {
                if(seen.Count>=64 || !seen.Add(cursor) || cursor.Length>8192)throw new InvalidDataException();
                var uri=new Uri(url+(cursor==""?"":"&pageToken="+Uri.EscapeDataString(cursor)));
                using var doc=await PageAsync(uri,bearer,token);
                var root=doc.RootElement;
                var expected=kind switch {
                    ResourceKind.Vm=>"compute#instanceAggregatedList",
                    ResourceKind.Disk=>"compute#diskAggregatedList",
                    ResourceKind.Address=>"compute#addressAggregatedList",
                    ResourceKind.Snapshot=>"compute#snapshotList",
                    _=>throw new InvalidDataException()
                };
                if(Field(root,"kind")!=expected || root.TryGetProperty("error",out _) ||
                    !GoogleListMatches(root,path) ||
                    root.TryGetProperty("unreachables",out var errors) && errors.GetArrayLength()!=0)
                    throw new InvalidDataException();
                bool empty=EmptyWarning(root);
                if(root.TryGetProperty("items",out var items))
                {
                    if(global)ReadItems(items,"global");
                    else if(!empty && !items.EnumerateObject().Any())throw new InvalidDataException();
                    else foreach(var bucket in items.EnumerateObject())
                    {
                        bool none=EmptyWarning(bucket.Value);
                        if(bucket.Value.TryGetProperty(collection,out var rows))ReadItems(rows,bucket.Name);
                        else if(!none)throw new InvalidDataException();
                    }
                }
                else if(!empty)throw new InvalidDataException();
                cursor=root.TryGetProperty("nextPageToken",out _)?Field(root,"nextPageToken"):"";
            }while(cursor!="");

            void ReadItems(JsonElement rows,string bucket)
            {
                foreach(var item in rows.EnumerateArray())
                {
                    string name=Field(item,"name");
                    string id=prefix+bucket+"/"+collection+"/"+name;
                    var link=new Uri(Field(item,"selfLink"),UriKind.Absolute);
                    bool local=kind switch {
                        ResourceKind.Vm=>bucket=="zones/"+scope.Zone,
                        ResourceKind.Disk=>bucket=="zones/"+scope.Zone || bucket=="regions/"+scope.Region,
                        ResourceKind.Address=>bucket=="regions/"+scope.Region,
                        _=>global
                    };
                    if(link.Scheme!="https" || link.Host is not ("compute.googleapis.com" or "www.googleapis.com")
                        || link.AbsolutePath!=id || !link.IsDefaultPort || link.Query!="" || link.Fragment!="" ||
                        link.UserInfo!="" || name.Contains('/'))local=false;
                    var serial=Field(item,"id");
                    if(!ulong.TryParse(serial,NumberStyles.None,CultureInfo.InvariantCulture,out var number) || number==0)
                        throw new InvalidDataException();
                    if(kind==ResourceKind.Vm && operation!=null &&
                        (name!=$"dg-{plan.Key.Id:N}" || serial!=operation.TargetId))local=false;
                    Add(found,id+"#"+serial,kind,item,"labels",local);
                }
            }
        }
    }

    public void Dispose(){client.Dispose();gate.Dispose();deliveryGate.Dispose();}
}
