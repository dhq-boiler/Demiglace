using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

record PreparedKit(Guid Id,string PublicKey);
record PairCode(string Digest,Guid Issuer,DateTimeOffset Expires,bool KitRequested=false,string? KitSigner=null,
    PreparedKit? Prepared=null);
record KitRevocation(string Fingerprint,Guid Actor,DateTimeOffset RevokedAt);
record RevokeKitSigner(string Fingerprint);
record KitRecovery(Guid Id,DateTimeOffset RestoredAt,Guid? ReviewedBy=null,DateTimeOffset? ReviewedAt=null,
    string? Signer=null,string? InventoryHash=null);
record ConfirmKitRecovery(Guid Id,string Signer,string[] Revoked,bool CheckedExternalRecords);
record KitRequest(Guid Project,string Code);
record Enrollment(Guid Project,string Code,string Name,string PublicKey,Guid? ReservedDevice=null);
record SignedProbe(Guid Device,string Payload,string Signature);
record DeviceProbe(Guid Device,long Timestamp,string Product,Guid? Batch,string[] Checks,Dispatch? Command=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    Guid? EnrollmentProject=null);
record Terminal(Guid Id,Guid Project,string Name,string PublicKey,Guid Issuer,DateTimeOffset Registered,
    DateTimeOffset? Revoked=null,Guid? RevokedBy=null,DateTimeOffset? Seen=null,DeviceProbe? Probe=null,Investigator? Agent=null,
    DateTimeOffset? KitSymbolsMissingAt=null,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    string? LayoutImage=null);
record DeviceList(List<Guid> Ids);

sealed partial class Store
{
    static string CodeKey(Guid project)=>"pair/"+project;
    static string TerminalKey(Guid device)=>"terminal/"+device;
    DeviceList Devices(Guid project)=>Load<DeviceList>("devices/"+project)??new([]);
    Terminal Device(Guid device)=>Load<Terminal>(TerminalKey(device))??throw new Denied(403);
    static readonly string[] Checks=["sdk","vs","mcp","desktop","session","port","process",
        "audio","gpu","workspace","fixture","source"];
    static object Summary(Terminal t)=>new {t.Id,t.Name,t.Registered,t.Revoked,t.Seen,t.Probe,
        recent=t.Revoked==null && t.Seen>DateTimeOffset.UtcNow.AddMinutes(-2)};

    public object IssueCode(Guid project,Guid user,bool kitAvailable)
    {
        Require(project,user,"environment");
        string code=Convert.ToHexString(RandomNumberGenerator.GetBytes(16));
        var expires=DateTimeOffset.UtcNow.AddMinutes(5);
        Save(CodeKey(project),new PairCode(Hash(Encoding.ASCII.GetBytes(code)),user,expires));
        Log(project,user,"device.code",project);
        return new {code=$"{project}.{code}",expires,kitAvailable};
    }

    public object ListDevices(Guid project,Guid user)
    {
        Require(project,user,"environment");
        return Devices(project).Ids.Select(Device).Select(Summary).Reverse().ToArray();
    }

    public void Revoke(Guid project,Guid user,Guid device)
    {
        Require(project,user,"environment");
        var t=Device(device);
        if(t.Project!=project) throw new Denied(404);
        if(t.Revoked==null) Log(project,user,"device.revoke",device);
        if(t.Revoked==null) Save(TerminalKey(device),t with {Revoked=DateTimeOffset.UtcNow,RevokedBy=user});
    }

    static ECDsa PublicKey(string key)
    {
        var bytes=Convert.FromBase64String(key);
        var ec=ECDsa.Create();
        try
        {
            ec.ImportSubjectPublicKeyInfo(bytes,out var read);
            if(read!=bytes.Length || ec.ExportParameters(false).Curve.Oid.Value!="1.2.840.10045.3.1.7")
                throw new Denied(400);
            return ec;
        }
        catch {ec.Dispose();throw;}
    }

    PairCode CheckPairCode(Guid project,string code)
    {
        var entry=Load<PairCode>(CodeKey(project));
        var now=DateTimeOffset.UtcNow;
        if(entry==null || entry.Expires<=now || code is not {Length:32} ||
            Hash(Encoding.UTF8.GetBytes(code))!=entry.Digest) throw new Denied(403);
        var p=Require(project,entry.Issuer,"environment");
        if(Load<Human>("user/"+p.Members[entry.Issuer].Name) is not {Digest.Length:>0}) throw new Denied(403);
        return entry;
    }

    const string RevokedKitPrefix="kit-revoked/";
    bool RevokedSigner(string? fingerprint)=>fingerprint==null ||
        db.Get(Key(RevokedKitPrefix+fingerprint))!=null;

