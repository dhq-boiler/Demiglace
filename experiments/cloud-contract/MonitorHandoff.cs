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
            progress.Operation==null || progress.State!=CreationState.Unknown)
            throw new InvalidDataException("No matching committed handoff");
        return JsonSerializer.SerializeToUtf8Bytes(progress,Json);
    }

    public byte[] ExportHandoff()
    {
        using var held=Lock();
        var progress=ReadLocked();
        if(progress.AcceptedRefresh is not Guid refresh || refresh==Guid.Empty ||
            progress.Operation==null || progress.State!=CreationState.Unknown)
            throw new InvalidOperationException("No accepted operation to transfer");
        return JsonSerializer.SerializeToUtf8Bytes(progress,Json);
    }

    // The control plane must pin the sender's digest separately from the transported bytes.
    public string ImportHandoff(byte[] packet,string expectedDigest,Guid refresh)
    {
        if(packet is not {Length:>0 and <=65536} || refresh==Guid.Empty ||
            Convert.ToHexString(SHA256.HashData(packet))!=expectedDigest)
            throw new InvalidDataException("Unexpected handoff receipt");
        var progress=JsonSerializer.Deserialize<CreationProgress>(packet,Json);
        if(progress==null || progress.Request!=request || progress.AcceptedRefresh!=refresh ||
            progress.Operation is not string operation || progress.State!=CreationState.Unknown ||
            !FleetInventory.AllowedOperation(request,operation))
            throw new InvalidDataException("Unexpected handoff scope");
        using var held=Lock();
        if(File.Exists(marker)||File.Exists(path)||File.Exists(witness))
        {
            var current=ReadLocked();
            if(current.Operation!=operation || current.AcceptedRefresh!=refresh)
                throw new InvalidDataException("Conflicting operation");
            // Re-delivery must not rewind the monitor's polling deadline or settled state.
        }
        else InitializeLocked(progress);
        return operation;
    }
}
