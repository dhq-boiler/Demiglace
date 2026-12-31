using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;

record PublicMeter(string Region,string Sku,decimal? UsdPerHour,string? Reference,DateTimeOffset? Until);
record PublicAddon(decimal Usd,string Reference,DateTimeOffset Until);
record PublicCatalog(string Provider,string State,DateTimeOffset? Retrieved,DateTimeOffset? Expires,PublicMeter[] Rows,Dictionary<string,PublicAddon>? Extras=null);

sealed partial class Store
{
    public object PublicRates(Guid project,Guid actor)
    {
        RequireQuoteReader(project,actor);
        var now=DateTimeOffset.UtcNow;
        return new {referenceOnly=true,at=now,catalogs=Catalogs(now)};
    }

    static readonly Dictionary<string,string[]> PublicRegions=new(StringComparer.Ordinal)
    {
        ["aws"]=["ap-northeast-1","ap-northeast-3","us-east-1","us-west-2"],
        ["azure"]=["japaneast","japanwest","eastus","westus2"],
        ["gcp"]=["asia-northeast1","asia-northeast2","us-east1","us-west1"]
    };

    static PublicCatalog[] Catalogs(DateTimeOffset now)=>[
            ReadCatalog("aws",PublicRegions["aws"],
                ["t3.medium","t3a.medium","t3.large","t3a.large","m6i.large","m7i.large"],now),
            ReadCatalog("azure",PublicRegions["azure"],
                ["Standard_B2s","Standard_D2s_v5"],now),
            ReadCatalog("gcp",PublicRegions["gcp"],["e2-standard-2"],now)
        ];

    // A valid rate code from another region or size must not qualify a candidate.
    static string AwsMeter(string region,string sku)
    {
        string product=(region,sku) switch
        {
            ("ap-northeast-1","gp3")=>"C8Y3GJZBQTH8T5JV",
            ("ap-northeast-1","m6i.large")=>"5BYF4VFFFQCYFH4G",
            ("ap-northeast-1","m7i.large")=>"XPV6RFWY6M7R7MEF",
            ("ap-northeast-1","t3.large")=>"3AHMWXGBEX6HSCMQ",
            ("ap-northeast-1","t3.medium")=>"RAJXW44F9F9QMXYK",
            ("ap-northeast-1","t3a.large")=>"B7EA6QRS7T5YJNMF",
            ("ap-northeast-1","t3a.medium")=>"E5XCU7K8WHVMGUYF",
            ("ap-northeast-3","gp3")=>"SPAH8B7AACS4Y86V",
            ("ap-northeast-3","m6i.large")=>"AK3HU75CP5GB6NCZ",
            ("ap-northeast-3","m7i.large")=>"WP3U4FSRNC4T974S",
            ("ap-northeast-3","t3.large")=>"5CV47CQU4W85BAC2",
            ("ap-northeast-3","t3.medium")=>"5QE7BA3W2BA4YBWU",
            ("us-east-1","gp3")=>"JG3KUJMBRGHV3N8G",
            ("us-east-1","m6i.large")=>"M9MCQWG5EKKS5PWR",
            ("us-east-1","m7i.large")=>"2JAR7QURUYEEEEDU",
            ("us-east-1","t3.large")=>"Z9SB76RG7AYSDDDQ",
            ("us-east-1","t3.medium")=>"G9WBYAXUDWGW7XYV",
            ("us-east-1","t3a.large")=>"XN67XDRMYQXKPDJ9",
            ("us-east-1","t3a.medium")=>"2CJZBJFS6RP5P46P",
            ("us-west-2","gp3")=>"BB8UJWJ4XPFJB95G",
            ("us-west-2","m6i.large")=>"G24TZ8FY2XHCFRCE",
            ("us-west-2","m7i.large")=>"CBWN46K2BNNFNE7G",
            ("us-west-2","t3.large")=>"SYEZMU2EERQMTUAQ",
            ("us-west-2","t3.medium")=>"6UDSRKPXEZFQBDXF",
            ("us-west-2","t3a.large")=>"72SYR4AUUABNUGJE",
            ("us-west-2","t3a.medium")=>"8RJPN4KWES4M3N64",
            _=>throw new InvalidDataException()
        };
        return product+".JRTCKXETXF.6YS6EN2CT7";
    }