    const string KitRecoveryKey="kit-recovery";
    KitRecovery? RecoveryStatus()
    {
        var status=Load<KitRecovery>(KitRecoveryKey);
        if(status==null && db.Get(Key(KitRecoveryKey))!=null) throw new Denied(409);
        return status;
    }

    public KitRecovery ConfirmKit(Guid actor,ConfirmKitRecovery input)
    {
        if(!SystemAdmin(actor)) throw new Denied(403);
        if(!input.CheckedExternalRecords || input.Revoked==null || input.Revoked.Any(k=>
            k is not {Length:64} || !k.All(char.IsAsciiHexDigit))) throw new Denied(400);
        var pending=RecoveryStatus();
        if(pending==null || pending.Id!=input.Id || pending.ReviewedBy!=null) throw new Denied(409);
        var kit=KitRelease.Verify();
        if(!string.Equals(input.Signer,kit.Signer,StringComparison.OrdinalIgnoreCase) ||
            RevokedSigner(kit.Signer)) throw new Denied(409);
        var expected=input.Revoked.Select(s=>s.ToUpperInvariant()).Order(StringComparer.Ordinal).ToArray();
        var actual=Keys("kit-revoked").Select(k=>k[RevokedKitPrefix.Length..]).Order(StringComparer.Ordinal);
        if(!actual.SequenceEqual(expected)) throw new Denied(409);
        var reviewed=pending with {ReviewedBy=actor,ReviewedAt=DateTimeOffset.UtcNow,Signer=kit.Signer,
            InventoryHash=Hash(Encoding.ASCII.GetBytes(string.Concat(expected)))};
        Save(KitRecoveryKey,reviewed);
        return reviewed;
    }

    public KitRelease PermittedKit()
    {
        var kit=KitRelease.Verify();
        if(RecoveryStatus() is {ReviewedBy:null}) throw new Denied(409);
        if(RevokedSigner(kit.Signer)) throw new Denied(403);
        return kit;
    }

    public bool KitReady()
    {
        if(!KitRelease.Available) return false;
        try { PermittedKit(); return true; }
        catch(Denied) { return false; }
    }

    public KitRevocation RevokeKit(Guid actor,RevokeKitSigner request)
    {
        if(!SystemAdmin(actor)) throw new Denied(403);
        if(request.Fingerprint is not {Length:64} || !request.Fingerprint.All(char.IsAsciiHexDigit))
            throw new Denied(400);
        var fingerprint=request.Fingerprint.ToUpperInvariant();
        var key=RevokedKitPrefix+fingerprint;
        if(Load<KitRevocation>(key) is {} existing) return existing;
        var record=new KitRevocation(fingerprint,actor,DateTimeOffset.UtcNow);
        Save(key,record);
        return record;
    }

    public object KitSigners(Guid actor)
    {
        if(!SystemAdmin(actor)) throw new Denied(403);
        string? current=null;
        try { current=KitRelease.Verify().Signer; }
        catch(Denied) { }
        var revoked=Keys("kit-revoked").Select(k=>Load<KitRevocation>(k)??throw new Denied(409))
            .OrderByDescending(r=>r.RevokedAt).ToArray();
        if(RecoveryStatus() is {} recovery) return new {current,revoked,recovery};
        return new {current,revoked};
    }

    public IResult DownloadKit(KitRequest request,HttpResponse response)
    {
        var entry=CheckPairCode(request.Project,request.Code);
        if(entry.KitRequested) throw new Denied(403);
        var kit=PermittedKit();
        var file=kit.OpenArchive(response);
        Save(CodeKey(request.Project),entry with {KitRequested=true,KitSigner=kit.Signer});
        Log(request.Project,entry.Issuer,"device.kit.request",request.Project);
        return Results.File(file,"application/zip","windows-kit.zip");
    }

    public object PrepareEnrollment(Enrollment request)
    {
        var entry=CheckPairCode(request.Project,request.Code);
        if(!entry.KitRequested || RevokedSigner(entry.KitSigner)) throw new Denied(403);
        if(request.Name!="Windows Kit" || request.ReservedDevice!=null ||
            request.PublicKey is not {Length:>0 and <=256}) throw new Denied(400);
        using var ec=PublicKey(request.PublicKey);
        if(entry.Prepared is {} existing)
        {
            if(existing.PublicKey!=request.PublicKey) throw new Denied(409);
            return new {existing.Id};
        }
        var prepared=new PreparedKit(Guid.NewGuid(),request.PublicKey);
        Save(CodeKey(request.Project),entry with {Prepared=prepared});
        Log(request.Project,entry.Issuer,"device.prepare",prepared.Id);
        return new {prepared.Id};
    }

