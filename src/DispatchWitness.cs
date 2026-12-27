using System.Net;
using System.Net.Security;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;

sealed partial class Store
{
    const string WitnessRequired = SandboxLedger+"witness-required";
    const string WitnessDirectory = "/dispatch-client/";
    static string? WitnessMode => Environment.GetEnvironmentVariable("DG_DISPATCH_WITNESS");

    bool ConsultWitness(string? next=null)
    {
        var mode=WitnessMode;
        if(mode==null)return Load<TrialRestore>(WitnessRequired)==null;
        if(mode!="required")return false;
        try
        {
            var previous=Load<string>(DispatchHead)??new string('0',64);
            var endpoint=new Uri(File.ReadAllText(WitnessDirectory+"endpoint").Trim(),UriKind.Absolute);
            if(endpoint.Scheme!=Uri.UriSchemeHttps || endpoint.UserInfo!="" ||
                endpoint.PathAndQuery!="/" || endpoint.Fragment!="")return false;
            using var identity=X509Certificate2.CreateFromPemFile(WitnessDirectory+"identity.pem");
            using var peer=X509Certificate2.CreateFromPem(File.ReadAllText(WitnessDirectory+"peer.pem"));
            using var handler=new HttpClientHandler {AllowAutoRedirect=false,UseProxy=false,UseCookies=false,
                ServerCertificateCustomValidationCallback=(_,cert,_,errors)=>
                    cert!=null && (errors & ~SslPolicyErrors.RemoteCertificateChainErrors)==0 &&
                    cert.RawDataMemory.Span.SequenceEqual(peer.RawDataMemory.Span) &&
                    cert.NotBefore.ToUniversalTime()<=DateTime.UtcNow && cert.NotAfter.ToUniversalTime()>DateTime.UtcNow};
            handler.ClientCertificates.Add(identity);
            using var http=new HttpClient(handler) {BaseAddress=endpoint,Timeout=TimeSpan.FromSeconds(2),
                MaxResponseContentBufferSize=64};
            using var request=next==null?new HttpRequestMessage(HttpMethod.Get,"v1/head"):
                new HttpRequestMessage(HttpMethod.Post,"v1/advance") {
                    Content=new ByteArrayContent(Encoding.ASCII.GetBytes(previous+next))};
            using var response=http.Send(request);
            if(response.StatusCode!=(next==null?HttpStatusCode.OK:HttpStatusCode.Created))return false;
            using var content=response.Content.ReadAsStream();
            Span<byte> receipt=stackalloc byte[64];
            content.ReadExactly(receipt);
            return content.ReadByte()==-1 && Encoding.ASCII.GetString(receipt)==(next??previous);
        }
        catch(Exception ex) when(ex is IOException or UnauthorizedAccessException or CryptographicException or
            HttpRequestException or OperationCanceledException or FormatException or ArgumentException)
        {
            return false;
        }
    }

    void KeepWitnessRequired()
    {
        if(WitnessMode=="required" && Load<TrialRestore>(WitnessRequired)==null)
            Save(WitnessRequired,new TrialRestore(DateTimeOffset.UtcNow));
    }
}
