using Demiglace.Cloud;
using System.Net;
using System.Net.Http.Json;
using System.Text.Json;

static partial class InventoryChecks
{
    sealed class Rehearsal(Attempt key,Guid quote,Guid refresh,string mode):HttpMessageHandler
    {
        public int Calls {get;private set;}
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken token)
        {
            var body=await req.Content!.ReadFromJsonAsync<JsonElement>(token);
            if(req.Method!=HttpMethod.Post ||
                req.RequestUri!.AbsoluteUri!=$"https://offline.invalid/api/projects/{key.Project}/cloud/rehearsals/{key.Id}" ||
                body.GetProperty("revision").GetInt32()!=1 || body.GetProperty("action").GetString()!="dispatch" ||
                body.GetProperty("refresh").GetGuid()!=refresh)throw new Exception("Invalid control request");
            if(++Calls>1)return new(HttpStatusCode.Conflict);
            if(mode=="lost")throw new HttpRequestException("lost receipt");
            return new(HttpStatusCode.OK){Content=JsonContent.Create(new{
                project=key.Project,attempt=mode=="foreign"?Guid.NewGuid():key.Id,quote,refresh,
                monitorRun=mode=="foreign-run"?Guid.NewGuid():mode=="monitored"?key.Run:(Guid?)null,
                simulationOnly=mode!="live",heldYen=500,revision=2,state="submitted",
                scope=new{provider=key.Scope.Provider==Provider.Azure?"azure":"gcp",
                    account=key.Scope.AccountRef,region="test",sku="vm",image="windows",purchase="onDemand"}
            })};
        }
    }

    static async Task DispatchLoss(Provider provider,Action<bool,string> check)
    {
        foreach(var mode in new[]{"normal","monitored","foreign-run","lost","foreign","live"})
        {
            var scope=new Scope(provider,TrialPolicy.TrialAlias,"test","zone");
            var key=new Attempt(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),scope);
            var quote=Guid.NewGuid();
            var refresh=Guid.NewGuid();
            var plan=new Plan(key,"vm",Purchase.OnDemand,"windows","recipe","app","symbols","policy",
                quote.ToString(),DateTimeOffset.UtcNow.AddMinutes(5),DateTimeOffset.UtcNow.AddMinutes(10));
            var request=new TrialRequest(plan,Payload.Binary,Payload.SanitizedLog,500,"test");
            var handler=new Rehearsal(key,quote,refresh,mode);
            using var control=new HttpClient(handler){BaseAddress=new("https://offline.invalid")};
            for(int round=0;round<2;round++)
            {
                var main=Directory.CreateTempSubdirectory("dg-lost-");
                var witness=Directory.CreateTempSubdirectory("dg-lost-witness-");
                try
                {
                    var journal=new CreationJournal(main.FullName,witness.FullName,request);
                    try
                    {
                        bool accepted=await journal.TryDispatchRehearsalAsync(control,refresh,default);
                        check(accepted==(round==0 && mode is "normal" or "monitored"),"receipt binding");
                    }
                    catch(HttpRequestException) when(mode=="lost"&&round==0){check(true,"ambiguous dispatch");}
                    try {journal.ExportHandoff();throw new Exception("Missing operation exported");}
                    catch(InvalidOperationException){check(true,"operation required for handoff");}
                    var op=Guid.NewGuid().ToString();
                    var operation=provider==Provider.Azure
                        ?$"https://management.azure.com/subscriptions/{request.AccountId}/providers/Microsoft.Compute/locations/test/operations/{op}?api-version=2025-04-01"
                        :op;
                    void NoRecovery()
                    {
                        try {journal.RecoverHandoff(refresh);throw new Exception("Unconfirmed operation recovered");}
                        catch(InvalidDataException){check(true,"recovery requires acceptance and operation");}
                    }
                    NoRecovery();
                    var eligible=round==0 && mode=="monitored";
                    if(eligible)
                        VerifyLookupHandoff(journal,request,refresh,operation,check);
                    else
                    {
                        try {journal.RecoverLookupHandoff(refresh);throw new Exception("Lookup without monitored receipt");}
                        catch(InvalidDataException){check(true,"lookup requires acceptance and monitor");}
                        journal.RecordOperation(operation);
                    }
                    if(round==0 && mode=="normal")
                        VerifyHandoff(journal,request,refresh,operation,op,check);
                    else
                    {
                        NoRecovery();
                        try {journal.ExportHandoff();throw new Exception("Unaccepted dispatch exported");}
                        catch(InvalidOperationException){check(true,"no export without management receipt");}
                    }
                    check(!await journal.TryDispatchRehearsalAsync(control,refresh,default) &&
                        handler.Calls==round+1,"occupied intent never posts twice");
                }
                finally
                {
                    foreach(var dir in new[]{main,witness})
                    {
                        foreach(var file in dir.GetFiles())file.Delete();
                        dir.Delete();
                    }
                }
            }
        }
        Console.WriteLine($"PASS {provider} complete local loss, response loss, lookup-only and mismatched receipt");
    }
}