    public object Enroll(Enrollment request)
    {
        var project=request.Project;
        var entry=CheckPairCode(project,request.Code);
        if(entry.KitRequested && RevokedSigner(entry.KitSigner)) throw new Denied(403);
        if(request.ReservedDevice!=entry.Prepared?.Id || entry.Prepared is {} reserved &&
            (request.Name!="Windows Kit" || reserved.PublicKey!=request.PublicKey ||
             Load<Terminal>(TerminalKey(reserved.Id))!=null)) throw new Denied(403);
        var now=DateTimeOffset.UtcNow;
        if(string.IsNullOrWhiteSpace(request.Name) || request.Name.Length>48 || request.Name.Any(char.IsControl)
            || request.PublicKey is not {Length:>0 and <=256}) throw new Denied(400);
        using var ec=PublicKey(request.PublicKey);
        var list=Devices(project);
        if(list.Ids.Select(Device).Count(x=>x.Revoked==null)>=16) throw new Denied(409);
        var t=new Terminal(entry.Prepared?.Id??Guid.NewGuid(),project,request.Name,request.PublicKey,entry.Issuer,now);
        list.Ids.Add(t.Id);
        Save("devices/"+project,list);
        Save(TerminalKey(t.Id),t);
        Save(CodeKey(project),entry with {Expires=now});
        Log(project,entry.Issuer,"device.enroll",t.Id);
        return Summary(t);
    }

    public object Probe(SignedProbe request)
    {
        var t=Device(request.Device);
        if(t.Revoked!=null || request.Payload is not {Length:>0 and <=1450000} ||
            request.Signature is not {Length:>0 and <=128}) throw new Denied(403);
        using var ec=PublicKey(t.PublicKey);
        var bytes=Encoding.UTF8.GetBytes(request.Payload);
        if(!ec.VerifyData(bytes,Convert.FromBase64String(request.Signature),HashAlgorithmName.SHA256,
            DSASignatureFormat.Rfc3279DerSequence)) throw new Denied(403);
        var probe=JsonSerializer.Deserialize<DeviceProbe>(bytes,JsonSerializerOptions.Web)??throw new Denied(400);
        var now=DateTimeOffset.UtcNow;
        if(probe.Device!=t.Id || probe.Timestamp<=t.Probe?.Timestamp ||
            Math.Abs((decimal)probe.Timestamp-now.ToUnixTimeMilliseconds())>60000) throw new Denied(409);
        // A lost enrollment response must never trigger queue inspection or advertise a ready desktop.
        if(probe.Product=="enrollment")
        {
            if(probe.EnrollmentProject!=t.Project || probe.Command!=null || probe.Batch!=null ||
                probe.Checks is not {Length:0}) throw new Denied(403);
            return new {t.Id,t.Project};
        }
        if(probe.EnrollmentProject!=null || probe.Product is not ("kudaki" or "kata" or "vara" or "fixture") || probe.Checks is not {Length:<=12} ||
            probe.Checks.Distinct().Count()!=probe.Checks.Length || probe.Checks.Except(Checks).Any())
            throw new Denied(400);
        if(probe.Command!=null)
        {
            if(probe.Product!="fixture" || probe.Batch!=null) throw new Denied(400);
            if(probe.Command.Action=="registerAI") return RegisterAgent(t,probe,now);
            if(probe.Command.Action=="registerLayout")
            {
                if(probe.Command!=SaveFixture.LayoutRegistration) throw new Denied(400);
                if(t.LayoutImage!=SaveFixture.LayoutImage)
                    Log(t.Project,null,"device.layout",t.Id,SaveFixture.LayoutImage);
                Save(TerminalKey(t.Id),t with {Seen=now,Probe=probe with {Command=null},LayoutImage=SaveFixture.LayoutImage});
                return new {t.Id,image=SaveFixture.LayoutImage};
            }
            var result=Advance(probe.Command,t);
            var missing=t.KitSymbolsMissingAt;
            if(probe.Command is {Action:"claim",WindowsKit:true,ContinueBatch:null} command)
                missing=SaveFixture.SupportsDiagnostics(command)?null:now;
            Save(TerminalKey(t.Id),t with {Seen=now,Probe=probe with {Command=null},KitSymbolsMissingAt=missing});
            return result;
        }
        var index=SweepQueue();
        foreach(var id in index.Active)
        {
            var b=Batch(id);
            if((b.Runs.FirstOrDefault()?.DeviceId??b.Request.DeviceId??b.AgentDevice) is Guid target && target!=t.Id) continue;
            if(b.Project!=t.Project || b.State!="waiting" || (probe.Batch!=null && id!=probe.Batch)) continue;
            var v=Published(RecipeKey(b.Project,b.Issue),b.Version);
            var env=v.Recipe.Environment;
            var process=env.Process.ToLowerInvariant();
            if(process.EndsWith(".exe")) process=process[..^4];
            if(process!=probe.Product) continue;
            Save(TerminalKey(t.Id),t with {Seen=now,Probe=probe});
            return new {batch=b.Id,v.Digest,env.BuildHash,env.FixtureHash,mode="preflight"};
        }
        if(probe.Batch!=null) throw new Denied(409);
        Save(TerminalKey(t.Id),t with {Seen=now,Probe=probe});
        return new {mode="idle"};
    }

