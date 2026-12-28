using System.Buffers.Binary;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography.X509Certificates;

namespace Demiglace.AwsPoc;

internal sealed class LaunchMonitor(string host, int port, X509Certificate2 identity, X509Certificate2 peer)
{
    static readonly byte[] Header = "DG-AWS-reserve-v1\0"u8.ToArray();
    static readonly byte[] Ack = "reserved:"u8.ToArray();

    public async Task<string?> Reserve(Guid attempt, ReadOnlyMemory<byte> packet, CancellationToken cancellation)
    {
        if (attempt==Guid.Empty || packet.Length is <1 or >65536) return null;
        using var timer = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        timer.CancelAfter(TimeSpan.FromSeconds(5));
        var token = timer.Token;
        using var client = new TcpClient();
        await client.ConnectAsync(host,port,token);
        using var tls = new SslStream(client.GetStream());
        await tls.AuthenticateAsClientAsync(new SslClientAuthenticationOptions {
            TargetHost=host, ClientCertificates=new X509CertificateCollection { identity },
            EnabledSslProtocols=SslProtocols.Tls12 | SslProtocols.Tls13,
            CertificateChainPolicy=new X509ChainPolicy {
                TrustMode=X509ChainTrustMode.CustomRootTrust, CustomTrustStore={peer},
                RevocationMode=X509RevocationMode.NoCheck, DisableCertificateDownloads=true
            },
            RemoteCertificateValidationCallback=(_,cert,_,errors)=>errors==SslPolicyErrors.None &&
                cert!=null && cert.GetRawCertData().AsSpan().SequenceEqual(peer.RawData)
        },token);
        if (!tls.IsMutuallyAuthenticated) return null;
        byte[] request = new byte[Header.Length+4+packet.Length];
        Header.CopyTo(request,0);
        BinaryPrimitives.WriteInt32BigEndian(request.AsSpan(Header.Length),packet.Length);
        packet.CopyTo(request.AsMemory(Header.Length+4));
        await tls.WriteAsync(request,token);
        byte[] response = new byte[Ack.Length+32];
        await tls.ReadExactlyAsync(response,token);
        return response.AsSpan().StartsWith(Ack) ? Convert.ToHexString(response.AsSpan(Ack.Length)) : null;
    }
}
