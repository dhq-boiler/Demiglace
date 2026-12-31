using System.Text.Json;

record CloudDemand(int Count, DateTimeOffset Deadline, string Windows, string Architecture,
    int Cpu, int MemoryMiB, bool Gpu, bool Debugger, bool CloudAllowed, string? Manual,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    string? WorkloadDigest=null);
record TrialLedger(DateOnly Month, decimal? Settled, decimal? Pending, decimal? Reserved,
    bool Idle, bool CleanupConfirmed);
record VmScope(string Id,string Provider,string Account,string Region,string Sku,string Image,string Purchase);
record VmFit(bool Connected,bool ApprovedRegion,bool ExportAllowed,bool Licensed,bool Tested,
    string Windows,string Architecture,int Cpu,int MemoryMiB,bool Gpu,bool Debugger,bool Interactive,
    bool Capacity,bool Quota);
record VmRate(string Source,string Currency,string Tax,DateTimeOffset AsOf,DateTimeOffset Expires,
    int? MinimumSeconds,int StepSeconds,decimal? ComputePerMinute,bool? WindowsIncluded,
    decimal? WindowsPerMinute,decimal? Software,decimal? DiskImage,decimal? IpTransfer,
    decimal? VideoTransfer,decimal? VideoStorage,decimal? Retry,decimal? Ai);
record VmOffer(VmScope Scope,VmFit Fit,VmRate Rate,string TimingSource,int Seconds,int UpperSeconds,int Priority,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    Guid? TimingAttempt=null);
record CloudInput(CloudDemand Demand,VmOffer[] Offers,TrialLedger? Ledger,DateTimeOffset FxAt,
    Dictionary<string,decimal>? YenPerUnit,string Tax,Guid? Previous);
record VmRow(string Id,string? Excluded,decimal? BilledSeconds=null,decimal? TrialYen=null,
    decimal? TotalYen=null,decimal? UpperYen=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    decimal? RequiredYen=null);
record CloudQuote(Guid Id,DateTimeOffset At,CloudInput Input,VmRow[] Rows,string? Selected,
    bool Incomplete,bool SimulationOnly,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    PublicBasis? PublicBasis=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    CapacityBasis? CapacityBasis=null);

static class CloudPricing
{
    static readonly TimeSpan Freshness=TimeSpan.FromMinutes(15);
    static bool Amount(decimal? n)=>n is >=0 and <=1_000_000_000 && decimal.Round(n.Value,8)==n;

    public static CloudQuote Compare(CloudInput input,DateTimeOffset now,PublicBasis? basis=null,CloudQuote? initial=null)
    {
        var d=input.Demand;
        var offers=input.Offers;
        if(d==null || d.Count is <1 or >10 || d.Cpu<=0 || d.MemoryMiB<=0 ||
            input.Tax is not ("included" or "excluded") ||
            offers is not {Length:>0 and <=32} || offers.Any(o=>o?.Scope==null || o.Fit==null || o.Rate==null)
            || offers.Select(o=>o.Scope.Id).Distinct().Count()!=offers.Length ||
            d.Manual!=null && !offers.Any(o=>o.Scope.Id==d.Manual)) throw new Denied(400);
        var rows=offers.Select(o=>{
            var row=Evaluate(o,input,now,basis);
            if(row.Excluded==null && initial!=null && Store.ReplacementExclusion(initial,o) is {} reason)
                return row with {Excluded=reason};
            // Preserve the amounts outside the requested scope so the premium is visible.
            if(row.Excluded==null && basis?.Assumptions.Selection is {} selection &&
                selection!=o.Scope.Provider && selection!=o.Scope.Provider+"-"+o.Scope.Region) return row with {Excluded="manual"};
            return row;
        }).ToArray();
        var chosen=offers.Zip(rows).Where(x=>x.Second.Excluded==null)
            .OrderBy(x=>x.Second.TotalYen).ThenBy(x=>x.First.Seconds).ThenBy(x=>x.First.Priority)
            .ThenBy(x=>x.Second.Id,StringComparer.Ordinal).FirstOrDefault().Second;
        return new(Guid.NewGuid(),now,input,rows,chosen?.Id,
            rows.Any(r=>r.Excluded is "price" or "expired" or "basis" or "timing"),true,basis);
    }

