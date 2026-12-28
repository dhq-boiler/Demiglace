using Amazon.Runtime;
using Demiglace.Cloud;
using System.Net;
using System.Text;
using System.Web;

namespace Demiglace.AwsPoc;

internal static class LaunchCatalogChecks
{
    const string Account = "000000000000";
    const string Role = "DemiglaceTrialPreflight/demiglace-trial-check";
    const string Token = "fixture-session";
    static readonly string[] Calls = ["GetCallerIdentity","DescribeImages","DescribeInstanceTypes",
        "DescribeInstanceTypeOfferings","DescribeSubnets","DescribeSecurityGroups"];

    internal sealed class Clock(DateTimeOffset now) : TimeProvider
    {
        public DateTimeOffset At = now;
        public long Elapsed { get; set; }
        public override DateTimeOffset GetUtcNow() => At;
        public override long GetTimestamp() => Elapsed;
        public override long TimestampFrequency => TimeSpan.TicksPerSecond;
    }

    internal sealed class Fixture : HttpMessageHandler
    {
        readonly LaunchInput input;
        public readonly Clock Clock;
        public LaunchInput? Current;
        public Fixture(LaunchInput input, DateTimeOffset now)
        {
            this.input = input;
            Clock = new(now);
            Current = input;
        }
        public int Sent, Acquired;
        public Func<int,string,string> Reply = (_,body) => body;
        public HttpStatusCode Status = HttpStatusCode.OK;
        public Action? OnAcquire { get; set; }
        public Func<CancellationToken,Task<LaunchInput?>>? Read { get; set; }
        public SessionAWSCredentials? Session = new("fixture-key","fixture-secret",Token);
        public readonly CancellationTokenSource Cancel = new();

        protected override void Dispose(bool disposing)
        {
            if (disposing) Cancel.Dispose();
            base.Dispose(disposing);
        }