    static readonly Lazy<JsonElement> AzureReference=new(()=>
    {
        using var data=typeof(Store).Assembly.GetManifestResourceStream("Demiglace.AzureMeters.json")
            ?? throw new InvalidDataException();
        using var spec=JsonDocument.Parse(data,new JsonDocumentOptions { AllowDuplicateProperties=false });
        return spec.RootElement.Clone();
    });

    static (string Sku,string Meter) AzureMeter(string region,string sku)
    {
        var expected=AzureReference.Value.GetProperty("regions").GetProperty(region).GetProperty(sku);
        return (expected.GetProperty("skuId").GetString()!,expected.GetProperty("meterId").GetString()!);
    }

    static void RequireAzureArea(JsonElement area,string region,Dictionary<string,JsonElement> prices)
    {
        RequireOnDemand(area,"region","urls","rates","missing");
        var reference=AzureReference.Value;
        var keys=reference.GetProperty("regions").GetProperty(region).EnumerateObject()
            .Select(p=>p.Name).ToHashSet(StringComparer.Ordinal);
        var missing=area.GetProperty("missing").EnumerateArray().Select(x=>x.GetString()).ToArray();
        if(!keys.IsSupersetOf(prices.Keys) || missing.Length!=keys.Count-prices.Count ||
            !keys.Except(prices.Keys).Order(StringComparer.Ordinal).SequenceEqual(missing))
            throw new InvalidDataException();

        var prefix=$"armRegionName eq '{region}' and priceType eq 'Consumption' and ";
        var expected=reference.GetProperty("filters").EnumerateArray()
            .Select(f=>"https://prices.azure.com/api/retail/prices?%24filter="+
                Uri.EscapeDataString(prefix+f.GetString()).Replace("%20","+"));
        if(!expected.SequenceEqual(area.GetProperty("urls").EnumerateArray().Select(url=>url.GetString())))
            throw new InvalidDataException();
    }

    static (int Cpu,int GiB) PublicShape(string sku)=>sku switch
    {
        "t3.medium" or "t3a.medium" or "Standard_B2s" => (2,4),
        "t3.large" or "t3a.large" or "m6i.large" or "m7i.large" or "Standard_D2s_v5" or "e2-standard-2" => (2,8),
        _=>throw new InvalidDataException()
    };

    static void RequireOnDemand(JsonElement entry,params string[] allowed)
    {
        // Historical bulk files lack a purchase marker. Only their known fields may omit it.
        foreach(var property in entry.EnumerateObject())
        {
            if(property.NameEquals("purchase") ? property.Value.GetString()!="OnDemand"
                : !allowed.Contains(property.Name,StringComparer.Ordinal))
                throw new InvalidDataException();
        }
    }

    static DateTimeOffset RateInstant(JsonElement value)
    {
        // An implicit machine time zone could keep expired prices in a quote.
        if(value.GetString() is not string text || !text.Contains('T') ||
            !Regex.IsMatch(text,@"(?:Z|[+-][0-9]{2}:[0-9]{2})\z"))
            throw new InvalidDataException();
        return value.GetDateTimeOffset();
    }

