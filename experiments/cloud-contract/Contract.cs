namespace Demiglace.Cloud;

public enum Provider { Unspecified, Aws, Azure, Google }
public enum Purchase { Unspecified, OnDemand, Spot }
public enum ResourceKind { Unknown, Vm, Disk, NetworkInterface, Address, Snapshot, Other }
public enum Presence { Unknown, Present, ConfirmedAbsent }
public enum Evidence { Missing, Uploading, Stored, Failed }
public enum Next { Hold, DispatchOnce, Reconcile, Run, Collect, Reclaim, Alert, Closed }

public sealed record Scope(Provider Provider, string AccountRef, string Region, string Zone);
public sealed record Attempt(Guid Project, Guid Run, Guid Id, Scope Scope);
public sealed record Plan(Attempt Key, string Sku, Purchase Purchase, string ImageId,
    string RecipeDigest, string ArtifactDigest, string SymbolDigest, string PolicyDigest,
    string QuoteId, DateTimeOffset QuoteExpires, DateTimeOffset Deadline);
public sealed record Resource(string Id, ResourceKind Kind, Attempt? Owner);
public sealed record Observation(Presence Presence, bool CompleteInventory, bool CreationSettled,
    IReadOnlyList<Resource> Resources, bool GuestReady = false);
public sealed record Receipt(string? OperationRef, string? ErrorCode);

public interface IWindowsFleet
{
    Provider Provider { get; }
    Task<Receipt> CreateAsync(Plan plan, CancellationToken token);
    Task<Observation> InspectAsync(Attempt key, string? operationRef, CancellationToken token);
    Task<Receipt> ReclaimAsync(Attempt key, Resource resource, CancellationToken token);
}

public sealed record State(bool Dispatched = false, bool Authorized = false,
    bool Stop = false, bool Finished = false, Evidence Evidence = Evidence.Missing,
    bool Reclaiming = false, bool Overdue = false);

public static class Lifecycle
{
    public static Next Decide(Plan plan, State state, Observation observed, DateTimeOffset now)
    {
        var key = plan.Key;
        var expired = now >= plan.Deadline;
        if (!state.Dispatched)
        {
            var valid = key.Project != Guid.Empty && key.Run != Guid.Empty && key.Id != Guid.Empty &&
                key.Scope.Provider is Provider.Aws or Provider.Azure or Provider.Google &&
                plan.Purchase is Purchase.OnDemand or Purchase.Spot &&
                !new[] { key.Scope.AccountRef, key.Scope.Region, plan.Sku, plan.ImageId,
                    plan.RecipeDigest, plan.ArtifactDigest, plan.SymbolDigest, plan.PolicyDigest,
                    plan.QuoteId }.Any(string.IsNullOrWhiteSpace);
            return valid && state.Authorized && !expired && now < plan.QuoteExpires &&
                !state.Stop && !state.Finished && !state.Reclaiming && !state.Overdue
                ? Next.DispatchOnce : Next.Hold;
        }

        if (observed.Presence == Presence.ConfirmedAbsent && observed.CompleteInventory &&
            observed.CreationSettled && observed.Resources.Count == 0)
            return Next.Closed;

        if (state.Overdue || observed.Resources.Any(r => r.Owner != key ||
            string.IsNullOrWhiteSpace(r.Id) || r.Kind is not (ResourceKind.Vm or ResourceKind.Disk or ResourceKind.NetworkInterface or
                ResourceKind.Address or ResourceKind.Snapshot)))
            return Next.Alert;

        if (observed.Presence != Presence.Present || !observed.CompleteInventory ||
            !observed.CreationSettled || observed.Resources.Count == 0)
            return expired ? Next.Alert : Next.Reconcile;

        var vms = observed.Resources.Count(r => r.Kind == ResourceKind.Vm);
        if (vms > 1) return Next.Alert;
        if (expired || state.Reclaiming || !state.Authorized || vms == 0)
            return Next.Reclaim;
        if (state.Stop || state.Finished)
            return state.Evidence is Evidence.Stored or Evidence.Failed ? Next.Reclaim : Next.Collect;

        return observed.GuestReady ? Next.Run : Next.Reconcile;
    }
}

public sealed record DebugOutput(Guid RunId, int Pid, long SinceUnixMs, int Limit)
{
    public bool Allowed(Guid currentRun, int session, int targetSession, int boundPid) =>
        currentRun != Guid.Empty && RunId == currentRun && session > 0 && session == targetSession &&
        Pid > 0 && Pid == boundPid && SinceUnixMs >= 0 && Limit is >= 1 and <= 200;
}

public static class Diagnostics
{
    public const string Name = "get_debug_output";

    public static string RelativePath(DebugOutput request, Guid run, int session, int targetSession, int pid)
    {
        if (!request.Allowed(run, session, targetSession, pid))
            throw new InvalidOperationException("Diagnostic scope mismatch");
        return FormattableString.Invariant($"api/desktop/diag/debug-output?pid={request.Pid}&sinceUnixMs={request.SinceUnixMs}&limit={request.Limit}");
    }
}
