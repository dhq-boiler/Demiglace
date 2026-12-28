using Amazon.EC2;
using Amazon.EC2.Model;
using Amazon.Runtime;
using Amazon.SecurityToken;
using Amazon.SecurityToken.Model;
using System.Net;

namespace Demiglace.AwsPoc;

internal static class LaunchCatalog
{
    static readonly TimeSpan Limit = TimeSpan.FromSeconds(30);

    // SDK-wide caching could reuse a different attempt's handler or outlive the observation.
    internal sealed class Transport(HttpClient client) : HttpClientFactory
    {
        public override HttpClient CreateHttpClient(IClientConfig config) => client;
        public override bool UseSDKHttpClientCaching(IClientConfig config) => false;
        public override bool DisposeHttpClientsAfterUse(IClientConfig config) => false;
    }

    internal static T Configure<T>(string service, string region, Transport transport) where T : ClientConfig, new()
        => new()
        {
            ServiceURL=$"https://{service}.{region}.amazonaws.com",
            AuthenticationRegion=region, IgnoreConfiguredEndpointUrls=true, AllowAutoRedirect=false,
            RetryMode=RequestRetryMode.Standard, MaxErrorRetry=0, DisableLogging=true,
            HttpClientFactory=transport
        };

    static async Task<SessionAWSCredentials> TemporarySession(
        Func<CancellationToken,Task<SessionAWSCredentials>> acquire, CancellationToken token)
    {
        try
        {
            var supplied = await acquire(token).WaitAsync(token);
            var values = supplied?.GetCredentials();
            if (values!=null && !string.IsNullOrWhiteSpace(values.AccessKey) &&
                !string.IsNullOrWhiteSpace(values.SecretKey) && !string.IsNullOrWhiteSpace(values.Token))
                return new SessionAWSCredentials(values.AccessKey,values.SecretKey,values.Token);
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            // A provider exception can include a command line, token or profile path.
            token.ThrowIfCancellationRequested();
        }
        throw new InvalidDataException("credentials");
    }

    public static async Task<RunInstancesRequest> DraftAsync(LaunchInput input,
        Func<CancellationToken,Task<LaunchInput?>> current, Func<CancellationToken,Task<SessionAWSCredentials>> acquire,
        CancellationToken cancellation, TimeProvider? time=null, Func<HttpMessageHandler>? handler=null)
    {
        var clock = time ?? TimeProvider.System;
        var tick = clock.GetTimestamp();
        using var deadline = new CancellationTokenSource(Limit,clock);
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(cancellation,deadline.Token);
        var token = linked.Token;
        var queries = LaunchCheck.Queries(input,clock.GetUtcNow());
        var plan = input.Request.Plan;
        var region = plan.Key.Scope.Region;

        async Task<DateTimeOffset> Confirm()
        {
            token.ThrowIfCancellationRequested();
            LaunchInput? latest;
            try { latest = await current(token).WaitAsync(token); }
            catch (Exception error) when (error is not OutOfMemoryException)
            {
                token.ThrowIfCancellationRequested();
                throw new InvalidDataException("unavailable");
            }
            if (latest!=input) throw new InvalidDataException("changed");
            var now = clock.GetUtcNow();
            if (clock.GetElapsedTime(tick)>=Limit || now<queries.Started || now-queries.Started>=Limit)
                throw new InvalidDataException("observation");
            LaunchCheck.ValidateInput(input,now);
            token.ThrowIfCancellationRequested();
            return now;
        }

        try
        {
            await Confirm();
            var session = await TemporarySession(acquire,token);
            using var http = new HttpClient(handler is null
                ? new SocketsHttpHandler { AllowAutoRedirect=false, UseProxy=false, UseCookies=false,
                    ConnectTimeout=TimeSpan.FromSeconds(2) }
                : handler()) { Timeout=TimeSpan.FromSeconds(5) };
            var transport = new Transport(http);
            using var sts = new AmazonSecurityTokenServiceClient(session,
                Configure<AmazonSecurityTokenServiceConfig>("sts",region,transport));
            await Confirm();
            var identity = await sts.GetCallerIdentityAsync(new GetCallerIdentityRequest(),token);
            var role = $"arn:aws:sts::{input.Target.Account}:assumed-role/DemiglaceTrialPreflight/demiglace-trial-check";
            if (identity.HttpStatusCode!=HttpStatusCode.OK || identity.Account!=input.Target.Account || identity.Arn!=role)
                throw new InvalidDataException("identity");

            using var ec2 = new AmazonEC2Client(session,Configure<AmazonEC2Config>("ec2",region,transport));
            await Confirm();
            var images = await ec2.DescribeImagesAsync(queries.Images,token);
            var image = LaunchCheck.ValidateImage(images,plan);
            await Confirm();
            var types = await ec2.DescribeInstanceTypesAsync(queries.Types,token);
            LaunchCheck.ValidateType(types,plan,image);
            await Confirm();
            var offers = await ec2.DescribeInstanceTypeOfferingsAsync(queries.Offers,token);
            LaunchCheck.ValidateOffering(offers,plan);
            await Confirm();
            var subnets = await ec2.DescribeSubnetsAsync(queries.Subnets,token);
            var subnet = LaunchCheck.ValidateSubnet(subnets,input.Target);
            await Confirm();
            var groups = await ec2.DescribeSecurityGroupsAsync(queries.Groups,token);
            var scan = new LaunchScan(queries.Target,queries.Started,images,types,offers,subnets,groups);
            return Ec2Probe.Draft(input,scan,await Confirm());
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested)
        {
            throw new OperationCanceledException(cancellation);
        }
        catch (Exception error) when (error is AmazonClientException or AmazonServiceException or
                                      HttpRequestException or OperationCanceledException or System.Xml.XmlException)
        {
            // SDK failures may include response text, identifiers and request details.
            throw new InvalidDataException("catalog");
        }
    }
}