    static VmRow Evaluate(VmOffer o,CloudInput input,DateTimeOffset now,PublicBasis? basis)
    {
        var d=input.Demand;
        var s=o.Scope;
        var f=o.Fit;
        var q=o.Rate;
        VmRow Reject(string reason)=>new(s.Id,reason);
        if(!d.CloudAllowed) return Reject("local");
        if(d.Manual!=null && d.Manual!=s.Id) return Reject("manual");
        if(basis==null)
        {
            if(s.Provider is not ("aws" or "azure" or "gcp") || s.Account!="demiglace-trial"
                || !f.Connected || !f.ApprovedRegion || !f.ExportAllowed || !f.Licensed) return Reject("scope");
            if(!f.Tested) return Reject("unverified");
        }
        else if(!basis.Meters.ContainsKey(s.Id)) return Reject("price");
        if(s.Purchase!="onDemand" || q.Retry>0) return Reject("policy");
        if(f.Windows!=d.Windows || f.Architecture!=d.Architecture || f.Cpu<d.Cpu ||
            f.MemoryMiB<d.MemoryMiB || basis==null && !f.Interactive || d.Debugger && !f.Debugger) return Reject("capability");
        if(d.Gpu && !f.Gpu) return Reject("gpu");
        if(basis==null && (!f.Quota || !f.Capacity)) return Reject("capacity");
        if(o.TimingSource is not ("measured" or "assumption") ||
            (o.TimingSource=="measured")!=o.TimingAttempt.HasValue || o.Seconds<=0 ||
            o.UpperSeconds<o.Seconds) return Reject("timing");
        if(o.UpperSeconds>1800 || (d.Deadline-now).TotalSeconds<o.UpperSeconds*d.Count) return Reject("deadline");
        if(q.AsOf>now || q.Expires<=now || q.Expires-q.AsOf>Freshness) return Reject("expired");
        if(input.FxAt>now || now-input.FxAt>=Freshness || q.Tax!=input.Tax ||
            input.YenPerUnit==null || !input.YenPerUnit.TryGetValue(q.Currency,out var fx) ||
            !Amount(fx) || fx<=0 || q.Currency=="JPY" && fx!=1) return Reject("basis");
        decimal?[] extras=[q.Software,q.DiskImage,q.IpTransfer,q.VideoTransfer,q.VideoStorage,q.Retry,q.Ai];
        if(q.MinimumSeconds is null or <0 or >86400 || q.StepSeconds is <=0 or >86400 ||
            basis==null && (!Amount(q.ComputePerMinute) || q.ComputePerMinute<=0) || q.WindowsIncluded==null ||
            q.WindowsIncluded==false && !Amount(q.WindowsPerMinute) || extras.Any(v=>!Amount(v)))
            return Reject("price");
        decimal Bill(int seconds)=>decimal.Ceiling((decimal)Math.Max(seconds,q.MinimumSeconds.Value)/q.StepSeconds)*q.StepSeconds;
        // Dividing per trial first can leave a repeating decimal in an otherwise exact total.
        var period=basis==null?60m:3600m;
        var rate=basis==null
            ? q.ComputePerMinute!.Value+(q.WindowsIncluded.Value?0:q.WindowsPerMinute!.Value)
            : basis.Meters[s.Id].Hourly;
        var tax=basis==null?1m:1+basis.Assumptions.TaxPercent!.Value/100;
        var fixedCost=extras.Sum()!.Value*period;
        decimal Cost(int seconds,int count)=>(rate*Bill(seconds)+fixedCost)*count*fx*tax/period;
        var trial=Cost(o.Seconds,1);
        var total=Cost(o.Seconds,d.Count);
        var upper=Cost(o.UpperSeconds,d.Count);
        // Each attempt has its own whole-yen hold. Rounding their sum would understate the monthly budget.
        var required=decimal.Ceiling(Cost(o.UpperSeconds,1))*d.Count;
        var ledger=input.Ledger;
        var month=Store.TrialMonth(now);
        string? reason=null;
        if(ledger==null || ledger.Month!=month
            || !Amount(ledger.Settled) || !Amount(ledger.Pending) || !Amount(ledger.Reserved)) reason="ledger";
        else if(!ledger.Idle || !ledger.CleanupConfirmed) reason="busy";
        // All serial runs draw from one ledger. Midnight already belongs to the next budget.
        else if(Store.TrialMonth(now.AddSeconds(o.UpperSeconds*d.Count))!=month) reason="monthBoundary";
        else if(required>500*d.Count) reason="trialCap";
        else if(ledger.Settled+ledger.Pending+ledger.Reserved+required>3000) reason="monthlyCap";
        return new(s.Id,reason,Bill(o.Seconds),trial,total,upper,required);
    }
}