    public void ResetDevices()
    {
        BeginAccess();
        // バックアップ作成後の失効は復元DBからは判別できない。
        Save(KitRecoveryKey,new KitRecovery(Guid.NewGuid(),DateTimeOffset.UtcNow));
        foreach(var key in Keys("pair").ToArray())
            Save(key,Load<PairCode>(key)! with {Expires=DateTimeOffset.MinValue});
        foreach(var key in Keys("terminal").ToArray())
        {
            var t=Load<Terminal>(key)!;
            if(t.Revoked==null) Save(key,t with {Revoked=DateTimeOffset.UtcNow});
        }
        FinishAccess();
    }
}

static partial class AccessApi
{
    sealed class DeviceEndpoint {}
    static void MapDevices(RouteGroupBuilder group)
    {
        group.MapGet("/kit-signers",(HttpContext c)=>Results.Ok(Db(c).KitSigners(Actor(c).Id)));
        group.MapPost("/kit-signers/confirm-recovery",(HttpContext c,ConfirmKitRecovery input)=>
            Results.Ok(Db(c).ConfirmKit(Actor(c).Id,input)));
        group.MapPost("/kit-signers/revoke",(HttpContext c,RevokeKitSigner request)=>
            Results.Ok(Db(c).RevokeKit(Actor(c).Id,request)));
        var admin=group.MapGroup("/{id:guid}/devices");
        static bool KitEnabled(HttpContext c)=>c.Request.Host.Host=="127.0.0.1" &&
            c.Request.Host.Port is >0 and <=65535 && KitRelease.Available;
        admin.MapPost("/code",(HttpContext c,Guid id)=>Results.Ok(Db(c).IssueCode(id,Actor(c).Id,KitEnabled(c) && Db(c).KitReady())));
        admin.MapGet("/starter",(HttpContext c,Guid id)=>{
            Db(c).Require(id,Actor(c).Id,"environment");
            if(!KitEnabled(c)) throw new Denied(404);
            using var cert=System.Security.Cryptography.X509Certificates.X509Certificate2.CreateFromPem(
                File.ReadAllText("/vault/server.pem"));
            using var buffer=new MemoryStream();
            using(var archive=new System.IO.Compression.ZipArchive(buffer,System.IO.Compression.ZipArchiveMode.Create,true))
            {
                void Add(string name,byte[] content)
                {
                    using var stream=archive.CreateEntry(name,System.IO.Compression.CompressionLevel.NoCompression).Open();
                    stream.Write(content);
                }
                Add("Start-Demiglace.exe",Db(c).PermittedKit().Starter);
                Add("server.pem",Encoding.ASCII.GetBytes(cert.ExportCertificatePem()));
                Add("port.txt",Encoding.ASCII.GetBytes(c.Request.Host.Port!.Value.ToString()));
            }
            return Results.File(buffer.ToArray(),"application/zip","Start-Demiglace.zip");
        });
        admin.MapGet("/",(HttpContext c,Guid id)=>Results.Ok(Db(c).ListDevices(id,Actor(c).Id)));
        admin.MapDelete("/{device:guid}",(HttpContext c,Guid id,Guid device)=>{
            Db(c).Revoke(id,Actor(c).Id,device);
            return Results.NoContent();
        });
        var runner=group.MapGroup("/runner").WithMetadata(new DeviceEndpoint());
        runner.MapPost("/windows-kit",(HttpContext c,KitRequest body)=>Db(c).DownloadKit(body,c.Response));
        runner.MapPost("/prepare-enrollment",(HttpContext c,Enrollment body)=>Results.Ok(Db(c).PrepareEnrollment(body)));
        runner.MapPost("/enroll",(HttpContext c,Enrollment body)=>Results.Ok(Db(c).Enroll(body)));
        runner.MapPost("/probe",(HttpContext c,SignedProbe body)=>Results.Ok(Db(c).Probe(body)));
    }
}