    static PublicCatalog ReadCatalog(string provider,string[] regions,string[] skus,DateTimeOffset now)
    {
        try
        {
            var aws=provider=="aws";
            using var file=File.OpenRead($"/public-rates/{provider}.json");
            if(file.Length>256*1024) throw new InvalidDataException();
            using var json=JsonDocument.Parse(file,new JsonDocumentOptions { AllowDuplicateProperties=false });
            var root=json.RootElement;
            if(aws) RequireOnDemand(root,"version","retrieved","expires","areas");
            else RequireOnDemand(root,"retrieved","expires","areas");
            var at=RateInstant(root.GetProperty("retrieved"));
            var expires=at.AddMinutes(15);
            if(at>now || (root.TryGetProperty("expires",out var declared) ? RateInstant(declared)!=expires : !aws))
                throw new InvalidDataException();
            var rows=new List<PublicMeter>();
            var seen=new HashSet<string>();
            var googleIds=provider=="gcp"?ReviewedGoogleIds(regions):null;
            var googleMeters=new Dictionary<string,(string Component,PublicAddon Rate)>();
            var extras=new Dictionary<string,PublicAddon>();
            foreach(var area in root.GetProperty("areas").EnumerateArray())
            {
                var region=area.GetProperty("region").GetString()??"";
                if(!regions.Contains(region) || !seen.Add(region)) throw new InvalidDataException();
                if(provider=="gcp")
                {
                    ReadGoogleArea(area,region,at,expires,googleIds!,rows,extras,googleMeters);
                    continue;
                }
                if(aws)
                {
                    RequireOnDemand(area,"region","url","rates");
                    var version=root.GetProperty("version").GetString()??"";
                    if(!Regex.IsMatch(version,@"\A[0-9]{14}\z") || area.GetProperty("url").GetString()!=
                        $"https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/{version}/{region}/index.csv")
                        throw new InvalidDataException();
                }
                var prices=area.GetProperty("rates").EnumerateObject().ToDictionary(p=>p.Name,p=>p.Value);
                if(!aws) RequireAzureArea(area,region,prices);
                if(aws && prices.Keys.Any(key=>key!="gp3" && !skus.Contains(key)))
                    throw new InvalidDataException();
                foreach(var sku in skus.Concat(aws ? new[]{"gp3"} : new[]{"E10","IPv4"}))
                {
                    bool extra=!skus.Contains(sku);
                    if(!prices.TryGetValue(sku,out var meter))
                    {
                        if(!extra) rows.Add(new(region,sku,null,null,null));
                        continue;
                    }
                    if(aws) RequireOnDemand(meter,"usd","unit","rateCode","effective","end","vcpu","memory");
                    else RequireOnDemand(meter,"usd","unit","meterId","skuId","effective","end");
                    if(aws && !extra)
                    {
                        var shape=PublicShape(sku);
                        if(meter.GetProperty("vcpu").GetInt32()!=shape.Cpu || meter.GetProperty("memory").GetString()!=$"{shape.GiB} GiB")
                            throw new InvalidDataException();
                    }
                    var code=meter.GetProperty(aws?"rateCode":"meterId").GetString();
                    if(aws ? code!=AwsMeter(region,sku) : AzureMeter(region,sku)!=(meter.GetProperty("skuId").GetString(),code))
                        throw new InvalidDataException();
                    var unit=meter.GetProperty("unit").GetString();
                    if(unit!=(sku switch {"gp3"=>"GB-Mo","E10"=>"1/Month",_=>aws?"Hrs":"1 Hour"}) ||
                        !decimal.TryParse(meter.GetProperty("usd").GetString(),NumberStyles.AllowDecimalPoint,
                            CultureInfo.InvariantCulture,out var amount) || amount is <=0 or >1000000)
                        throw new InvalidDataException();
                    var start=aws ? DateTimeOffset.ParseExact(meter.GetProperty("effective").GetString()??"",
                        "yyyy-MM-dd",CultureInfo.InvariantCulture,DateTimeStyles.AssumeUniversal)
                        : RateInstant(meter.GetProperty("effective"));
                    var until=expires;
                    if(meter.TryGetProperty("end",out var stop))
                    {
                        if(stop.ValueKind!=JsonValueKind.Null && RateInstant(stop) is var end && end<until)
                            until=end;
                    }
                    else if(!aws) throw new InvalidDataException();
                    if(start>at || until<=at) throw new InvalidDataException();
                    if(extra) extras.Add(region+"/"+sku,new(amount,code!,until));
                    else rows.Add(new(region,sku,amount,code,until));
                }
            }
            if(seen.Count!=regions.Length) throw new InvalidDataException();
            var incomplete=rows.Any(r=>r.UsdPerHour==null || r.Until<=now) ||
                provider=="azure" && (extras.Count!=regions.Length*2 || extras.Values.Any(rate=>rate.Until<=now));
            var state=expires<=now?"expired":incomplete?"partial":"available";
            return new(provider,state,at,expires,rows.OrderBy(r=>r.Sku,StringComparer.Ordinal)
                .ThenBy(r=>r.UsdPerHour??decimal.MaxValue).ThenBy(r=>r.Region,StringComparer.Ordinal).ToArray(),extras);
        }
        catch(Exception e) when(e is DirectoryNotFoundException or FileNotFoundException)
        {
            return new(provider,"unconfigured",null,null,[]);
        }
        catch(Exception e) when(e is IOException or InvalidDataException or JsonException or FormatException
            or InvalidOperationException or KeyNotFoundException or ArgumentException or UnauthorizedAccessException or OverflowException)
        {
            return new(provider,"invalid",null,null,[]);
        }
    }
}
