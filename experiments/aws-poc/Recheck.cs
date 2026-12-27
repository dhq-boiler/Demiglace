using System.Text.Json;
using Demiglace.Cloud;

namespace Demiglace.AwsPoc;

internal static partial class Watcher
{
    internal static bool Recheck(string directory, string input)
    {
        var lease=Read<Lease>(Path.Combine(directory,"lease.json"));
        var journal=Read<Journal>(Path.Combine(directory,"journal.json"));
        var snapshot=JsonSerializer.Deserialize<Snapshot>(input,Json) ?? throw new InvalidDataException();
        var now=DateTimeOffset.UtcNow;
        var prior=journal.Decision;
        if (journal.Lease!=lease || lease.Rejected || lease.Plan.Purchase!=Purchase.OnDemand ||
            prior.Action is not (RecoveryAction.Terminate or RecoveryAction.DeleteDisk) ||
            !prior.State.Draining || prior.Target==null || journal.At<lease.Submitted ||
            snapshot.At<journal.At || now-journal.At>=Recovery.Poll) return false;

        var current=Recovery.Tick(lease,prior.State,snapshot.Convert(),now,now);
        if (current.Action!=prior.Action || current.Target!=prior.Target) return false;
        // Termination can also remove attached resources. All three bindings must still be visible.
        if (prior.Action==RecoveryAction.Terminate &&
            (snapshot.Resources.Length!=3 ||
             !snapshot.Resources.Any(r=>r.Kind=="Disk" && r.State=="in-use" && r.Attached))) return false;
        if (prior.Action==RecoveryAction.DeleteDisk && snapshot.Resources.Length!=1) return false;

        Console.WriteLine(JsonSerializer.Serialize(new {current.Action,current.Target},Json));
        return true;
    }
}
