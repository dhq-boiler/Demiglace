using System.Security.Cryptography;

sealed record KitRelease(byte[] Starter, byte[] ArchiveHash, string Signer)
{
    const string KeyPath="/kit-trust/signer.der";
    const string Manifest="/distribution/kit.release";
    const string Launcher="/distribution/Start-Demiglace.exe";
    const string Archive="/distribution/windows-kit.zip";
    static ReadOnlySpan<byte> Prefix => "Demiglace.WindowsKit.x64.v1\0"u8;

    public static bool Available => File.Exists(Archive) && File.Exists(Launcher) &&
        File.Exists(KeyPath) && File.Exists(Manifest);

    static byte[] Read(string path, int max)
    {
        using var stream=File.OpenRead(path);
        if(stream.Length<1 || stream.Length>max) throw new Denied(409);
        var content=new byte[stream.Length];
        stream.ReadExactly(content);
        return content;
    }

    public static KitRelease Verify()
    {
        if(!Available) throw new Denied(404);
        try
        {
            var publicKey=Read(KeyPath,128);
            using var key=ECDsa.Create();
            key.ImportSubjectPublicKeyInfo(publicKey,out var consumed);
            var manifest=Read(Manifest,Prefix.Length+128).AsSpan();
            if(consumed!=publicKey.Length || key.ExportParameters(false).Curve.Oid.Value!="1.2.840.10045.3.1.7" ||
                !publicKey.AsSpan().SequenceEqual(key.ExportSubjectPublicKeyInfo()) ||
                manifest.Length!=Prefix.Length+128 || !manifest.StartsWith(Prefix) ||
                !key.VerifyData(manifest[..^64],manifest[^64..],HashAlgorithmName.SHA256,
                    DSASignatureFormat.IeeeP1363FixedFieldConcatenation)) throw new Denied(409);
            var starter=Read(Launcher,16*1024*1024);
            if(!manifest.Slice(Prefix.Length,32).SequenceEqual(SHA256.HashData(starter))) throw new Denied(409);
            return new(starter,manifest.Slice(Prefix.Length+32,32).ToArray(),Convert.ToHexString(SHA256.HashData(publicKey)));
        }
        catch(Exception e) when(e is IOException or UnauthorizedAccessException or CryptographicException)
        {
            throw new Denied(409);
        }
    }

    public Stream OpenArchive(HttpResponse response)
    {
        try
        {
            var stream=File.OpenRead(Archive);
            response.RegisterForDispose(stream);
            if(!SHA256.HashData(stream).AsSpan().SequenceEqual(ArchiveHash)) throw new Denied(409);
            stream.Position=0;
            return stream;
        }
        catch(Exception e) when(e is IOException or UnauthorizedAccessException)
        {
            throw new Denied(409);
        }
    }
}
