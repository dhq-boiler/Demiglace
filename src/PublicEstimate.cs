record PublicAssumptions(int Minutes,int Count,decimal? YenPerUsd,decimal? TaxPercent,
    decimal? AwsIp,decimal? AwsTransfer,decimal? AzureTransfer,decimal? VideoStorage,decimal? Other,decimal? UsedYen,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    decimal? GcpTransfer=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    string? Selection=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    Dictionary<string,PublicTiming>? Timing=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    string[]? Priority=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    int? DeadlineMinutes=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    Dictionary<string,decimal?>? AiPerTrial=null);
record PublicTiming(int? Minutes,int? UpperMinutes);
record MeterEvidence(decimal Hourly,PublicAddon Disk,PublicAddon? Ip,Dictionary<string,PublicAddon>? Components=null);
record PublicBasis(PublicAssumptions Assumptions,Dictionary<string,MeterEvidence> Meters,
    Dictionary<string,string> CatalogStates,int DiskGiB,int MonthHours,int ResourceHours);

sealed partial class Store
{
    public CloudQuote RefreshPublicEstimate(Guid project,Guid actor,Guid previous)
    {
        Require(project,actor,"manage");
        var prior=VerifiedQuote(project,previous,404);
        if(prior.PublicBasis==null || !prior.SimulationOnly)throw new Denied(409);
        return PublicEstimate(project,actor,prior.PublicBasis.Assumptions,prior);
    }

    public CloudQuote PublicEstimate(Guid project,Guid actor,PublicAssumptions request,CloudQuote? prior=null)
    {
        Require(project,actor,"manage");
        static bool Known(string value)=>PublicRegions.Any(pair=>
            value==pair.Key || pair.Value.Any(region=>value==pair.Key+"-"+region));
        if(request.Selection is {} selected && !Known(selected)) throw new Denied(400);
        var priority=request.Priority??[];
        if(priority.Length>3 || priority.Any(id=>!Known(id)) || priority.Distinct().Count()!=priority.Length ||
            request.Timing?.Any(item=>!PublicRegions.ContainsKey(item.Key) || item.Value==null)==true)
            throw new Denied(400);
        if(request.AiPerTrial?.Any(pair=>!PublicRegions.ContainsKey(pair.Key) ||
            pair.Value is decimal cost && (cost<0 || cost>10000 || decimal.Round(cost,8)!=cost))==true)
            throw new Denied(400);
        var provider=request.Selection?.Split('-')[0];
        decimal?[] values=[request.YenPerUsd,request.TaxPercent,request.VideoStorage,request.Other,request.UsedYen];
        decimal?[] fees=[request.AwsIp,request.AwsTransfer,request.AzureTransfer,request.GcpTransfer];
        if(request.Minutes is <1 or >30 || request.Count is <1 or >10 || request.DeadlineMinutes is <1 or >300 ||
            values.Any(v=>v is null or <0 or >10000 || decimal.Round(v.Value,8)!=v) ||
            fees.Any(v=>v.HasValue && (v is <0 or >10000 || decimal.Round(v.Value,8)!=v)) ||
            (provider is null or "aws") && (request.AwsIp==null || request.AwsTransfer==null) ||
            (provider is null or "azure") && request.AzureTransfer==null ||
            request.YenPerUsd<=0 || request.TaxPercent>100)
            throw new Denied(400);

        var now=DateTimeOffset.UtcNow;
        var durations=PublicRegions.Keys.ToDictionary(name=>name,name=>{
            var timing=request.Timing?.GetValueOrDefault(name);
            int minutes=timing?.Minutes??request.Minutes;
            int upper=timing?.UpperMinutes??minutes;
            if(minutes is <1 or >30 || upper<minutes || upper>30) throw new Denied(400);
            return (Seconds:minutes*60,Upper:upper*60);
        });
        var deadline=prior?.Input.Demand.Deadline ?? (request.DeadlineMinutes is int minutesAvailable
            ? now.AddMinutes(minutesAvailable)
            : now.AddSeconds(durations.Values.Max(t=>t.Upper)*request.Count));
        var demand=new CloudDemand(request.Count,deadline,"Windows","x64",
            2,8192,false,false,true,null);
        var ledger=prior?.Input.Ledger ?? new TrialLedger(TrialMonth(now),request.UsedYen,0,0,true,true);
        var catalogs=Catalogs(now);
        // These are cost assumptions, never a claim of a working account, licence or guest.
        var basis=new PublicBasis(request,new(),catalogs.ToDictionary(x=>x.Provider,x=>x.State),128,672,1);
        var offers=new List<VmOffer>();
        foreach(var catalog in catalogs)
        {
            bool aws=catalog.Provider=="aws";
            bool google=catalog.Provider=="gcp";
            var sizes=aws ? new[]{"m6i.large","m7i.large"} : new[]{google?"e2-standard-2":"Standard_D2s_v5"};
            foreach(var row in catalog.Rows.Where(r=>sizes.Contains(r.Sku)))
            {
                var sku=row.Sku;
                var shape=PublicShape(sku);
                var fit=new VmFit(false,false,false,false,false,"Windows","x64",shape.Cpu,shape.GiB*1024,false,false,false,false,false);
                string regionKey=catalog.Provider+"-"+row.Region;
                // Preserve historical identifiers for the original three sizes.
                string id=sku=="m7i.large"?regionKey+"-m7i-large":regionKey;
                var scope=new VmScope(id,catalog.Provider,"demiglace-trial",row.Region,sku,"Windows","onDemand");
                var disk=catalog.Extras?.GetValueOrDefault(row.Region+(aws?"/gp3":google?"/disk":"/E10"));
                var ip=aws?null:catalog.Extras?.GetValueOrDefault(row.Region+(google?"/ip":"/IPv4"));
                var until=row.Until??now;
                decimal? diskCharge=null;
                if(row.UsdPerHour is decimal hourly && disk!=null && (aws || ip!=null))
                {
                    var components=google ? new[]{"cpu","ram","windows"}.ToDictionary(
                        name=>name,name=>catalog.Extras![row.Region+"/"+name]) : null;
                    basis.Meters.Add(id,new(hourly,disk,ip,components));
                    until=new[]{until,disk.Until,ip?.Until??until}.Min();
                    var monthly=disk.Usd*(aws||google?basis.DiskGiB:1);
                    diskCharge=decimal.Ceiling(monthly*basis.ResourceHours*100000000/basis.MonthHours)/100000000;
                }
                var rate=new VmRate(row.Reference??"missing","USD","excluded",catalog.Retrieved!.Value,until,
                    60,60,null,true,null,request.Other,diskCharge,aws?request.AwsIp:ip?.Usd*basis.ResourceHours,
                    aws?request.AwsTransfer:google?request.GcpTransfer:request.AzureTransfer,request.VideoStorage,0,
                    request.AiPerTrial==null ? 0 : request.AiPerTrial.GetValueOrDefault(catalog.Provider));
                var duration=durations[catalog.Provider];
                int rank=Array.FindIndex(priority,p=>p==regionKey || p==catalog.Provider);
                offers.Add(new(scope,fit,rate,"assumption",duration.Seconds,duration.Upper,
                    rank<0?priority.Length+1:rank+1));
            }
        }
        if(offers.Count==0) throw new Denied(409);
        var input=new CloudInput(demand,offers.ToArray(),ledger,prior?.Input.FxAt??now,new(){{"USD",request.YenPerUsd!.Value}},
            "excluded",prior?.Id);
        var quote=CloudPricing.Compare(input,now,basis);
        return SaveQuote(project,actor,quote with {Incomplete=true});
    }
}
