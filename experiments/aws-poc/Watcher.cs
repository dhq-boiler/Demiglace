using Amazon.EC2;
using Amazon.EC2.Model;
using Demiglace.Cloud;
using System.Text;
using System.Net.Security;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace Demiglace.AwsPoc;

internal sealed record Endpoint(Uri Url, string CertificateSha256, string Token);
internal sealed record Routes(Endpoint Admin, Endpoint Webhook, bool ReportClosure=false);
internal sealed record Signal(Guid Attempt, DateTimeOffset Heartbeat, bool Stop, bool CleanupFailed);
internal sealed record InventoryConflict(Attempt Key, string Account, DateTimeOffset At);
internal sealed record ObservedResource(string Kind, string Id, string State, bool Attached, List<Tag> Tags);
internal sealed record Snapshot(Attempt Key, string Account, DateTimeOffset At, bool Complete,
    bool CreationSettled, bool InstanceGone, ObservedResource[] Resources)
{
    public Scan Convert()
    {
        var data = new Inventory(new(),new(),new(),new(),new(),CreationSettled,false);
        var instances = new Reservation();
        data.Instances.Reservations.Add(instances);
        if (!Complete) data.Instances.NextToken="incomplete";
        foreach (var r in Resources)
        {
            if (r==null || r.Tags==null || r.Tags.Any(t=>t==null)) throw new InvalidDataException();
            switch(r.Kind)
            {
                case "Vm":
                    if (r.State is not ("running" or "pending" or "stopped" or "stopping" or "shutting-down"))
                        throw new InvalidDataException();
                    instances.Instances.Add(new Instance { InstanceId=r.Id,Tags=r.Tags,
                        State=new() { Name=InstanceStateName.FindValue(r.State) } });
                    break;
                case "Disk":
                    data.Disks.Volumes.Add(new Volume { VolumeId=r.Id,Tags=r.Tags,
                        State=VolumeState.FindValue(r.State),Attachments=r.Attached ? [new()] : [] });
                    break;
                case "NetworkInterface":
                    data.Nics.NetworkInterfaces.Add(new() { NetworkInterfaceId=r.Id,TagSet=r.Tags });
                    break;
                case "Address": data.Ips.Addresses.Add(new() { AllocationId=r.Id,Tags=r.Tags }); break;
                case "Snapshot": data.Snapshots.Snapshots.Add(new() { SnapshotId=r.Id,Tags=r.Tags }); break;
                default: throw new InvalidDataException();
            }
        }
        return new(Key,Account,At,data,InstanceGone);
    }
}

internal sealed record AlertBody(Guid Attempt, Guid Run, string Region, string Reason, DateTimeOffset At,
    int ElapsedSeconds, string[] Remaining, DateTimeOffset? Observed,
    [property: JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] DateTimeOffset? FirstEmpty=null);
internal sealed record Delivery(AlertBody Body, bool Admin=false, bool Webhook=false);
internal sealed record Journal(Lease Lease, DateTimeOffset At, Decision Decision, List<Delivery> Deliveries,
    DateTimeOffset? InventoryBaseline=null);

