using System.Text.Json;
using Demiglace.Cloud;

namespace Demiglace.AwsPoc;

internal static partial class Watcher
{
    sealed record Pulse(Guid Attempt, Guid Run, DateTimeOffset At, bool Closed);
    sealed record Observation(Lease Lease, DateTimeOffset Last, bool Closed, Delivery? Alarm);

    public static Budget GuardCleanup(string directory, Guid expectedAttempt, Budget ledger)
    {
        if (ledger.UnresolvedResources) return ledger;
        try
        {
            var (lease,_)=Config(directory);
            var state=Read<Observation>(Path.Combine(directory,"observer.json"));
            var pulse=Read<Pulse>(Path.Combine(directory,"pulse.json"));
            if (lease.Plan.Key.Id==expectedAttempt && state.Lease==lease &&
                state.Closed && state.Alarm is null && state.Last>lease.Submitted &&
                state.Last<=DateTimeOffset.UtcNow && pulse==new Pulse(expectedAttempt,lease.Plan.Key.Run,state.Last,true))
                return ledger;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException
            or InvalidDataException or ArgumentException)
        {
            // Missing or unreadable evidence cannot lift the cleanup hold.
        }
        return ledger with { UnresolvedResources=true };
    }

    public static Action<bool> Publisher(string directory)
    {
        var (lease,_)=Config(directory);
        var key=lease.Plan.Key;
        return closed=>Save(Path.Combine(directory,"pulse.json"),
            new Pulse(key.Id,key.Run,DateTimeOffset.UtcNow,closed));
    }

    public static async Task<int> Observe(string directory, bool once)
    {
        string FileAt(string name)=>Path.Combine(directory,name);
        using var gate=new FileStream(FileAt("observer.lock"),FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None);
        using var timer=new PeriodicTimer(TimeSpan.FromSeconds(5));
        do
        {
            var result=await Check(directory);
            if (once || result.Finished) return result.Code;
        } while (await timer.WaitForNextTickAsync());
        return 2;
    }

    static async Task<(int Code,bool Finished)> Check(string directory)
    {
        string FileAt(string name)=>Path.Combine(directory,name);
        var (lease,routes)=Config(directory);
        var key=lease.Plan.Key;
        var path=FileAt("observer.json");
        var now=DateTimeOffset.UtcNow;
        var state=File.Exists(path) ? Read<Observation>(path) : new(lease,lease.Submitted,false,null);
        if (state.Lease!=lease || state.Last<lease.Submitted || state.Last>now)
            throw new InvalidDataException();
        Pulse? pulse=null;
        try { pulse=Read<Pulse>(FileAt("pulse.json")); }
        catch(Exception ex) when(ex is IOException or UnauthorizedAccessException or JsonException or InvalidDataException)
        {
            // Missing reports must not reset the last confirmed timestamp.
        }
        if (!state.Closed && pulse!=null && pulse.Attempt==key.Id && pulse.Run==key.Run &&
            pulse.At>state.Last && pulse.At<=now && now-pulse.At<Recovery.Poll*2)
            state=state with {Last=pulse.At,Closed=pulse.Closed};
        if (!state.Closed && state.Alarm==null && now-state.Last>=Recovery.Poll*2)
            state=state with {Alarm=new(new(key.Id,key.Run,key.Scope.Region,"monitor-unreachable",now,
                (int)Math.Clamp((now-lease.Submitted).TotalSeconds,0,int.MaxValue),["Unknown"],null))};
        Save(path,state);
        if (state.Alarm is not {} alarm) return (0,state.Closed);
        var admin=alarm.Admin ? Task.FromResult(true) : Send(routes.Admin,alarm.Body);
        var webhook=alarm.Webhook ? Task.FromResult(true) : Send(routes.Webhook,alarm.Body);
        var sent=alarm with {Admin=await admin,Webhook=await webhook};
        if (sent!=alarm) Save(path,state with {Alarm=sent});
        // An incident remains latched even if the transport starts working again.
        return sent.Admin && sent.Webhook ? (4,true) : (3,false);
    }
}
