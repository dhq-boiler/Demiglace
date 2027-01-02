using Demiglace.Cloud;
using System.Security.Cryptography;
using System.Text.Json;

static class DispatchLoopback
{
    record AzureKit(string Artifact,string Symbols,string Recipe);
    record Fixture(int Port,string Pin,string Token,Guid Project,Guid Attempt,Guid Quote,Guid Refresh,
        string Provider,decimal Held,Guid? Run=null,bool Monitor=false,
        DateTimeOffset? IssuedAt=null,byte[]? Packet=null,string? Digest=null,Guid? Store=null, bool LookupOnly=false,bool WatchSilence=false,
        AzureKit? Kit=null,string? RecordingSha256=null,bool Standby=false,bool WindowOnly=false);
    static TrialRequest Request(Fixture data)
    {
        var provider=data.Provider switch {"azure"=>Provider.Azure,"gcp"=>Provider.Google,_=>throw new ArgumentException()};
        var key=new Attempt(data.Project,data.Run??Guid.NewGuid(),data.Attempt,new(provider,TrialPolicy.TrialAlias,"test","test-a"));
        var now=data.IssuedAt??DateTimeOffset.UtcNow;
        var plan=new Plan(key,"vm",Purchase.OnDemand,"windows-test","recipe","app","symbols","policy",
            data.Quote.ToString(),now.AddMinutes(5),now.AddMinutes(10));
        if(data.Kit is {} kit)
        {
            if(provider!=Provider.Azure || !data.LookupOnly || data.IssuedAt==null || data.Run==null ||
                data.Monitor && !data.WatchSilence ||
                new[]{kit.Artifact,kit.Symbols,kit.Recipe}.Any(v=>v is not {Length:64} ||
                    v.AsSpan().IndexOfAnyExcept("0123456789abcdef".AsSpan())>=0))
                throw new InvalidDataException("Invalid synthetic recording scope");
            plan=plan with {ArtifactDigest=kit.Artifact,SymbolDigest=kit.Symbols,RecipeDigest=kit.Recipe,
                Deadline=now+TrialPolicy.Duration};
            return new(plan,Payload.Binary|Payload.Symbols|Payload.SyntheticFixture,
                Payload.TargetVideo|Payload.SanitizedLog,data.Held,data.Project.ToString());
        }
        return new TrialRequest(plan,Payload.Binary,Payload.SanitizedLog,data.Held,provider==Provider.Azure?data.Project.ToString():"synthetic");
    }

    static string Root(Guid id)=>Path.Combine(Path.GetTempPath(),"dg-relay-"+id.ToString("N"));

    public static void Recover()
    {
        var data=JsonSerializer.Deserialize<Fixture>(Console.ReadLine()!)!;
        if(data.Store is not Guid id || data.IssuedAt==null || data.Run==null || data.Refresh==Guid.Empty)
            throw new ArgumentException();
        var root=Root(id);
        try
        {
            var journal=new CreationJournal(root,root+"-proof",Request(data));
            var packet=data.LookupOnly?journal.RecoverLookupHandoff(data.Refresh):journal.RecoverHandoff(data.Refresh);
            Console.WriteLine(JsonSerializer.Serialize(new {Packet=packet,Digest=Convert.ToHexString(SHA256.HashData(packet))}));
        }
        catch(Exception e) when(e is InvalidDataException or InvalidOperationException or JsonException or IOException)
        {
            Console.WriteLine("unavailable");
        }
    }

