using Amazon.EC2;
using Amazon.EC2.Model;
using Demiglace.Cloud;
using System.Globalization;
using System.Net;
using System.Text.RegularExpressions;

namespace Demiglace.AwsPoc;

internal sealed record LaunchTarget(Attempt Attempt, string Account, string Subnet, string SecurityGroup);
internal sealed record LaunchInput(TrialRequest Request, Approval? Approval, Budget? Budget,
    Candidate Candidate, string Basis, bool RequiresGpu, int QuotedDiskGiB, LaunchTarget Target);

internal sealed record LaunchQueries(LaunchTarget Target, DateTimeOffset Started,
    DescribeImagesRequest Images, DescribeInstanceTypesRequest Types,
    DescribeInstanceTypeOfferingsRequest Offers, DescribeSubnetsRequest Subnets,
    DescribeSecurityGroupsRequest Groups);

internal sealed record LaunchScan(LaunchTarget Target, DateTimeOffset Started,
    DescribeImagesResponse Images, DescribeInstanceTypesResponse Types,
    DescribeInstanceTypeOfferingsResponse Offers, DescribeSubnetsResponse Subnets,
    DescribeSecurityGroupsResponse Groups);

internal static class LaunchCheck
{
    public const int DiskGiB = 50;
    public const string RootDevice = "/dev/sda1";

    static int Memory(string sku) => sku switch
    {
        "t3.medium" or "t3a.medium" => 4096,
        "t3.large" or "t3a.large" or "m6i.large" or "m7i.large" => 8192,
        _ => 0
    };

    static bool Id(string? id, string prefix) => id != null &&
        id.StartsWith(prefix, StringComparison.Ordinal) && id.Length - prefix.Length is 8 or 17 &&
        id.AsSpan(prefix.Length).IndexOfAnyExcept("0123456789abcdef") < 0;

    static void Require(bool ok, string reason)
    {
        if (!ok) throw new InvalidDataException(reason);
    }

    static bool CoversDeadline(LaunchInput input, DateTimeOffset now)
    {
        // A stalled guest may incur charges until recovery, beyond the normal test duration.
        var seconds = (int)Math.Ceiling((input.Request.Plan.Deadline-now).TotalSeconds);
        var worst = input.Candidate with { Price=input.Candidate.Price with { Seconds=seconds } };
        var limit = Prices.Compare([worst],now,input.Basis,now.AddSeconds(seconds),input.RequiresGpu);
        return limit.Best?.Total is decimal total && total<=input.Request.ReserveYen;
    }

    static bool CanBoot(string? mode, List<string>? supported) => mode switch
    {
        null or "legacy-bios" => supported?.Contains("legacy-bios")==true,
        "uefi" => supported?.Contains("uefi")==true,
        "uefi-preferred" => supported?.Any(x=>x is "legacy-bios" or "uefi")==true,
        _ => false
    };

    internal static void ValidateInput(LaunchInput input, DateTimeOffset now)
    {
        var plan = input.Request.Plan;
        var scope = plan.Key.Scope;
        var target = input.Target;
        var price = input.Candidate.Price;
        Require(TrialPolicy.Preflight(input.Request,input.Approval,input.Budget,input.Candidate,
            now,input.Basis,input.RequiresGpu)==Block.None, "trial");
        Require(scope.Provider==Provider.Aws && target.Attempt==plan.Key &&
            target.Account==input.Request.AccountId && Regex.IsMatch(target.Account,@"\A[0-9]{12}\z") &&
            scope.Region is "ap-northeast-1" or "ap-northeast-3" or "us-east-1" or "us-west-2" &&
            scope.Zone?.Length==scope.Region.Length+1 && scope.Zone.StartsWith(scope.Region,StringComparison.Ordinal) &&
            char.IsAsciiLetterLower(scope.Zone[^1]) && Id(plan.ImageId,"ami-") &&
            Id(target.Subnet,"subnet-") && Id(target.SecurityGroup,"sg-"), "scope");
        Require(!input.RequiresGpu && Memory(plan.Sku)>0 && price.WindowsIncluded &&
            price.Windows is null or 0 && price.OtherSoftware==0 && price.Storage>0 &&
            price.MinimumSeconds>=60 && input.QuotedDiskGiB==DiskGiB && CoversDeadline(input,now), "price");
    }

    public static LaunchQueries Queries(LaunchInput input, DateTimeOffset now)
    {
        ValidateInput(input,now);
        var plan = input.Request.Plan;
        var target = input.Target;
        return new(target,now,
            new() { Owners=["amazon"], ImageIds=[plan.ImageId] },
            new() { InstanceTypes=[plan.Sku] },
            new() { LocationType=LocationType.AvailabilityZone, Filters=[
                new() { Name="instance-type", Values=[plan.Sku] },
                new() { Name="location", Values=[plan.Key.Scope.Zone] }] },
            new() { SubnetIds=[target.Subnet] },
            new() { GroupIds=[target.SecurityGroup] });
    }