record QuoteSummary(Guid Id,DateTimeOffset At,string? Selected,decimal? TotalYen,int Count,string? Provider,
    string? Selection=null,bool MonitorRequote=false);

sealed partial class Store
{
    static string QuoteKey(Guid project,Guid id)=>$"cloud/quote/{project}/{id}";

    public object QuoteHistory(Guid project,Guid actor,int? before)
    {
        RequireQuoteReader(project,actor);
        try { return VerifiedQuotePage(project,before); }
        catch(JsonException) { throw new Denied(409); }
    }

    static QuoteSummary Summarize(CloudQuote result)=>new(result.Id,result.At,result.Selected,
        result.Rows.SingleOrDefault(row=>row.Id==result.Selected)?.TotalYen,result.Input.Demand.Count,
        result.Input.Offers.SingleOrDefault(o=>o.Scope.Id==result.Selected)?.Scope.Provider,
        result.PublicBasis?.Assumptions.Selection,result.CapacityBasis!=null);

    QuoteSummary VerifySummary(Guid project,int sequence,JournalEvent entry)
    {
        var quote=Load<CloudQuote>(QuoteKey(project,entry.Target));
        if(quote?.Id!=entry.Target ||
            Hash(JsonSerializer.SerializeToUtf8Bytes(quote,JsonSerializerOptions.Web))!=entry.Outcome)
            throw new Denied(409);
        var summary=Summarize(quote);
        if(Load<QuoteSummary>($"cloud/history/{project}/{sequence}")!=summary)throw new Denied(409);
        return summary;
    }

    object VerifiedQuotePage(Guid project,int? before)
    {
        var key=$"cloud/history/{project}";
        int total=Count(key);
        if(before is <=0) throw new Denied(400);
        int end=before-1??total;
        if(total<0)throw new Denied(409);
        int start=Math.Max(0,end-12);
        var items=new List<QuoteSummary>();
        var head=Head(project);
        int remaining=total;
        foreach(var row in VerifiedJournal(project,head,head.Sequence,simulationsOnly:true))
        {
            if(remaining==0)throw new Denied(409);
            int i=remaining--;
            if(i>end || i<=start)continue;
            items.Add(VerifySummary(project,i,row.Entry));
        }
        if(remaining!=0)throw new Denied(409);
        if(before>total)throw new Denied(400);
        return new {items,total,next=start>0 ? start+1 : (int?)null};
    }

    void RequireQuoteReader(Guid project,Guid actor)
    {
        var member=Find(project,actor).Members[actor];
        if(!member.Allows("manage") && !member.Allows("audit")) throw new Denied(403);
    }

    public CloudQuote ReadQuote(Guid project,Guid actor,Guid id)
    {
        RequireQuoteReader(project,actor);
        return VerifiedQuote(project,id,404);
    }

    CloudQuote VerifiedQuote(Guid project,Guid id,int missing=409)
    {
        try
        {
            var quote=Load<CloudQuote>(QuoteKey(project,id))??throw new Denied(missing);
            var head=Head(project);
            var created=VerifiedJournal(project,head,head.Sequence,id,simulationsOnly:true).FirstOrDefault();
            // Recomputing the winner cannot detect changed inputs that still select the same VM.
            if(quote.Id!=id || created==null ||
                Hash(JsonSerializer.SerializeToUtf8Bytes(quote,JsonSerializerOptions.Web))!=created.Entry.Outcome)
                throw new Denied(409);
            return quote;
        }
        catch(JsonException) { throw new Denied(409); }
    }

    static bool SameMachine(CloudQuote source,VmOffer offer)
    {
        // Capacity, quota and permissions vary independently of the machine that was measured.
        var prior=source.Input.Offers.SingleOrDefault(o=>o.Scope==offer.Scope)?.Fit;
        var fit=offer.Fit;
        return prior!=null && prior.Windows==fit.Windows && prior.Architecture==fit.Architecture &&
            prior.Cpu==fit.Cpu && prior.MemoryMiB==fit.MemoryMiB && prior.Gpu==fit.Gpu &&
            prior.Debugger==fit.Debugger && prior.Interactive==fit.Interactive;
    }

