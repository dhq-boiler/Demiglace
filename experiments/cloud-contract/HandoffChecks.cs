using Demiglace.Cloud;
using System.Security.Cryptography;
using System.Text;

static partial class InventoryChecks
{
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