        public Task<Amazon.EC2.Model.RunInstancesRequest> Draft() =>
            LaunchCatalog.DraftAsync(input,t=>Read?.Invoke(t) ?? Task.FromResult(Current),_=>{
                Acquired++;
                OnAcquire?.Invoke();
                return Task.FromResult(Session!);
            },Cancel.Token,Clock,()=>this);

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var index = Sent++;
            var service = index==0 ? "sts" : "ec2";
            var plan = input.Request.Plan;
            var scope = plan.Key.Scope;
            var query = HttpUtility.ParseQueryString(await request.Content!.ReadAsStringAsync(token));
            var expected = new Dictionary<string,string?>
            {
                ["Action"]=Calls[index], ["Version"]=index==0 ? "2011-06-15" : "2016-11-15"
            };
            switch (index)
            {
                case 1: expected["Owner.1"]="amazon"; expected["ImageId.1"]=plan.ImageId; break;
                case 2: expected["InstanceType.1"]=plan.Sku; break;
                case 3:
                    expected["LocationType"]="availability-zone";
                    expected["Filter.1.Name"]="instance-type";
                    expected["Filter.1.Value.1"]=plan.Sku;
                    expected["Filter.2.Name"]="location";
                    expected["Filter.2.Value.1"]=scope.Zone;
                    break;
                case 4: expected["SubnetId.1"]=input.Target.Subnet; break;
                case 5: expected["GroupId.1"]=input.Target.SecurityGroup; break;
            }
            if (request.Method!=HttpMethod.Post ||
                request.RequestUri?.AbsoluteUri!=$"https://{service}.{scope.Region}.amazonaws.com/" ||
                !request.Headers.GetValues("X-Amz-Security-Token").SequenceEqual([Token]) ||
                !request.Headers.GetValues("Authorization").Single().Contains($"/{scope.Region}/{service}/aws4_request") ||
                query.Count!=expected.Count || expected.Any(p=>query[p.Key]!=p.Value))
                throw new Exception($"Unexpected request at {index} with fields {string.Join(",",query.AllKeys)}");
            var content = Reply(index,Response(index,plan));
            return new HttpResponseMessage(Status) { Content=new StringContent(content,Encoding.UTF8,"text/xml"),
                RequestMessage=request };
        }
    }

    static string Response(int index, Plan plan)
    {
        if (index==0)
            return $"""
                <GetCallerIdentityResponse xmlns="https://sts.amazonaws.com/doc/2011-06-15/">
                  <GetCallerIdentityResult><Account>{Account}</Account>
                  <Arn>arn:aws:sts::{Account}:assumed-role/{Role}</Arn></GetCallerIdentityResult>
                </GetCallerIdentityResponse>
                """;
        var zone = plan.Key.Scope.Zone;
        var body = index switch
        {
            1 => $"""
                <imagesSet><item><imageId>{plan.ImageId}</imageId><imageState>available</imageState>
                <isPublic>true</isPublic><imageOwnerAlias>amazon</imageOwnerAlias><imageType>machine</imageType>
                <name>Windows_Server-2022-English-Full-Base-2026.12.01</name>
                <platform>windows</platform><platformDetails>Windows</platformDetails><usageOperation>RunInstances:0002</usageOperation>
                <architecture>x86_64</architecture><virtualizationType>hvm</virtualizationType><enaSupport>true</enaSupport>
                <rootDeviceType>ebs</rootDeviceType><rootDeviceName>/dev/sda1</rootDeviceName>
                <blockDeviceMapping><item><deviceName>/dev/sda1</deviceName>
                <ebs><snapshotId>snap-00000003</snapshotId><volumeSize>50</volumeSize></ebs></item></blockDeviceMapping>
                </item></imagesSet>
                """,
            2 => $"""
                <instanceTypeSet><item><instanceType>{plan.Sku}</instanceType>
                <vCpuInfo><defaultVCpus>2</defaultVCpus></vCpuInfo><memoryInfo><sizeInMiB>4096</sizeInMiB></memoryInfo>
                <processorInfo><supportedArchitectures><item>x86_64</item></supportedArchitectures></processorInfo>
                <supportedBootModes><item>legacy-bios</item></supportedBootModes>
                <supportedRootDeviceTypes><item>ebs</item></supportedRootDeviceTypes>
                <supportedVirtualizationTypes><item>hvm</item></supportedVirtualizationTypes>
                <supportedUsageClasses><item>on-demand</item></supportedUsageClasses></item></instanceTypeSet>
                """,
            3 => $"""
                <instanceTypeOfferingSet><item><instanceType>{plan.Sku}</instanceType>
                <locationType>availability-zone</locationType><location>{zone}</location></item></instanceTypeOfferingSet>
                """,
            4 => $"""
                <subnetSet><item><subnetId>subnet-00000001</subnetId><vpcId>vpc-00000004</vpcId>
                <ownerId>{Account}</ownerId><state>available</state><availabilityZone>{zone}</availabilityZone>
                <availableIpAddressCount>1</availableIpAddressCount><assignIpv6AddressOnCreation>false</assignIpv6AddressOnCreation>
                <ipv6Native>false</ipv6Native></item></subnetSet>
                """,
            5 => $"""
                <securityGroupInfo><item><groupId>sg-00000002</groupId><vpcId>vpc-00000004</vpcId>
                <ownerId>{Account}</ownerId></item></securityGroupInfo>
                """,
            _ => throw new Exception("Unexpected additional call")
        };
        return $"<{Calls[index]}Response xmlns=\"http://ec2.amazonaws.com/doc/2016-11-15/\"><requestId>test</requestId>{body}</{Calls[index]}Response>";
    }

    public static async Task Run(Plan plan, DateTimeOffset now, Action<bool,string> check)
    {
        var input = LaunchChecks.Input(plan,now);
        foreach (var region in new[] {"ap-northeast-1","ap-northeast-3","us-east-1","us-west-2"})
        {
            var scope = plan.Key.Scope with { Region=region,Zone=region+"a" };
            var sample = LaunchChecks.Input(plan with { Key=plan.Key with { Scope=scope } },now);
            using var fixture = new Fixture(sample,now);
            var draft = await fixture.Draft();
            check(fixture.Acquired==1 && fixture.Sent==6 && draft.ClientToken==plan.Key.Id.ToString("N") &&
                draft.ImageId==plan.ImageId && draft.Placement.AvailabilityZone==scope.Zone &&
                draft.InstanceType.Value==plan.Sku && draft.MaxCount==1 && !draft.NetworkInterfaces.Single().AssociatePublicIpAddress,
                $"one scoped read per service operation and no launch in {region}");
        }

        async Task Reject(string name, string reason, int sent, Action<Fixture> change,
            LaunchInput? source=null, int acquired=1)
        {
            using var fixture = new Fixture(source ?? input,now);
            change(fixture);
            try
            {
                await fixture.Draft();
                throw new Exception($"Unexpected draft for {name}");
            }
            catch (InvalidDataException error) when (error.Message==reason && error.InnerException is null) {}
            catch (OperationCanceledException) when (reason=="cancelled" && fixture.Cancel.IsCancellationRequested) {}
            check(fixture.Sent==sent && fixture.Acquired==acquired,
                $"{name}: expected {sent} calls and {acquired} acquisitions, got {fixture.Sent} and {fixture.Acquired}");
        }

        await Reject("no approval","trial",0,_=>{},input with { Approval=null },0);
        await Reject("unresolved resources","trial",0,_=>{},input with {
            Budget=input.Budget! with { UnresolvedResources=true } },0);
        await Reject("no current trial","changed",0,f=>f.Current=null,acquired:0);
        await Reject("cancelled before credentials","cancelled",0,f=>f.Cancel.Cancel(),acquired:0);
        await Reject("approval withdrawn while fetching credentials","changed",0,
            f=>f.OnAcquire=()=>f.Current=input with { Approval=null });
        await Reject("cancelled while fetching credentials","cancelled",0,f=>f.OnAcquire=f.Cancel.Cancel);
        await Reject("credential acquisition exceeded deadline","observation",0,
            f=>f.OnAcquire=()=>f.Clock.Elapsed=TimeSpan.FromSeconds(31).Ticks);
        await Reject("absent session","credentials",0,f=>f.Session=null);
        await Reject("unavailable credential provider","credentials",0,
            f=>f.OnAcquire=()=>throw new InvalidOperationException("private-provider-error"));
        await Reject("provider cancelled during credentials","cancelled",0,f=>f.OnAcquire=()=>{
            f.Cancel.Cancel();
            throw new InvalidOperationException("private-provider-error");
        });
        await Reject("unavailable budget after identity","unavailable",1,f=>f.Reply=(_,xml)=>{
            f.Read=_=>throw new IOException("private-ledger");
            return xml;
        });
        await Reject("cancel a stalled budget read after the final call","cancelled",6,f=>f.Reply=(i,xml)=>{
            if (i==5) f.Read=t=>{
                f.Cancel.Cancel();
                return new TaskCompletionSource<LaunchInput?>().Task;
            };
            return xml;
        });

        Task Different(int index, string reason, string original, string replacement) =>
            Reject(original+" mismatch",reason,index+1,
                f=>f.Reply=(i,xml)=>i==index ? xml.Replace(original,replacement) : xml);

        await Different(0,"identity",$"<Account>{Account}</Account>","<Account>111111111111</Account>");
        await Different(0,"identity",Role,"DemiglaceTrialRecovery/demiglace-trial-check");
        await Different(0,"identity",Role,Role+"-other");
        await Different(0,"identity","arn:aws:sts::"+Account,"arn:aws:sts::111111111111");
        await Different(1,"image","RunInstances:0002","RunInstances:0102");
        await Different(1,"image",plan.ImageId,"ami-00000123");
        await Different(2,"type","on-demand","spot");
        await Different(3,"offering",plan.Key.Scope.Zone!,"ap-northeast-1b");
        await Different(4,"subnet","subnet-00000001","subnet-00000004");
        await Different(4,"subnet","<availableIpAddressCount>1","<availableIpAddressCount>0");
        await Different(5,"group","vpc-00000004","vpc-00000005");
        await Different(5,"group","sg-00000002","sg-00000005");

        string[] stages = ["identity","image","type","offering","subnet","group"];
        for (var stage=0; stage<Calls.Length; stage++)
        {
            if (stage>0)
                await Different(stage,stages[stage],"<requestId>","<nextToken>more</nextToken><requestId>");
            await Reject("budget changed after "+Calls[stage],"changed",stage+1,f=>f.Reply=(i,xml)=>{
                if (stage==i) f.Current=input with { Budget=input.Budget! with { Active=1 } };
                return xml;
            });
            await Reject("cancel while reading "+Calls[stage],"cancelled",stage+1,f=>f.Reply=(i,xml)=>{
                if (stage==i) f.Cancel.Cancel();
                return xml;
            });
        }
        await Reject("credentials changed scope","changed",1,f=>f.Reply=(_,xml)=>{
            f.Current=input with { Target=input.Target with { Subnet="subnet-00000009" } };
            return xml;
        });
        await Reject("monotonic clock limit at final response","observation",6,f=>f.Reply=(i,xml)=>{
            if (i==5) f.Clock.Elapsed=TimeSpan.FromSeconds(30).Ticks;
            return xml;
        });
        await Reject("wall clock rollback","observation",2,f=>f.Reply=(i,xml)=>{
            if (i==1) f.Clock.At=now.AddSeconds(-1);
            return xml;
        });
        await Reject("expired quote","trial",6,f=>f.Reply=(i,xml)=>{
            if (i==5) f.Clock.At=now.AddSeconds(15);
            return xml;
        },LaunchChecks.Input(plan with { QuoteExpires=now.AddSeconds(15) },now));
        foreach (var code in new[] {HttpStatusCode.Forbidden,HttpStatusCode.TooManyRequests,HttpStatusCode.InternalServerError})
        {
            await Reject("no EC2 retries or raw errors for "+code,"catalog",2,f=>f.Reply=(i,xml)=>{
                if (i!=1) return xml;
                f.Status=code;
                return "<Response><Errors><Error><Code>UnauthorizedOperation</Code><Message>private</Message></Error></Errors></Response>";
            });
        }
        await Reject("identity timeout","catalog",1,f=>f.Reply=(_,_)=>throw new TaskCanceledException("private"));
        await Reject("dropped response","catalog",4,f=>f.Reply=(i,xml)=>
            i==3 ? throw new HttpRequestException("private") : xml);
        await Reject("malformed XML","catalog",3,f=>f.Reply=(i,xml)=>i==2 ? "<Response>" : xml);
    }
}
