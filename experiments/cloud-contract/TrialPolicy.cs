namespace Demiglace.Cloud;

[Flags]
public enum Payload
{
    None = 0, SyntheticFixture = 1, Binary = 2, Symbols = 4, TargetVideo = 8,
    SanitizedLog = 16, TargetImage = 32, Source = 64, Audio = 128, Variables = 256
}

public sealed record TrialRequest(Plan Plan, Payload Upload, Payload Return, decimal ReserveYen, string AccountId, int Retry = 0);
public sealed record Approval(TrialRequest Request, string ApproverRef, string CleanupOwnerRef,
    string WindowsLicenseRef, string AccountId, string RegionClearanceRef, DateTimeOffset ApprovedAt,
    DateTimeOffset ValidUntil);
public sealed record Budget(DateOnly Month, decimal SettledYen, decimal PendingYen,
    decimal ReservedYen, int Active, bool UnresolvedResources = false);

public enum Block
{
    None, NotApproved, ScopeMismatch, License, Transfer, Deadline, Quote,
    BudgetUnknown, TrialCap, MonthlyCap, Busy, Cleanup, InvalidPlan
}

public static class TrialPolicy
{
    public static readonly TimeSpan Duration = TimeSpan.FromMinutes(30);
    public const decimal TrialCap = 500m;
    public const decimal MonthlyCap = 3000m;
    public const string TrialAlias = "demiglace-trial";
    private static readonly TimeSpan Japan = TimeSpan.FromHours(9);

    public static DateOnly Month(DateTimeOffset instant)
    {
        var local = instant.ToOffset(Japan);
        return new DateOnly(local.Year,local.Month,1);
    }
    public static Block Preflight(TrialRequest request, Approval? approval, Budget? ledger,
        Candidate candidate, DateTimeOffset now, string basis, bool requiresGpu)
    {
        var denied = Check(request,approval,ledger,now);
        if (denied != Block.None) return denied;
        var q = candidate.Price;
        var plan = request.Plan;
        if (q.Id != plan.QuoteId || q.Scope != plan.Key.Scope || q.Sku != plan.Sku ||
            q.WindowsImage != plan.ImageId || q.Purchase != plan.Purchase ||
            q.Expires != plan.QuoteExpires || q.Expires - q.AsOf > TimeSpan.FromMinutes(15))
            return Block.Quote;
        var result = Prices.Compare([candidate],now,basis,plan.Deadline,requiresGpu);
        return result.Best?.Total is decimal cost && cost <= request.ReserveYen ? Block.None : Block.Quote;
    }

    internal static Block Check(TrialRequest request, Approval? approval, Budget? ledger,
        DateTimeOffset now)
    {
        if (approval is null || approval.Request != request || string.IsNullOrWhiteSpace(approval.ApproverRef)
            || approval.ApprovedAt > now || approval.ValidUntil <= now)
            return Block.NotApproved;
        var plan = request.Plan;
        var scope = plan.Key.Scope;
        if (approval.CleanupOwnerRef != "project-owner") return Block.Cleanup;
        if (string.IsNullOrWhiteSpace(approval.WindowsLicenseRef)) return Block.License;
        if (string.IsNullOrWhiteSpace(approval.AccountId) ||
            approval.AccountId != request.AccountId || approval.AccountId == TrialAlias ||
            string.IsNullOrWhiteSpace(approval.RegionClearanceRef) ||
            string.IsNullOrWhiteSpace(scope.Region) || scope.Region == "*" ||
            scope.AccountRef != TrialAlias ||
            plan.Purchase != Purchase.OnDemand || request.Retry != 0)
            return Block.ScopeMismatch;

        const Payload upload = Payload.SyntheticFixture | Payload.Binary | Payload.Symbols;
        const Payload download = Payload.TargetVideo | Payload.TargetImage | Payload.SanitizedLog;
        if ((request.Upload & ~upload) != 0 || (request.Return & ~download) != 0 ||
            !request.Upload.HasFlag(Payload.SyntheticFixture | Payload.Binary) || request.Return == Payload.None)
            return Block.Transfer;

        if (plan.Deadline <= now || plan.Deadline > approval.ValidUntil ||
            plan.Deadline - now > Duration || Month(now) != Month(plan.Deadline))
            return Block.Deadline;
        if (plan.QuoteExpires <= now || plan.QuoteExpires - now > TimeSpan.FromMinutes(15))
            return Block.Quote;
        if (Lifecycle.Decide(plan,new State(Authorized:true),
                new Observation(Presence.Unknown,false,false,[]),now) != Next.DispatchOnce)
            return Block.InvalidPlan;
        return CheckBudget(request,ledger,now);
    }
    private static Block CheckBudget(TrialRequest request, Budget? ledger, DateTimeOffset now)
    {
        if (ledger is null || ledger.Month != Month(now) || ledger.SettledYen < 0 ||
            ledger.PendingYen < 0 || ledger.ReservedYen < 0 || ledger.Active < 0)
            return Block.BudgetUnknown;
        if (ledger.UnresolvedResources) return Block.Cleanup;
        if (ledger.Active != 0) return Block.Busy;
        if (request.ReserveYen <= 0 || request.ReserveYen > TrialCap) return Block.TrialCap;
        decimal available = MonthlyCap;
        foreach (var cost in new[] {ledger.SettledYen,ledger.PendingYen,ledger.ReservedYen})
        {
            if (cost > available) return Block.MonthlyCap;
            available -= cost;
        }
        return decimal.Ceiling(request.ReserveYen) > available ? Block.MonthlyCap : Block.None;
    }
}
