using Demiglace.Cloud;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;

static partial class InventoryChecks
{
    static void VerifyLookupHandoff(CreationJournal sender,TrialRequest request,Guid refresh,
        string operation,Action<bool,string> check)
    {
        static string Pin(byte[] bytes)=>Convert.ToHexString(SHA256.HashData(bytes));
        void Refuse(Action action,string name)
        {
            try {action();throw new Exception("Accepted: "+name);}
            catch(InvalidDataException){check(true,name);}
        }
        void Late(CreationJournal journal)
        {
            try {journal.RecordOperation(operation);throw new Exception("Late operation accepted");}
            catch(InvalidOperationException){check(true,"late operation blocked");}
        }
        Refuse(()=>sender.RecoverLookupHandoff(Guid.NewGuid()),"incorrect refresh");
        var packet=sender.RecoverLookupHandoff(refresh);
        var pin=Pin(packet);
        Late(sender);
        check(sender.RecoverLookupHandoff(refresh).SequenceEqual(packet),"repeat lookup is identical");
        var main=Directory.CreateTempSubdirectory("dg-lookup-");
        var witness=Directory.CreateTempSubdirectory("dg-lookup-proof-");
        try
        {
            CreationJournal Open()=>new(main.FullName,witness.FullName,request);
            var receiver=Open();
            Refuse(()=>receiver.ImportHandoff(packet,pin,refresh),"lookup on operation channel");
            Refuse(()=>receiver.ImportLookupHandoff(packet,pin,Guid.NewGuid()),"receipt refresh mismatch");
            Refuse(()=>receiver.ImportLookupHandoff(packet,"",refresh),"missing receipt digest");
            foreach(var (field,value) in new (string,JsonNode?)[]{
                ("monitorRun",null),("monitorRun",Guid.NewGuid().ToString()),("lookupOnly",false),
                ("operation",operation),("acceptedRefresh",null),("notBefore","2026-12-28T10:00:00Z"),
                ("state","Succeeded")})
            {
                var row=JsonNode.Parse(packet)!.AsObject();
                row[field]=value;
                var altered=Encoding.UTF8.GetBytes(row.ToJsonString());
                Refuse(()=>receiver.ImportLookupHandoff(altered,Pin(altered),refresh),"invalid "+field);
            }
            check(main.GetFiles().Length==0 && witness.GetFiles().Length==0,"rejected packets left no state");
            receiver.ImportLookupHandoff(packet,pin,refresh);
            Late(receiver);
            check(!Open().TryMarkDispatch(),"reopened lookup cannot dispatch");
            foreach(var state in new[]{CreationState.Unknown,CreationState.Pending,CreationState.Failed})
            {
                CreationProgress saved;
                using(var held=receiver.Lock())
                {
                    saved=receiver.ReadLocked() with {State=state,NotBefore=DateTimeOffset.UtcNow.AddMinutes(1)};
                    receiver.WriteLocked(saved);
                }
                var reboot=Open();
                reboot.ImportLookupHandoff(packet,pin,refresh);
                using var again=reboot.Lock();
                check(reboot.ReadLocked()==saved,"redelivery preserves lookup result and retry deadline");
            }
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

    static void VerifyHandoff(CreationJournal sender,TrialRequest request,Guid refresh,string operation,
        string op,Action<bool,string> check)
    {
        var main=Directory.CreateTempSubdirectory("dg-transfer-");
        var witness=Directory.CreateTempSubdirectory("dg-transfer-proof-");
        try
        {
            var packet=sender.ExportHandoff();
            check(sender.RecoverHandoff(refresh).SequenceEqual(packet),"recovered sender packet is identical");
            try {sender.RecoverHandoff(Guid.NewGuid());throw new Exception("Wrong refresh recovered");}
            catch(InvalidDataException){check(true,"wrong refresh refused on recovery");}
            static string Pin(byte[] bytes)=>Convert.ToHexString(SHA256.HashData(bytes));
            var pin=Pin(packet);
            var monitor=new CreationJournal(main.FullName,witness.FullName,request);
            void Reject(byte[] data,string digest,Guid quote)
            {
                try {monitor.ImportHandoff(data,digest,quote);throw new Exception("Unexpected handoff accepted");}
                catch(InvalidDataException){check(true,"conflicting handoff refused");}
            }
            var alternate=Encoding.UTF8.GetBytes(Encoding.UTF8.GetString(packet).Replace(op,Guid.NewGuid().ToString()));
            Reject(alternate,pin,refresh);
            Reject(packet,pin,Guid.NewGuid());
            check(main.GetFiles().Length==0 && witness.GetFiles().Length==0,"invalid transfer creates no state");
            check(monitor.ImportHandoff(packet,pin,refresh)==operation && !monitor.TryMarkDispatch(),
                "monitor receives the original operation without dispatch");
            Reject(alternate,Pin(alternate),refresh);
            foreach(var state in new[]{CreationState.Pending,CreationState.Succeeded})
            {
                CreationProgress updated;
                using(var held=monitor.Lock())
                {
                    updated=monitor.ReadLocked() with {State=state,NotBefore=DateTimeOffset.UtcNow.AddMinutes(3)};
                    monitor.WriteLocked(updated);
                }
                var restarted=new CreationJournal(main.FullName,witness.FullName,request);
                restarted.ImportHandoff(packet,pin,refresh);
                using var lease=restarted.Lock();
                check(restarted.ReadLocked()==updated,"redelivery preserves monitor progress");
            }
            check(sender.ExportHandoff().SequenceEqual(packet),"sender remains unchanged");
            File.Delete(witness.GetFiles("*.sha256").Single().FullName);
            Reject(packet,pin,refresh);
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
