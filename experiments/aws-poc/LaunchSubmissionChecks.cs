using Amazon.EC2;
using Amazon.Runtime;
using Demiglace.Cloud;
using System.Security.Cryptography;
using System.Web;

namespace Demiglace.AwsPoc;

internal static class LaunchSubmissionChecks
{
    sealed class Drop(Plan plan,string file) : HttpMessageHandler
    {
        public int Calls;
        public bool Valid;
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Calls++;
            var query = HttpUtility.ParseQueryString(await request.Content!.ReadAsStringAsync(token));
            Valid = File.Exists(file) && request.Method==HttpMethod.Post &&
                request.RequestUri?.AbsoluteUri==$"https://ec2.{plan.Key.Scope.Region}.amazonaws.com/" &&
                query["Action"]=="RunInstances" && query["ClientToken"]==plan.Key.Id.ToString("N") &&
                query["MinCount"]=="1" && query["MaxCount"]=="1" && query["ImageId"]==plan.ImageId &&
                query["Placement.AvailabilityZone"]==plan.Key.Scope.Zone &&
                query["NetworkInterface.1.SubnetId"]=="subnet-00000001" &&
                query["NetworkInterface.1.AssociatePublicIpAddress"]=="false" &&
                query["UserData"]==null && query["InstanceMarketOptions.MarketType"]==null;
            throw new HttpRequestException("fixture lost reply");
        }
    }

    sealed class AttemptTest(string directory,LaunchInput source,DateTimeOffset now) : IDisposable
    {
        readonly LaunchInput input=source;
        readonly CancellationTokenSource cancel = new();
        public readonly LaunchCatalogChecks.Clock Clock = new(now);
        public readonly string Receipt = Path.Combine(directory,$"{source.Target.Attempt.Id:N}.monitor");
        public LaunchInput? Latest = source;
        public string? Digest;
        public int Reads, Sends;
        public bool Valid;
        public string Mode = "lost";

        public void Dispose() => cancel.Dispose();

        public void Stop() => cancel.Cancel();

        public Task<Submission> Run(string? local=null)
        {
            var plan = input.Request.Plan;
            return LaunchSubmission.OnceAsync(local ?? directory,input,
                _=>Task.FromResult(Latest),_=>{
                    Reads++;
                    return Task.FromResult(new SessionAWSCredentials("fixture-key","fixture-secret","fixture-session"));
                },(id,bytes,ct)=>{
                    using var receipt = new FileStream(Receipt,FileMode.CreateNew,FileAccess.Write,FileShare.None);
                    receipt.Write(bytes.Span);
                    receipt.Flush(true);
                    Digest=Convert.ToHexString(SHA256.HashData(bytes.Span));
                    if (Mode=="cancel") Stop();
                    if (Mode=="time") Clock.At=now.AddSeconds(31);
                    if (Mode=="budget") Latest=null;
                    if (Mode=="corrupt") File.WriteAllText(Path.Combine(directory,$"{id:N}.intent"),"bad");
                    if (Mode=="ack-lost") throw new IOException();
                    return Task.FromResult<string?>(Mode=="wrong" ? new string('0',64) : Digest);
                },async (draft,ct)=>{
                    using var transport = new Drop(plan,Receipt);
                    using var http = new HttpClient(transport);
                    var config = LaunchCatalog.Configure<AmazonEC2Config>("ec2",plan.Key.Scope.Region,
                        new LaunchCatalog.Transport(http));
                    using var sdk = new AmazonEC2Client(new SessionAWSCredentials(
                        "fixture-launch","fixture-secret","fixture-launch-session"),config);
                    try { await sdk.RunInstancesAsync(draft,ct); }
                    finally { Sends+=transport.Calls; Valid=transport.Valid; }
                },cancel.Token,Clock,()=>new LaunchCatalogChecks.Fixture(input,now));
        }
    }

    public static async Task LostReply(string folder,Guid id)
    {
        var now = DateTimeOffset.UtcNow;
        if (TrialPolicy.Month(now)!=TrialPolicy.Month(now.AddMinutes(30))) now=now.AddHours(-1);
        var key = new Attempt(Guid.NewGuid(),Guid.NewGuid(),id,
            new(Provider.Aws,TrialPolicy.TrialAlias,"ap-northeast-1","ap-northeast-1a"));
        var plan = new Plan(key,"t3.medium",Purchase.OnDemand,"ami-0123456789abcdef0",
            "recipe","app","pdb","policy","quote",now.AddMinutes(10),now.AddMinutes(30));
        using var trial = new AttemptTest(folder,LaunchChecks.Input(plan,now),now);
        var result = await trial.Run();
        if (result!=Submission.Reconcile || trial.Sends!=1 || !trial.Valid || trial.Digest==null)
            throw new InvalidDataException("Expected one simulated request");
        Console.WriteLine(trial.Digest);
    }

    public static async Task Run(Plan plan, DateTimeOffset now, Action<bool,string> check)
    {
        var input = LaunchChecks.Input(plan,now);
        foreach (var mode in new[] {"lost","ack-lost","cancel","time","budget","corrupt","wrong"})
        {
            var folder = Directory.CreateTempSubdirectory();
            try
            {
                using var trial = new AttemptTest(folder.FullName,input,now) { Mode=mode };
                var result = await trial.Run();
                var sent = mode=="lost";
                check(trial.Digest!=null && result==(sent ? Submission.Reconcile : Submission.Held) &&
                    trial.Sends==(sent ? 1 : 0) && trial.Valid==sent,"guarded submission "+mode);
                using var restart = new AttemptTest(folder.FullName,input,now);
                check(await restart.Run()==Submission.Reconcile && restart.Reads==0 && restart.Sends==0,
                    "restart never replays "+mode);
                var fresh = folder.CreateSubdirectory("restored");
                check(await restart.Run(fresh.FullName)==Submission.Held && restart.Sends==0,
                    "independent reservation survives loss of local directory "+mode);
            }
            finally { folder.Delete(true); }
        }
    }
}