    public static void Validate(LaunchInput input, LaunchScan? scan, DateTimeOffset now)
    {
        // Approvals, reservations and quotes can expire while the catalog is being read.
        ValidateInput(input,now);
        var plan = input.Request.Plan;
        var target = input.Target;
        if (scan==null || scan.Target!=target || scan.Started<input.Candidate.Price.AsOf ||
            scan.Started<input.Approval!.ApprovedAt || scan.Started>now || now-scan.Started>TimeSpan.FromSeconds(30))
            throw new InvalidDataException("observation");

        var image = ValidateImage(scan.Images,plan);
        ValidateType(scan.Types,plan,image);
        ValidateOffering(scan.Offers,plan);
        var subnet = ValidateSubnet(scan.Subnets,target);
        ValidateGroup(scan.Groups,target,subnet);
    }

    internal static Image ValidateImage(DescribeImagesResponse response, Plan plan)
    {
        if (response is not { HttpStatusCode:HttpStatusCode.OK, NextToken:null or "",
                Images:[{} image] } || !MatchesImage(image,plan))
            throw new InvalidDataException("image");
        return image;
    }

    internal static void ValidateType(DescribeInstanceTypesResponse response, Plan plan, Image image)
    {
        if (response is not { HttpStatusCode:HttpStatusCode.OK, NextToken:null or "",
                InstanceTypes:[{} type] } || type.InstanceType?.Value!=plan.Sku ||
            type.VCpuInfo?.DefaultVCpus!=2 || type.MemoryInfo?.SizeInMiB!=Memory(plan.Sku) ||
            type.ProcessorInfo?.SupportedArchitectures?.Contains("x86_64")!=true ||
            type.SupportedRootDeviceTypes?.Contains("ebs")!=true ||
            type.SupportedVirtualizationTypes?.Contains("hvm")!=true ||
            type.SupportedUsageClasses?.Contains("on-demand")!=true ||
            !CanBoot(image.BootMode?.Value,type.SupportedBootModes))
            throw new InvalidDataException("type");
    }

    internal static void ValidateOffering(DescribeInstanceTypeOfferingsResponse response, Plan plan)
    {
        if (response is not { HttpStatusCode:HttpStatusCode.OK, NextToken:null or "",
                InstanceTypeOfferings:[{} offer] } || offer.LocationType?.Value!="availability-zone" ||
            offer.Location!=plan.Key.Scope.Zone || offer.InstanceType?.Value!=plan.Sku)
            throw new InvalidDataException("offering");
    }

    internal static Subnet ValidateSubnet(DescribeSubnetsResponse response, LaunchTarget target)
    {
        if (response is not { HttpStatusCode:HttpStatusCode.OK, NextToken:null or "",
                Subnets:[{} subnet] } || subnet.SubnetId!=target.Subnet || subnet.OwnerId!=target.Account ||
            subnet.State?.Value!="available" || subnet.AvailabilityZone!=target.Attempt.Scope.Zone || !Id(subnet.VpcId,"vpc-") ||
            subnet.AvailableIpAddressCount<=0 || subnet.AssignIpv6AddressOnCreation || subnet.Ipv6Native)
            throw new InvalidDataException("subnet");
        return subnet;
    }

    internal static void ValidateGroup(DescribeSecurityGroupsResponse response, LaunchTarget target, Subnet subnet)
    {
        if (response is not { HttpStatusCode:HttpStatusCode.OK, NextToken:null or "",
                SecurityGroups:[{} group] } || group.GroupId!=target.SecurityGroup ||
            group.OwnerId!=target.Account || group.VpcId!=subnet.VpcId)
            throw new InvalidDataException("group");
    }

    static bool MatchesImage(Image image, Plan plan)
    {
        if (image.DeprecationTime is string end &&
            (!DateTimeOffset.TryParseExact(end,@"yyyy-MM-dd'T'HH:mm:ss.FFFFFFF'Z'",
                CultureInfo.InvariantCulture,DateTimeStyles.AssumeUniversal,out var until) || until<=plan.Deadline))
            return false;

        // SQL, BYOL and Core images cannot inherit the estimate for the desktop test.
        return image.ImageId==plan.ImageId && image.Public && image.ImageOwnerAlias=="amazon" &&
            image.State?.Value=="available" && image.ImageType?.Value=="machine" &&
            Regex.IsMatch(image.Name ?? "",@"\AWindows_Server-2022-English-Full-Base-[0-9]{4}\.[0-9]{2}\.[0-9]{2}\z") &&
            image.Platform==PlatformValues.Windows && image.PlatformDetails=="Windows" &&
            image.UsageOperation=="RunInstances:0002" && image.ProductCodes is [] &&
            image.Architecture?.Value=="x86_64" && image.VirtualizationType?.Value=="hvm" &&
            image.EnaSupport && image.RootDeviceType?.Value=="ebs" && image.RootDeviceName==RootDevice &&
            image.BlockDeviceMappings is [{ NoDevice:null, VirtualName:null,
                Ebs:{ VolumeSize:>0 and <=DiskGiB } ebs } root] &&
            root.DeviceName==image.RootDeviceName && Id(ebs.SnapshotId,"snap-");
    }
}