internal static partial class Watcher
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web) {
        RespectRequiredConstructorParameters=true, RespectNullableAnnotations=true,
        UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow,
        Converters={ new JsonStringEnumConverter() }
    };

    static T Read<T>(string file) => JsonSerializer.Deserialize<T>(File.ReadAllBytes(file),Json)
        ?? throw new InvalidDataException();

    static void Save<T>(string file, T state)
    {
        using (var stream = new FileStream(file+".new",FileMode.Create,FileAccess.Write,FileShare.None))
        {
            JsonSerializer.Serialize(stream,state,Json);
            stream.Flush(true);
        }
        // Windows readers may briefly deny replacement while inspecting a snapshot.
        for (int n=0;;n++)
        {
            try { File.Move(file+".new",file,true); return; }
            catch(Exception ex) when(OperatingSystem.IsWindows() && n<5 &&
                ex is UnauthorizedAccessException or IOException && (ex.HResult & 0xffff) is 5 or 32)
            {
                Thread.Sleep(20);
            }
        }
    }

    static async Task<bool> Send(Endpoint endpoint, AlertBody body)
    {
        try
        {
            using var client = new HttpClient(new HttpClientHandler {
                AllowAutoRedirect=false, UseProxy=false, UseCookies=false,
                ServerCertificateCustomValidationCallback=(_,cert,_,errors)=>
                    cert!=null && (errors & ~SslPolicyErrors.RemoteCertificateChainErrors)==0 &&
                    cert.NotBefore.ToUniversalTime()<=DateTime.UtcNow && cert.NotAfter.ToUniversalTime()>DateTime.UtcNow &&
                    cert.GetCertHashString(HashAlgorithmName.SHA256).Equals(endpoint.CertificateSha256,StringComparison.OrdinalIgnoreCase)
            }) { Timeout=TimeSpan.FromSeconds(5) };
            using var message = new HttpRequestMessage(HttpMethod.Post,endpoint.Url) {
                Content=new StringContent(JsonSerializer.Serialize(body,Json),Encoding.UTF8,"application/json")
            };
            message.Headers.Authorization=new("Bearer",endpoint.Token);
            message.Headers.Add("Idempotency-Key",$"{body.Attempt:N}-{body.Reason}");
            using var response=await client.SendAsync(message,HttpCompletionOption.ResponseHeadersRead);
            return response.IsSuccessStatusCode;
        }
        catch(Exception ex) when(ex is HttpRequestException or OperationCanceledException or FormatException)
        {
            return false;
        }
    }

    static Routes Destinations(string directory)
    {
        var routes=Read<Routes>(Path.Combine(directory,"routes.json"));
        foreach(var dest in new[]{routes.Admin,routes.Webhook})
            if (!dest.Url.IsAbsoluteUri || dest.Url.Scheme!="https" || dest.Url.UserInfo!="" ||
                dest.Url.Fragment!="" || dest.Token.Length<32 || dest.Token.Any(char.IsWhiteSpace) ||
                dest.CertificateSha256.Length!=64 || !dest.CertificateSha256.All(Uri.IsHexDigit))
                throw new InvalidDataException();
        if (routes.Admin.Token==routes.Webhook.Token || routes.Admin.Url==routes.Webhook.Url)
            throw new InvalidDataException();
        return routes;
    }

    static async Task<Delivery> Deliver(Delivery item, Routes routes)
    {
        var admin=item.Admin ? Task.FromResult(true) : Send(routes.Admin,item.Body);
        var webhook=item.Webhook ? Task.FromResult(true) : Send(routes.Webhook,item.Body);
        return item with { Admin=await admin, Webhook=await webhook };
    }

    static Delivery? CreationWarning(string directory,Guid attempt,Guid run,string region)
    {
        var path=Path.Combine(directory,"creation-warning.json");
        if (!File.Exists(path)) return null;
        var item=Read<Delivery>(path);
        var body=item.Body;
        if (body.Attempt!=attempt || body.Run!=run || body.Region!=region ||
            body.Reason!="creation-unknown" || body.Remaining is not ["Unknown"] ||
            body.Observed!=null || body.FirstEmpty!=null || body.At==default ||
            body.At>DateTimeOffset.UtcNow || body.ElapsedSeconds<0)
            throw new InvalidDataException();
        return item;
    }

    internal sealed record LaunchGap(Guid Attempt,Guid Run,string Region,DateTimeOffset? Submitted);

    public static async Task<int> NotifyCreation(string directory)
    {
        var gap=JsonSerializer.Deserialize<LaunchGap>(Console.ReadLine()!,Json) ?? throw new InvalidDataException();
        using var mutex=new FileStream(Path.Combine(directory,"watch.lock"),FileMode.OpenOrCreate,
            FileAccess.ReadWrite,FileShare.None);
        var now=DateTimeOffset.UtcNow;
        if (gap.Attempt==Guid.Empty || gap.Run==Guid.Empty || gap.Submitted>now ||
            gap.Region is not ("ap-northeast-1" or "ap-northeast-3" or "us-east-1" or "us-west-2") ||
            File.Exists(Path.Combine(directory,"lease.json")) || File.Exists(Path.Combine(directory,"journal.json")))
            throw new InvalidDataException();
        var path=Path.Combine(directory,"creation-warning.json");
        var item=CreationWarning(directory,gap.Attempt,gap.Run,gap.Region);
        if (item==null)
        {
            var elapsed=(int)Math.Clamp((now-(gap.Submitted??now)).TotalSeconds,0,int.MaxValue);
            item=new(new(gap.Attempt,gap.Run,gap.Region,"creation-unknown",now,elapsed,["Unknown"],null));
            Save(path,item);
        }
        var updated=await Deliver(item,Destinations(directory));
        if (updated!=item) Save(path,updated);
        return updated.Admin && updated.Webhook ? 0 : 3;
    }

    static (Lease,Routes) Config(string directory)
    {
        var lease=Read<Lease>(Path.Combine(directory,"lease.json"));
        var key=lease.Plan.Key;
        if (key.Id==Guid.Empty || key.Run==Guid.Empty || key.Scope.Region.Length>40 ||
            !System.Text.RegularExpressions.Regex.IsMatch(key.Scope.Region,@"^[a-z]{2}(-[a-z0-9]+)+-[0-9]+\z"))
            throw new InvalidDataException();
        return (lease,Destinations(directory));
    }

    public static async Task<int> Run(string directory, bool once, bool supervised)
    {
        string FileAt(string name)=>Path.Combine(directory,name);
        using var mutex=new FileStream(FileAt("watch.lock"),FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None);
        var (lease,routes)=Config(directory);
        var key=lease.Plan.Key;
        var path=FileAt("journal.json");
        var journal=File.Exists(path) ? Read<Journal>(path) : null;
        if (journal!=null && journal.Lease!=lease) throw new InvalidDataException();
        using var timer=new PeriodicTimer(Recovery.Poll);
        do
        {
            var now=DateTimeOffset.UtcNow;
            if (journal?.Decision.Action!=RecoveryAction.Closed)
            {
                var interrupted=File.Exists(FileAt("monitor.failed"));
                var previous=journal?.Decision.State ?? new Watch(key);
                Snapshot? snapshot=null;
                InventoryConflict? conflict=null;
                Decision decision;
                try
                {
                    Signal signal;
                    try { signal=Read<Signal>(FileAt("control.json")); }
                    catch(FileNotFoundException) { signal=new(key.Id,DateTimeOffset.MinValue,true,false); }
                    if(signal.Attempt!=key.Id) throw new InvalidDataException();
                    snapshot=Read<Snapshot>(FileAt("scan.json"));
                    try { conflict=Read<InventoryConflict>(FileAt("inventory-conflict.json")); }
                    catch(FileNotFoundException) { }
                    if(conflict!=null)
                    {
                        if(conflict.Key!=key || conflict.Account!=lease.Account ||
                           conflict.At<lease.Submitted || conflict.At>now)
                            throw new InvalidDataException();
                        if(previous.FirstEmpty<=conflict.At) previous=previous with { FirstEmpty=null };
                        if(snapshot.At<=conflict.At) snapshot=snapshot with { Complete=false };
                    }
                    decision=Recovery.Tick(lease,previous,snapshot.Convert(),now,signal.Heartbeat,
                        interrupted || signal.Stop,signal.CleanupFailed);
                }
                catch(Exception ex) when(ex is InvalidDataException or IOException or JsonException or UnauthorizedAccessException or ArgumentException)
                {
                    snapshot=null;
                    decision=new(new(key,true),RecoveryAction.Escalate,null,"invalid-input");
                }
                var deliveries=journal?.Deliveries ?? [];
                // A lease can become available while only one route has acknowledged the earlier warning.
                if (journal==null && CreationWarning(directory,key.Id,key.Run,key.Scope.Region) is {} warning)
                    deliveries.Add(warning);
                bool fresh=snapshot!=null && snapshot.Key==key && snapshot.Account==lease.Account &&
                    snapshot.Complete && snapshot.At>=lease.Submitted && snapshot.At<=now && now-snapshot.At<Recovery.Poll;
                var baseline=journal?.InventoryBaseline ?? now;
                if (fresh) baseline=snapshot!.At;
                else if (baseline>now || now-baseline>=Recovery.Poll*2)
                    Queue("inventory-stale");
                foreach (var reason in new[]{"vm-held","vm-unknown","disk-held","disk-unknown"})
                    if (File.Exists(FileAt($"reclaim-{key.Id:N}-{key.Run:N}-{reason}.alert"))) Queue(reason);
                if(interrupted) Queue("monitor-stopped");
                if(conflict!=null && snapshot!=null) Queue("contradictory-inventory");
                if(decision.Alert!=null) Queue(decision.Alert);
                if(now>=lease.Plan.Deadline && decision.Action!=RecoveryAction.Closed) Queue("deadline");
                if(decision.Action==RecoveryAction.Closed && (deliveries.Count!=0 || routes.ReportClosure)) Queue("closed");
                void Queue(string reason)
                {
                    if (deliveries.Any(d=>d.Body.Reason==reason)) return;
                    // A conflict can be discovered together with the next clean scan.
                    // Dating the warning to that scan would invalidate the closure proof.
                    var priorConflict = reason=="contradictory-inventory" && conflict!=null &&
                        fresh && snapshot!.Resources.Length==0 && snapshot.At>conflict.At;
                    deliveries.Add(new(new(key.Id,key.Run,key.Scope.Region,reason,now,
                        (int)Math.Clamp((now-lease.Submitted).TotalSeconds,0,int.MaxValue),
                        fresh && !priorConflict ? snapshot!.Resources.Select(r=>r.Kind).Distinct().ToArray() : ["Unknown"],
                        priorConflict ? conflict!.At : fresh ? snapshot!.At : null,
                        reason=="closed" && routes.ReportClosure ? decision.State.FirstEmpty : null)));
                }
                journal=new(lease,now,decision,deliveries,baseline);
                Save(path,journal);
            }
            if (supervised) Console.WriteLine("tick");
            for(int n=0;n<journal.Deliveries.Count;n++)
            {
                var item=journal.Deliveries[n];
                if(item.Admin && item.Webhook) continue;
                var updated=await Deliver(item,routes);
                if(updated!=item)
                {
                    journal.Deliveries[n]=updated;
                    Save(path,journal);
                }
            }
            bool sent=journal.Deliveries.All(d=>d.Admin && d.Webhook);
            if (once || sent && journal.Decision.Action==RecoveryAction.Closed)
                return sent ? 0 : 3;
        } while(await timer.WaitForNextTickAsync());
        return 0;
    }
}
