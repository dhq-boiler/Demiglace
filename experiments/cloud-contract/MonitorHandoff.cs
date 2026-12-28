using System.Security.Cryptography;
using System.Text.Json;

namespace Demiglace.Cloud;

public sealed partial class CreationJournal
{
    public byte[] RecoverHandoff(Guid refresh)
    {
        using var held=Lock();
        var progress=ReadLocked();
        if(refresh==Guid.Empty || progress.AcceptedRefresh!=refresh ||
            progress.Operation==null || progress.Google!=null || progress.State!=CreationState.Unknown)
            throw new InvalidDataException("No matching committed handoff");
        return JsonSerializer.SerializeToUtf8Bytes(progress,Json);
    }

    public byte[] RecoverLookupHandoff(Guid refresh)
    {
        using var held=Lock();
        var progress=ReadLocked();
        if(refresh==Guid.Empty || progress.AcceptedRefresh!=refresh || progress.MonitorRun!=request.Plan.Key.Run ||
            progress.Operation!=null || progress.Google!=null || progress.NotBefore!=null || progress.State!=CreationState.Unknown)
            throw new InvalidDataException("No monitored receipt for lookup");
        // A late operation response must not fork a recovery already sent to another host.
        if(!progress.LookupOnly)
        {
            progress=progress with {LookupOnly=true};
            WriteLocked(progress);
        }
        return JsonSerializer.SerializeToUtf8Bytes(progress,Json);
    }

    public byte[] ExportHandoff()
    {
        using var held=Lock();
        var progress=ReadLocked();
        if(progress.AcceptedRefresh is not Guid refresh || refresh==Guid.Empty ||
            progress.Operation==null || progress.Google!=null || progress.State!=CreationState.Unknown)
            throw new InvalidOperationException("No accepted operation to transfer");
        return JsonSerializer.SerializeToUtf8Bytes(progress,Json);
    }

    // The control plane must pin the sender's digest separately from the transported bytes.
    public string ImportHandoff(byte[] packet,string expectedDigest,Guid refresh)=>
        Import(packet,expectedDigest,refresh,false).Operation!;

    public void ImportLookupHandoff(byte[] packet,string expectedDigest,Guid refresh)=>
        Import(packet,expectedDigest,refresh,true);

    CreationProgress Import(byte[] packet,string expectedDigest,Guid refresh,bool lookupOnly)
    {
        if(packet is not {Length:>0 and <=65536} || refresh==Guid.Empty ||
            Convert.ToHexString(SHA256.HashData(packet))!=expectedDigest)
            throw new InvalidDataException("Unexpected handoff receipt");
        CreationProgress? progress;
        try {progress=JsonSerializer.Deserialize<CreationProgress>(packet,Json);}
        catch(JsonException e){throw new InvalidDataException("Malformed handoff",e);}
        if(progress==null || progress.Request!=request || progress.AcceptedRefresh!=refresh ||
            progress.LookupOnly!=lookupOnly || progress.State!=CreationState.Unknown || progress.Activity!=null || progress.Google!=null ||
            progress.MonitorRun is Guid run && (run==Guid.Empty || run!=request.Plan.Key.Run) ||
            (lookupOnly
                ? progress.Operation!=null || progress.NotBefore!=null || progress.MonitorRun==null
                : progress.Operation==null || !FleetInventory.AllowedOperation(request,progress.Operation)))
            throw new InvalidDataException("Unexpected handoff scope");
        using var held=Lock();
        if(File.Exists(marker)||File.Exists(path)||File.Exists(witness))
        {
            var current=ReadLocked();
            if(current.Operation!=progress.Operation || current.AcceptedRefresh!=refresh ||
                current.LookupOnly!=lookupOnly || current.MonitorRun!=progress.MonitorRun)
                throw new InvalidDataException("Conflicting operation");
            // Re-delivery must not rewind the monitor's polling deadline or settled state.
        }
        else InitializeLocked(progress);
        return progress;
    }
}
