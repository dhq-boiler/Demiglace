using Amazon.EC2;
using Demiglace.Cloud;

namespace Demiglace.AwsPoc;

internal enum RecoveryAction { Monitor, Inspect, Terminate, DeleteDisk, Escalate, Closed }
internal sealed record Lease(Plan Plan, string Account, DateTimeOffset Submitted,
    string? InstanceId, string? RootDiskId, string? PrimaryNicId, bool Rejected = false);
internal sealed record Scan(Attempt Key, string Account, DateTimeOffset At, Inventory Inventory, bool InstanceGone);
internal sealed record Watch(Attempt Key, bool Draining = false, DateTimeOffset? FirstEmpty = null);
internal sealed record Decision(Watch State, RecoveryAction Action, string? Target, string? Alert);

internal static class Recovery
{
    public static readonly TimeSpan Poll = TimeSpan.FromSeconds(30);
    public static readonly TimeSpan Reserve = TimeSpan.FromMinutes(5);

    public static Decision Tick(Lease lease, Watch previous, Scan? scan, DateTimeOffset now,
        DateTimeOffset heartbeat, bool stop = false, bool cleanupFailed = false)
    {
        var plan = lease.Plan;
        var key = plan.Key;
        var late = now >= plan.Deadline;
        bool lost = heartbeat > now || now - heartbeat >= Poll * 2;
        var drain = previous.Draining || stop || lost || cleanupFailed || now >= plan.Deadline - Reserve;
        string? warning = late ? "deadline" : cleanupFailed ? "cleanup-failed" : lost ? "heartbeat" : null;
        Decision Block(string reason) => new(new(key,true),RecoveryAction.Escalate,null,reason);
        Decision Again() => new(new(key,drain),RecoveryAction.Inspect,null,warning);
        if (previous.Key != key || key.Scope.Provider != Provider.Aws || key.Scope.AccountRef != TrialPolicy.TrialAlias ||
            key.Project == Guid.Empty || key.Id == Guid.Empty || key.Run == Guid.Empty ||
            string.IsNullOrWhiteSpace(lease.Account) || string.IsNullOrWhiteSpace(key.Scope.Region) ||
            lease.Submitted > now || plan.Deadline <= lease.Submitted ||
            plan.Deadline - lease.Submitted > TrialPolicy.Duration)
            return Block("invalid-lease");
        if (scan == null) return Again();
        if (scan.Key != key || scan.Account != lease.Account) return Block("scope");
        if (scan.At < lease.Submitted || scan.At > now || now - scan.At >= Poll) return Again();
        var inventory = scan.Inventory;
        var obs = Ec2Probe.Inspect(plan,inventory);
        if (!obs.CompleteInventory || !obs.CreationSettled) return Again();
        if (lease.Rejected && (lease.InstanceId != null || lease.PrimaryNicId != null || lease.RootDiskId != null ||
            obs.Resources.Count != 0)) return Block("conflicting-rejection");
        if (!lease.Rejected && (string.IsNullOrWhiteSpace(lease.InstanceId) ||
            string.IsNullOrWhiteSpace(lease.RootDiskId) || string.IsNullOrWhiteSpace(lease.PrimaryNicId)))
            return Block("unbound");
        if (obs.Resources.Select(r => r.Kind).Distinct().Count() != obs.Resources.Count ||
            obs.Resources.Any(r => r.Owner != key || string.IsNullOrWhiteSpace(r.Id) ||
                r.Id != (r.Kind switch
                {
                    ResourceKind.Vm => lease.InstanceId,
                    ResourceKind.Disk => lease.RootDiskId,
                    ResourceKind.NetworkInterface => lease.PrimaryNicId,
                    _ => null
                })))
            return Block("ownership");

        bool vmPresent = obs.Resources.Any(r => r.Kind == ResourceKind.Vm);
        if (vmPresent && scan.InstanceGone) return Block("contradictory-inventory");
        if (!vmPresent && !lease.Rejected && !scan.InstanceGone) return Again();

        if (obs.Presence == Presence.ConfirmedAbsent)
        {
            if (previous.FirstEmpty is { } first && first >= lease.Submitted && scan.At - first >= Poll)
                return new(new(key,true,first),RecoveryAction.Closed,null,warning);
            return new(new(key,true,previous.FirstEmpty is { } prior && prior >= lease.Submitted && prior <= scan.At
                ? prior : scan.At),RecoveryAction.Inspect,null,warning);
        }
        if (vmPresent)
        {
            var vm = inventory.Instances.Reservations.SelectMany(r => r.Instances)
                .Single(v => v.State?.Name != InstanceStateName.Terminated);
            if (vm.State?.Name == null) return Block("unknown-vm-state");
            if (vm.State.Name == InstanceStateName.ShuttingDown)
                return new(new(key,true),RecoveryAction.Inspect,null,warning);
            if (!drain && (vm.State.Name == InstanceStateName.Pending || vm.State.Name == InstanceStateName.Running))
                return new(new(key),RecoveryAction.Monitor,null,null);
            return new(new(key,true),RecoveryAction.Terminate,lease.InstanceId,warning);
        }

        var disk = inventory.Disks.Volumes.SingleOrDefault();
        if (disk?.State == VolumeState.Available && disk.Attachments is { Count: 0 })
            return new(new(key,true),RecoveryAction.DeleteDisk,lease.RootDiskId,warning);
        return new(new(key,true),RecoveryAction.Inspect,null,warning);
    }
}
