using System.Security.Cryptography;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace Demiglace.Cloud;

public enum CreationState { Unknown, Pending, Succeeded, Failed, Canceled }
public sealed record CreationProgress(TrialRequest Request,string? Operation,DateTimeOffset? NotBefore,
    CreationState State,Guid? AcceptedRefresh=null,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] Guid? MonitorRun=null,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingDefault)] bool LookupOnly=false,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] AzureActivity? Activity=null,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] GoogleOperation? Google=null)
{
    // Older Google journals had only a status. Require a fresh lookup before using them to release a reservation.
    internal bool Confirmed=>State is CreationState.Succeeded or CreationState.Failed or CreationState.Canceled &&
        (Request.Plan.Key.Scope.Provider!=Provider.Google || Google!=null && Google.ValidFor(this));
}
public sealed record ClosureReport(Guid Attempt,Guid Run,string Region,string Provider,string Reason,
    DateTimeOffset At,int ElapsedSeconds,string[] Remaining,DateTimeOffset Observed,DateTimeOffset FirstEmpty,
    bool CreationSettled);
public sealed record RecoveryResult(CreationProgress Progress,InventoryResult Scan,Next Decision)
{
    public ClosureReport? Closure(DateTimeOffset now,int elapsedSeconds)
    {
        var key=Progress.Request.Plan.Key;
        if(Decision!=Next.Closed || elapsedSeconds<0 ||
            key.Scope.Provider is not (Provider.Azure or Provider.Google) ||
            !Progress.Confirmed ||
            Scan.Inventory is not {Presence:Presence.ConfirmedAbsent,CompleteInventory:true,
                CreationSettled:true,Resources.Count:0} ||
            Scan.FirstEmpty is not {} first || Scan.Observed is not {} observed ||
            observed-first<TimeSpan.FromSeconds(30) || now<observed || now-observed>=TimeSpan.FromSeconds(30))
            return null;
        return new(key.Id,key.Run,key.Scope.Region,key.Scope.Provider==Provider.Azure?"azure":"gcp",
            "closed",now,elapsedSeconds,[],observed,first,true);
    }
}