    internal static string? ReplacementExclusion(CloudQuote initial,VmOffer offer)
    {
        if(!initial.Rows.Any(r=>r.Id==offer.Scope.Id && r.Excluded==null))return "initiallyIneligible";
        return SameMachine(initial,offer)?null:"machineChanged";
    }

    VmOffer ResolveTiming(Guid project,Guid actor,CloudDemand demand,VmOffer offer,DateTimeOffset now)
    {
        if(offer.TimingSource!="measured")
            return offer.TimingAttempt==null ? offer : throw new Denied(400);
        if(offer.TimingAttempt is not Guid id || id==Guid.Empty || demand.WorkloadDigest==null)
            throw new Denied(400);
        var trial=ReadRehearsal(project,actor,id);
        if(!trial.SimulationOnly || trial.MonitorRun==null || trial.Scope!=offer.Scope ||
            trial.State is not ("pending" or "settled") || trial.Refresh is not Guid refresh ||
            trial.SubmittedAt is not {} start || trial.ConfirmedAt is not {} end || end<=start || end>now)
            throw new Denied(409);
        var source=ReadQuote(project,actor,refresh);
        var previous=source.Input.Demand;
        // Count, deadline and manual selection do not change the per-run workload.
        if(source.Selected!=offer.Scope.Id || !SameMachine(source,offer) ||
            previous.WorkloadDigest!=demand.WorkloadDigest ||
            previous.Windows!=demand.Windows || previous.Architecture!=demand.Architecture ||
            previous.Cpu!=demand.Cpu || previous.MemoryMiB!=demand.MemoryMiB ||
            previous.Gpu!=demand.Gpu || previous.Debugger!=demand.Debugger)
            throw new Denied(409);
        var seconds=(int)Math.Ceiling((end-start).TotalSeconds);
        return offer with {Seconds=seconds};
    }

    public CloudQuote Quote(Guid project,Guid actor,CloudInput input,
        (CapacityBasis Basis,CloudQuote Initial)? replacement=null)
    {
        Require(project,actor,"manage");
        if(input.Demand==null || !RefToken(input.Demand.Windows) || !RefToken(input.Demand.Architecture)
            || input.YenPerUnit?.Count>32 || input.YenPerUnit?.Keys.Any(k=>!RefToken(k))==true
            || input.Demand.WorkloadDigest is {} digest && (digest.Length!=64 || digest.Any(c=>!char.IsAsciiHexDigitLower(c)))
            || input.Offers is not {Length:>0 and <=32} || input.Offers.Any(o=>o?.Scope==null || o.Fit==null || o.Rate==null ||
                new[]{o.Scope.Id,o.Scope.Region,o.Scope.Provider,o.Scope.Account,o.Scope.Sku,o.Scope.Image,
                    o.Scope.Purchase,o.Fit.Windows,o.Fit.Architecture,o.Rate.Source,o.Rate.Currency,
                    o.Rate.Tax,o.TimingSource}.Any(x=>!RefToken(x)))) throw new Denied(400);
        var now=DateTimeOffset.UtcNow;
        input=input with {Offers=input.Offers.Select(o=>ResolveTiming(project,actor,input.Demand,o,now)).ToArray()};
        var result=CloudPricing.Compare(input,now,initial:replacement?.Initial);
        if(input.Previous is Guid previous)
        {
            var prior=ReadQuote(project,actor,previous);
            if(prior.PublicBasis!=null) throw new Denied(409);
            var old=prior.Input;
            if(old.Demand!=input.Demand || old.Tax!=input.Tax || old.Offers.Length!=input.Offers.Length ||
                input.Offers.Any(o=>!old.Offers.Any(p=>p.Scope==o.Scope && p.Priority==o.Priority)))
                throw new Denied(409);
        }
        return SaveQuote(project,actor,result with {CapacityBasis=replacement?.Basis});
    }

    CloudQuote SaveQuote(Guid project,Guid actor,CloudQuote result)
    {
        var bytes=JsonSerializer.SerializeToUtf8Bytes(result,JsonSerializerOptions.Web);
        Save(QuoteKey(project,result.Id),result);
        IndexConfirmation(project,actor,result);
        string key=$"cloud/history/{project}";
        int sequence=checked(Count(key)+1);
        Save(key,new IssueCount(sequence));
        Save($"{key}/{sequence}",Summarize(result));
        Log(project,actor,"cloud.simulate",result.Id,Hash(bytes));
        return result;
    }
}