    sealed class LoopbackHandler : HttpClientHandler
    {
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            var route=request.RequestUri?.AbsolutePath switch
            {
                "/api/projects/recovery-progress"=>"progress",
                "/api/projects/recovery-alerts"=>"alerts",
                _=>null
            };
            // Windows and the Docker VM can differ by a few milliseconds. Preserve the original
            // observation and the Web's future-timestamp rejection, with no resubmission.
            if(route!=null)await Task.Delay(50,token);
            var response=await base.SendAsync(request,token);
            if(route!=null && response.StatusCode!=System.Net.HttpStatusCode.NoContent)
                Console.Error.WriteLine($"LOOPBACK {route} HTTP {(int)response.StatusCode}");
            return response;
        }
    }

    public static async Task Run()
    {
        var data=JsonSerializer.Deserialize<Fixture>(Console.ReadLine()!)!;
        using var handler=new LoopbackHandler {AllowAutoRedirect=false,UseProxy=false,
            ServerCertificateCustomValidationCallback=(_,cert,_,_)=>cert!=null &&
                cert.GetCertHashString(HashAlgorithmName.SHA256)==data.Pin};
        using var client=new HttpClient(handler){BaseAddress=new($"https://127.0.0.1:{data.Port}"),
            Timeout=TimeSpan.FromSeconds(12)};
        client.DefaultRequestHeaders.Authorization=new("Bearer",data.Token);
        var request=Request(data);
        var key=request.Plan.Key;
        var provider=key.Scope.Provider;
        if(data.Standby && (!data.Monitor || data.Kit==null || data.Digest==null))
            throw new InvalidDataException("Standby requires a local rehearsal");
        if(data.WindowOnly && (!data.Monitor || data.Kit==null || data.Digest==null || !data.LookupOnly ||
            data.Standby || data.RecordingSha256!=null))
            throw new InvalidDataException("Window lookup requires an unclaimed local rehearsal");
        if(data.Store!=null && (data.Monitor || data.Run==null || data.IssuedAt==null))
            throw new ArgumentException();
        var root=data.Store is Guid store?Root(store):null;
        var main=root==null?Directory.CreateTempSubdirectory("dg-client-"):new DirectoryInfo(root);
        var receipt=root==null?Directory.CreateTempSubdirectory("dg-receipt-"):new DirectoryInfo(root+"-proof");
        try
        {
            var journal=new CreationJournal(main.FullName,receipt.FullName,request);
            if(data.Monitor)
            {
                if(data.Run==null)throw new ArgumentException();
                string? operation=null;
                try
                {
                    if(data.LookupOnly)journal.ImportLookupHandoff(data.Packet!,data.Digest!,data.Refresh);
                    else operation=journal.ImportHandoff(data.Packet!,data.Digest!,data.Refresh);
                }
                catch(InvalidDataException){Console.WriteLine("rejected");return;}
                if(data.Kit!=null)await InventoryChecks.VerifyAzureRehearsal(request,journal,client,data.RecordingSha256,
                    data.Standby?data.Digest:null,data.WindowOnly);
                else await InventoryChecks.VerifyDelivery(request,journal,operation,client,data.WatchSilence);
                Console.WriteLine("confirmed");
                return;
            }
            if(data.LookupOnly && data.Store==null)throw new ArgumentException();
            var ok=await journal.TryDispatchRehearsalAsync(client,data.Refresh,default);
            if(ok && data.LookupOnly)
            {
                Console.WriteLine("accepted");
                return;
            }
            if(ok && data.Run!=null)
            {
                var op=Guid.NewGuid().ToString();
                journal.RecordOperation(provider==Provider.Azure
                    ?$"https://management.azure.com/subscriptions/{request.AccountId}/providers/Microsoft.Compute/locations/{key.Scope.Region}/operations/{op}?api-version=2025-04-01"
                    :op);
                if(root!=null)Console.WriteLine("committed");
                else
                {
                    var packet=journal.ExportHandoff();
                    Console.WriteLine(JsonSerializer.Serialize(new {Packet=packet,Digest=Convert.ToHexString(SHA256.HashData(packet))}));
                }
            }
            else Console.WriteLine(ok?"accepted":"refused");
        }
        finally
        {
            if(root==null)foreach(var dir in new[]{main,receipt})
            {
                foreach(var file in dir.GetFiles())file.Delete();
                dir.Delete();
            }
        }
    }
}
