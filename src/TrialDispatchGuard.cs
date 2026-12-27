using System.Security.Cryptography;
using System.Text;

record DispatchHistory(long Bytes,string Digest);

sealed partial class Store
{
    const string DispatchHead = SandboxLedger+"dispatch-head";
    const string DispatchWitness = "/vault/rehearsal.head";

    const string HistoryKey = SandboxLedger+"dispatch-history";
    const string HistoryFile = "/dispatch-log/accepted.bin";

    bool HistoryMatches(FileStream input)
    {
        var expected=Load<DispatchHistory>(HistoryKey);
        if(expected==null || expected.Bytes<=0 || expected.Bytes%64!=0 || input.Length!=expected.Bytes)
            return false;
        input.Position=0;
        return Convert.ToHexString(SHA256.HashData(input))==expected.Digest;
    }

    bool DispatchMatches()
    {
        if(Load<TrialRestore>(SandboxLedger+"dispatch-frozen")!=null)return false;
        return LocalHistoryMatches() && ConsultWitness();
    }

    bool LocalHistoryMatches()
    {
        try
        {
            using var input=File.OpenRead(HistoryFile);
            return HistoryMatches(input) && WitnessMatches();
        }
        catch(FileNotFoundException)
        {
            return Load<DispatchHistory>(HistoryKey) is null or {Bytes:0,Digest:""} && WitnessMatches();
        }
        catch(Exception e) when(e is IOException or UnauthorizedAccessException) { return false; }
    }

    void BeginRestoredHistory()
    {
        // Only a verified archive unpacked into a fresh project starts a new simulation history.
        if(File.Exists(HistoryFile))return;
        var saved=Load<DispatchHistory>(HistoryKey);
        string? origin=null;
        try { origin=File.ReadAllText("/vault/dispatch.origin"); }
        catch(FileNotFoundException) { }
        bool matched=saved switch
        {
            null or {Bytes:0,Digest:""} => origin==null,
            {Bytes:>0} => origin!=null && saved.Digest==origin,
            _ => false
        };
        if(!matched || !WitnessMatches())
        {
            Save(SandboxLedger+"dispatch-frozen",new TrialRestore(DateTimeOffset.UtcNow));
            return;
        }
        Save(HistoryKey,new DispatchHistory(0,""));
    }

    void AppendHistory(byte[] head,string eventHash)
    {
        var previous=Load<DispatchHistory>(HistoryKey);
        bool first=previous is null or {Bytes:0,Digest:""};
        using var file=new FileStream(HistoryFile,first?FileMode.CreateNew:FileMode.Open,
            FileAccess.ReadWrite,FileShare.None);
        if(!first && !HistoryMatches(file))throw new Denied(409);
        file.Seek(0,SeekOrigin.End);
        file.Write(Convert.FromHexString(eventHash));
        file.Write(head);
        file.Flush(true);
        file.Position=0;
        Save(HistoryKey,new DispatchHistory(file.Length,Convert.ToHexString(SHA256.HashData(file))));
    }

    bool WitnessMatches()
    {
        var head=Load<string>(DispatchHead);
        try
        {
            using var file=File.OpenRead(DispatchWitness);
            if(head is not {Length:64} || file.Length!=32)return false;
            Span<byte> bytes=stackalloc byte[32];
            file.ReadExactly(bytes);
            return Convert.ToHexString(bytes)==head;
        }
        catch(FileNotFoundException) { return head==null; }
        catch(Exception e) when(e is IOException or UnauthorizedAccessException) { return false; }
    }

    void RequireDispatchMatch()
    {
        if(!DispatchMatches())throw new Denied(409);
    }

    void RecordDispatch(string eventHash)
    {
        // Publish before commit. A failed DB commit must leave dispatch frozen, never silently re-arm it.
        if(!LocalHistoryMatches())throw new Denied(409);
        var previous=Load<string>(DispatchHead);
        var head=SHA256.HashData(Encoding.ASCII.GetBytes($"{previous}/{eventHash}/{Guid.NewGuid():N}"));
        // A missing response cannot authorize a retry against the same predecessor.
        if(!ConsultWitness(Convert.ToHexString(head)))throw new Denied(409);
        KeepWitnessRequired();
        AppendHistory(head,eventHash);
        Save(DispatchHead,Convert.ToHexString(head));
        var temp=DispatchWitness+"."+Guid.NewGuid().ToString("N");
        try
        {
            using(var file=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            {
                file.Write(head);
                file.Flush(true);
            }
            File.Move(temp,DispatchWitness,true);
        }
        finally { File.Delete(temp); }
    }
}
