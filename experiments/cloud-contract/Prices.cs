namespace Demiglace.Cloud;

public sealed record Estimate(string Id, Scope Scope, string Sku, string WindowsImage,
    Purchase Purchase, DateTimeOffset AsOf, DateTimeOffset Expires, string Basis,
    decimal? YenPerMinute, int Seconds, int MinimumSeconds, int BillingStepSeconds,
    bool WindowsIncluded, decimal? Windows, decimal? Storage, decimal? TransferAndIp,
    decimal? OtherSoftware, decimal? RetryAndAi, int Priority);

public sealed record Eligibility(bool Allowed, bool Compatible, bool Gpu, bool Interactive,
    bool Capacity, bool LocalOnly, bool SpotApproved, bool SafeRepeat);
public sealed record Candidate(Estimate Price, Eligibility Fit);
public sealed record Ranking(Estimate Price, decimal? Total, string? Excluded);
public sealed record Comparison(Ranking? Best, Ranking[] Rows, bool Incomplete);

public static class Prices
{
    public static Comparison Compare(IEnumerable<Candidate> candidates, DateTimeOffset now,
        string basis, DateTimeOffset deadline, bool requiresGpu)
    {
        var rows = candidates.Select(c => Evaluate(c,now,basis,deadline,requiresGpu)).ToArray();
        var best = rows.Where(r => r.Excluded == null).OrderBy(r => r.Total)
            .ThenBy(r => r.Price.Seconds).ThenBy(r => r.Price.Priority)
            .ThenBy(r => r.Price.Id,StringComparer.Ordinal).FirstOrDefault();
        return new(best,rows,rows.Any(r => r.Excluded is "price" or "basis" or "expired"));
    }

    private static Ranking Evaluate(Candidate candidate, DateTimeOffset now, string basis,
        DateTimeOffset deadline, bool requiresGpu)
    {
        var (q,f) = candidate;
        Ranking Reject(string reason) => new(q,null,reason);
        if (f.LocalOnly) return Reject("local");
        if (!f.Allowed || q.Scope.Provider is not (Provider.Aws or Provider.Azure or Provider.Google)
            || new[] {q.Scope.AccountRef,q.Scope.Region,q.Sku,q.WindowsImage,q.Id}.Any(string.IsNullOrWhiteSpace))
            return Reject("scope");
        if (!f.Compatible || !f.Interactive) return Reject("capability");
        if (requiresGpu && !f.Gpu) return Reject("gpu");
        if (!f.Capacity) return Reject("capacity");
        if (q.Purchase != Purchase.OnDemand &&
            !(q.Purchase == Purchase.Spot && f.SpotApproved && f.SafeRepeat))
            return Reject("purchase");
        if (q.Seconds <= 0 || q.Seconds > (deadline-now).TotalSeconds) return Reject("deadline");
        if (q.AsOf > now || q.Expires <= now) return Reject("expired");
        if (string.IsNullOrWhiteSpace(basis) || q.Basis != basis) return Reject("basis");
        if (q.BillingStepSeconds <= 0 || q.MinimumSeconds < 0 || q.YenPerMinute is null or <= 0 ||
            new[] { q.Storage, q.TransferAndIp, q.OtherSoftware, q.RetryAndAi }.Any(x => x is null or < 0)
            || (!q.WindowsIncluded && q.Windows is null or < 0))
            return Reject("price");
        decimal step = q.BillingStepSeconds;
        var seconds = decimal.Ceiling(Math.Max(q.Seconds,q.MinimumSeconds)/step)*step;
        try
        {
            var total = q.YenPerMinute*seconds/60 + (q.WindowsIncluded ? 0 : q.Windows)
                + q.Storage + q.TransferAndIp + q.OtherSoftware + q.RetryAndAi;
            return new(q,total,null);
        }
        catch (OverflowException) { return Reject("price"); }
    }
}
