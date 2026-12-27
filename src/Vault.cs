using System.Net;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;

static class Vault
{
    const string KeyFile = "/vault/data.key";
    const string CertFile = "/vault/server.pem";
    const string PrivateFile = "/vault/server.key";
    static byte[] key = [];
    public static string PathFor(Guid project, Guid file) => $"/attachments/{project}-{file}";

    public static X509Certificate2 Initialize()
    {
        if (!File.Exists(KeyFile))
            WritePrivate(KeyFile, RandomNumberGenerator.GetBytes(32));
        key = File.ReadAllBytes(KeyFile);
        if (key.Length != 32) throw new InvalidDataException("Invalid vault key");
        if (!File.Exists(CertFile) && !File.Exists(PrivateFile))
        {
            using var signer = ECDsa.Create(ECCurve.NamedCurves.nistP256);
            var request = new CertificateRequest("CN=localhost", signer, HashAlgorithmName.SHA256);
            var names = new SubjectAlternativeNameBuilder();
            names.AddDnsName("localhost");
            names.AddIpAddress(IPAddress.Loopback);
            request.CertificateExtensions.Add(names.Build());
            request.CertificateExtensions.Add(new X509BasicConstraintsExtension(false,false,0,true));
            request.CertificateExtensions.Add(new X509EnhancedKeyUsageExtension(
                new OidCollection { new("1.3.6.1.5.5.7.3.1") }, false));
            using var cert = request.CreateSelfSigned(DateTimeOffset.UtcNow.AddMinutes(-5),
                DateTimeOffset.UtcNow.AddDays(365));
            WritePrivate(PrivateFile, Encoding.ASCII.GetBytes(signer.ExportPkcs8PrivateKeyPem()));
            WritePrivate(CertFile, Encoding.ASCII.GetBytes(cert.ExportCertificatePem()));
        }
        return X509Certificate2.CreateFromPemFile(CertFile, PrivateFile);
    }

    static void WritePrivate(string path, byte[] data)
    {
        var options = new FileStreamOptions { Access=FileAccess.Write, Mode=FileMode.CreateNew };
        if (!OperatingSystem.IsWindows()) options.UnixCreateMode=UnixFileMode.UserRead | UnixFileMode.UserWrite;
        using var output = new FileStream(path, options);
        output.Write(data);
        output.Flush(true);
    }

    public static string Fingerprint => Convert.ToHexString(SHA256.HashData(key));
    static byte[] Context(Guid project, Guid file, Attachment meta) =>
        Encoding.UTF8.GetBytes($"dg1/{project}/{file}/{meta.Kind}/{meta.Digest}");

    public static void Seal(Guid project, Guid file, Attachment meta, byte[] data, bool migration = false)
    {
        var path = PathFor(project,file);
        var temp = path + ".sealing";
        var output = new byte[data.Length+28];
        RandomNumberGenerator.Fill(output.AsSpan(0,12));
        using var cipher = new AesGcm(key,16);
        cipher.Encrypt(output.AsSpan(0,12), data, output.AsSpan(28), output.AsSpan(12,16),
            Context(project,file,meta));
        try
        {
            WritePrivate(temp, output);
            File.Move(temp, path, migration);
        }
        finally { File.Delete(temp); }
    }

    public static byte[] Open(Guid project, Guid file, Attachment meta)
    {
        var blob = File.ReadAllBytes(PathFor(project,file));
        if (blob.Length is <29 or >1048604) throw new InvalidDataException();
        var plain = new byte[blob.Length-28];
        using var cipher = new AesGcm(key,16);
        cipher.Decrypt(blob.AsSpan(0,12),blob.AsSpan(28),blob.AsSpan(12,16),plain,Context(project,file,meta));
        return plain;
    }
}
