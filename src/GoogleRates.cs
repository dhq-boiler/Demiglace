using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;

sealed partial class Store
{
    static readonly Lazy<HashSet<string>> GoogleSpotIds=new(()=>
    {
        using var data=typeof(Store).Assembly.GetManifestResourceStream("Demiglace.GoogleSpot.json")
            ?? throw new InvalidDataException();
        using var table=JsonDocument.Parse(data,new JsonDocumentOptions { AllowDuplicateProperties=false });
        return table.RootElement.EnumerateObject().SelectMany(area=>area.Value.EnumerateObject())
            .Select(field=>field.Value.GetString()!).ToHashSet(StringComparer.Ordinal);
    });

    static Dictionary<string,string> ReviewedGoogleIds(string[] regions)
    {
        // Never take the approval list from the same file as the current prices.
        var raw=Environment.GetEnvironmentVariable("DG_GCP_REVIEWED_IDS");
        if(string.IsNullOrEmpty(raw) || raw.Length>4096) throw new InvalidDataException();
        using var json=JsonDocument.Parse(raw,new JsonDocumentOptions { AllowDuplicateProperties=false });
        var ids=json.RootElement.EnumerateObject().ToDictionary(p=>p.Name,p=>p.Value.GetString()??"");
        string[] components=["cpu","ram","windows","disk","ip"];
        if(ids.Count!=regions.Length*components.Length) throw new InvalidDataException();
        var uses=new Dictionary<string,string>();
        foreach(var region in regions)
        foreach(var component in components)
        {
            var code=ids[region+"/"+component];
            if(GoogleSpotIds.Value.Contains(code) || !Regex.IsMatch(code,@"\A[A-Z0-9]{4}(-[A-Z0-9]{4}){2}\z") ||
                uses.TryGetValue(code,out var previous) && previous!=component)
                throw new InvalidDataException();
            uses[code]=component;
        }
        return ids;
    }

    static void ReadGoogleArea(JsonElement area,string region,DateTimeOffset at,DateTimeOffset until,
        Dictionary<string,string> approved,List<PublicMeter> rows,Dictionary<string,PublicAddon> extras,
        Dictionary<string,(string Component,PublicAddon Rate)> meters)
    {
        const string source="https://cloudbilling.googleapis.com/v1/services/6F81-5844-456A/skus";
        RequireOnDemand(area,"region","url","rates");
        if(area.GetProperty("url").GetString()!=source) throw new InvalidDataException();
        var prices=new Dictionary<string,PublicAddon>();
        var ids=new HashSet<string>();
        foreach(var entry in area.GetProperty("rates").EnumerateObject())
        {
            var unit=entry.Name switch {
                "cpu" or "windows" or "ip"=>"h","ram"=>"GiBy.h","disk"=>"GiBy.mo",
                _=>throw new InvalidDataException()
            };
            var meter=entry.Value;
            RequireOnDemand(meter,"meterId","usd","unit","effective");
            var code=meter.GetProperty("meterId").GetString()??"";
            var usd=meter.GetProperty("usd").GetString()??"";
            if(code!=approved[region+"/"+entry.Name] || !ids.Add(code) ||
                !Regex.IsMatch(usd,@"\A[0-9]{1,7}(\.[0-9]{1,9})?\z") ||
                !decimal.TryParse(usd,NumberStyles.AllowDecimalPoint,CultureInfo.InvariantCulture,out var amount) ||
                amount is <=0 or >1000000 || meter.GetProperty("unit").GetString()!=unit ||
                meter.GetProperty("effective").GetDateTimeOffset()>at)
                throw new InvalidDataException();
            var addon=new PublicAddon(amount,code,until);
            if(meters.TryGetValue(code,out var previous) && previous!=(entry.Name,addon))
                throw new InvalidDataException();
            meters[code]=(entry.Name,addon);
            prices.Add(entry.Name,addon);
            extras.Add(region+"/"+entry.Name,addon);
        }
        const string sku="e2-standard-2";
        if(prices.Count!=5) { rows.Add(new(region,sku,null,null,null)); return; }
        var shape=PublicShape(sku);
        var hourly=shape.Cpu*(prices["cpu"].Usd+prices["windows"].Usd)+shape.GiB*prices["ram"].Usd;
        rows.Add(new(region,sku,hourly,prices["cpu"].Reference,until));
    }
}