// The caller owns a private directory. This records dispatch intent, never permission to launch.
public sealed partial class CreationJournal
{
    static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web){
        RespectRequiredConstructorParameters=true,RespectNullableAnnotations=true,
        AllowDuplicateProperties=false,UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow,
        Converters={new JsonStringEnumConverter(allowIntegerValues:false)}
    };
    readonly string path,witness,marker;
    readonly TrialRequest request;
    public CreationJournal(string directory,string witnessDirectory,TrialRequest request)
    {
        if(!Directory.Exists(directory) || !Directory.Exists(witnessDirectory) || request.Plan.Key.Id==Guid.Empty)
            throw new ArgumentException("Missing journal directory or attempt");
        path=Path.Combine(Path.GetFullPath(directory),request.Plan.Key.Id.ToString("N")+".json");
        witness=Path.Combine(Path.GetFullPath(witnessDirectory),request.Plan.Key.Id.ToString("N")+".sha256");
        if(string.Equals(Path.GetDirectoryName(path),Path.GetDirectoryName(witness),StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Separate witness directory required");
        marker=path+".once";
        this.request=request;
    }

    internal FileStream Lock()=>new(path+".lock",FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None);

    public async Task<bool> TryDispatchRehearsalAsync(HttpClient control,Guid refresh,CancellationToken token)
    {
        var plan=request.Plan;
        var key=plan.Key;
        var provider=key.Scope.Provider switch {Provider.Azure=>"azure",Provider.Google=>"gcp",_=>null};
        if(provider==null || control.BaseAddress?.Scheme!="https" || refresh==Guid.Empty ||
            key.Project==Guid.Empty || !Guid.TryParse(plan.QuoteId,out var quote) || quote==Guid.Empty ||
            plan.Purchase!=Purchase.OnDemand || request.Retry!=0 || !TryMarkDispatch())return false;
        // Losing the response leaves the intent occupied. Never fall back to the replayable status API.
        using var response=await control.PostAsJsonAsync(
            $"/api/projects/{key.Project}/cloud/rehearsals/{key.Id}",new {revision=1,action="dispatch",refresh,run=key.Run},token);
        if(response.StatusCode!=System.Net.HttpStatusCode.OK)return false;
        var row=await response.Content.ReadFromJsonAsync<JsonElement>(Json,token);
        var scope=row.GetProperty("scope");
        Guid? monitored=row.TryGetProperty("monitorRun",out var run) && run.ValueKind!=JsonValueKind.Null
            ?run.GetGuid():null;
        var accepted=(monitored==null || monitored==key.Run && monitored!=Guid.Empty) &&
            row.GetProperty("simulationOnly").GetBoolean() &&
            row.GetProperty("project").GetGuid()==key.Project && row.GetProperty("attempt").GetGuid()==key.Id &&
            row.GetProperty("revision").GetInt32()==2 && row.GetProperty("state").GetString()=="submitted" &&
            row.GetProperty("quote").GetGuid()==quote && row.GetProperty("refresh").GetGuid()==refresh &&
            row.GetProperty("heldYen").GetDecimal()==request.ReserveYen &&
            scope.GetProperty("provider").GetString()==provider && scope.GetProperty("account").GetString()==key.Scope.AccountRef &&
            scope.GetProperty("region").GetString()==key.Scope.Region && scope.GetProperty("sku").GetString()==plan.Sku &&
            scope.GetProperty("image").GetString()==plan.ImageId && scope.GetProperty("purchase").GetString()=="onDemand";
        if(!accepted)return false;
        using var held=Lock();
        var progress=ReadLocked();
        if(progress!=new CreationProgress(request,null,null,CreationState.Unknown))return false;
        WriteLocked(progress with {AcceptedRefresh=refresh,MonitorRun=monitored});
        return true;
    }

    internal bool TryMarkDispatch()
    {
        using var held=Lock();
        if(File.Exists(marker)||File.Exists(path)||File.Exists(witness)){ReadLocked();return false;}
        InitializeLocked(new(request,null,null,CreationState.Unknown));
        return true;
    }

    void InitializeLocked(CreationProgress initial)
    {
        // Even an interrupted first commit must leave a reason to stop.
        using(var claim=new FileStream(marker,FileMode.CreateNew,FileAccess.Write,FileShare.None))
        {
            claim.WriteByte(1);
            claim.Flush(true);
        }
        WriteLocked(initial,false);
    }

    public void RecordOperation(string operation,DateTimeOffset? notBefore=null)
    {
        using var held=Lock();
        var current=ReadLocked();
        if(current.LookupOnly || current.Google!=null || current.Operation!=null || current.State!=CreationState.Unknown ||
            !FleetInventory.AllowedOperation(request,operation))
            throw new InvalidOperationException("Unexpected operation reference");
        WriteLocked(current with {Operation=operation,NotBefore=notBefore});
    }

    internal CreationProgress ReadLocked()
    {
        if(!File.Exists(path)||!File.Exists(witness)||!File.Exists(marker))
            throw new InvalidDataException("Incomplete dispatch record");
        var bytes=File.ReadAllBytes(path);
        if(!SHA256.HashData(bytes).AsSpan().SequenceEqual(File.ReadAllBytes(witness)))
            throw new InvalidDataException("Dispatch witness mismatch");
        var value=JsonSerializer.Deserialize<CreationProgress>(bytes,Json);
        if(value==null || value.Request!=request ||
            value.Activity!=null && !value.Activity.ValidFor(value) ||
            value.Google!=null && !value.Google.ValidFor(value) ||
            value.MonitorRun!=null && (value.MonitorRun!=request.Plan.Key.Run || value.MonitorRun==Guid.Empty) ||
            value.LookupOnly && (value.MonitorRun==null || value.Operation!=null ||
                value.AcceptedRefresh==null || value.AcceptedRefresh==Guid.Empty) ||
            value.Operation!=null && !FleetInventory.AllowedOperation(request,value.Operation))
            throw new InvalidDataException("Dispatch record does not match");
        return value;
    }

    internal void WriteLocked(CreationProgress progress,bool replace=true)
    {
        var bytes=JsonSerializer.SerializeToUtf8Bytes(progress,Json);
        Persist(path,bytes,replace);
        Persist(witness,SHA256.HashData(bytes),replace);
    }

    static void Persist(string path,byte[] bytes,bool replace)
    {
        string temp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
        try
        {
            using(var output=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            {
                output.Write(bytes);
                output.Flush(true);
            }
            File.Move(temp,path,replace);
        }
        finally {File.Delete(temp);}
    }
}
