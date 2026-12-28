using Amazon.EC2;
using Amazon.EC2.Model;
using Demiglace.Cloud;
using System.Net;

namespace Demiglace.AwsPoc;

internal static class LaunchChecks
{
    internal static LaunchInput Input(Plan plan, DateTimeOffset now)
    {
        var request = new TrialRequest(plan,Payload.SyntheticFixture|Payload.Binary,
            Payload.TargetVideo,500,"000000000000");
        var approval = new Approval(request,"test-admin","project-owner","test-os",
            request.AccountId,"test-region",now,now.AddHours(1));
        var price = new Estimate(plan.QuoteId,plan.Key.Scope,plan.Sku,plan.ImageId,plan.Purchase,
            now,plan.QuoteExpires,"test-jpy",10,600,60,1,true,0,1,5,0,0,0);
        var candidate = new Candidate(price,new(true,true,false,true,true,false,false,false));
        return new(request,approval,new(TrialPolicy.Month(now),0,0,0,0),candidate,price.Basis,false,50,
            new(plan.Key,request.AccountId,"subnet-00000001","sg-00000002"));
    }

    static LaunchScan Sample(LaunchInput input, DateTimeOffset now)
    {
        var plan = input.Request.Plan;
        var queries = LaunchCheck.Queries(input,now);
        var target = queries.Target;
        var zone = plan.Key.Scope.Zone;
        var machine = InstanceType.FindValue(plan.Sku);
        return new(target,queries.Started,
            new() { HttpStatusCode=HttpStatusCode.OK, Images=[new() {
                ImageId=plan.ImageId, Public=true, ImageOwnerAlias="amazon", ImageType="machine",
                Name="Windows_Server-2022-English-Full-Base-2026.12.01", State="available",
                Platform="windows", PlatformDetails="Windows", UsageOperation="RunInstances:0002",
                Architecture="x86_64", VirtualizationType="hvm", EnaSupport=true,
                RootDeviceType="ebs", RootDeviceName="/dev/sda1",
                BlockDeviceMappings=[new() { DeviceName="/dev/sda1",
                    Ebs=new() { SnapshotId="snap-00000003",VolumeSize=50 } }]
            }] },
            new() { HttpStatusCode=HttpStatusCode.OK, InstanceTypes=[new() {
                InstanceType=machine, VCpuInfo=new() { DefaultVCpus=2 },
                MemoryInfo=new() { SizeInMiB=plan.Sku.EndsWith(".medium",StringComparison.Ordinal) ? 4096 : 8192 },
                ProcessorInfo=new() { SupportedArchitectures=["x86_64"] }, SupportedBootModes=["legacy-bios","uefi"],
                SupportedRootDeviceTypes=["ebs"], SupportedUsageClasses=["on-demand","spot"],
                SupportedVirtualizationTypes=["hvm"]
            }] },
            new() { HttpStatusCode=HttpStatusCode.OK, InstanceTypeOfferings=[new() {
                InstanceType=machine,LocationType="availability-zone",Location=zone
            }] },
            new() { HttpStatusCode=HttpStatusCode.OK, Subnets=[new() {
                SubnetId=target.Subnet, VpcId="vpc-00000004", OwnerId=target.Account, State="available",
                AvailabilityZone=zone, AvailableIpAddressCount=1
            }] },
            new() { HttpStatusCode=HttpStatusCode.OK, SecurityGroups=[new() {
                GroupId=target.SecurityGroup, VpcId="vpc-00000004", OwnerId=target.Account
            }] });
    }

    public static RunInstancesRequest Draft(Plan plan, DateTimeOffset now)
    {
        var input = Input(plan,now);
        return Ec2Probe.Draft(input,Sample(input,now),now);
    }

    public static void Run(Plan plan, DateTimeOffset now, Action<bool,string> check)
    {
        foreach (var sku in new[] { "t3.medium","t3a.medium","t3.large","t3a.large","m6i.large","m7i.large" })
        {
            var draft = Draft(plan with { Sku=sku },now);
            check(draft.CreditSpecification?.CpuCredits==(sku[0]=='t' ? "standard" : null) &&
                draft.Placement.AvailabilityZone==plan.Key.Scope.Zone && draft.Placement.Tenancy.Value=="default" &&
                draft.ImageId==plan.ImageId && draft.InstanceType.Value==sku &&
                draft.NetworkInterfaces.Single().SubnetId=="subnet-00000001" &&
                draft.NetworkInterfaces.Single().Groups.Single()=="sg-00000002" &&
                draft.BlockDeviceMappings.Single().DeviceName=="/dev/sda1",sku);
        }
        var input = Input(plan,now);
        var queries = LaunchCheck.Queries(input,now);
        check(queries.Target==input.Target && queries.Started==now &&
            queries.Images.Owners is ["amazon"] && queries.Images.ImageIds.Single()==plan.ImageId,
            "scope the catalog to one owner, image and account");
        check(queries.Types.InstanceTypes.Single()==plan.Sku &&
            queries.Offers.LocationType==LocationType.AvailabilityZone &&
            queries.Offers.Filters.Count==2 &&
            queries.Offers.Filters.Single(f=>f.Name=="location").Values.Single()==plan.Key.Scope.Zone &&
            queries.Offers.Filters.Single(f=>f.Name=="instance-type").Values.Single()==plan.Sku,
            "one type and one availability zone");
        check(queries.Subnets.SubnetIds.Single()==input.Target.Subnet &&
            queries.Groups.GroupIds.Single()==input.Target.SecurityGroup,"named network resources only");
        try
        {
            LaunchCheck.Queries(input with { Approval=null },now);
            throw new Exception("unapproved catalog query");
        }
        catch (InvalidDataException failure) { check(failure.Message=="trial","approval before query"); }
        var valid = Sample(input,now);
        var price = input.Candidate.Price;
        void Reject(string reason, LaunchInput trial, LaunchScan? scan, DateTimeOffset? at=null)
        {
            try { Ec2Probe.Draft(trial,scan,at ?? now); }
            catch (InvalidDataException failure) { check(failure.Message==reason,$"{reason}: {failure.Message}"); return; }
            throw new Exception($"unexpected draft: {reason}");
        }
        void Change(string reason, Action<LaunchScan> change)
        {
            var scan = Sample(input,now);
            change(scan);
            Reject(reason,input,scan);
        }
        void Price(string reason, Estimate changed) =>
            Reject(reason,input with { Candidate=input.Candidate with { Price=changed } },valid);
        void Image(Action<Image> change) => Change("image",scan=>change(scan.Images.Images.Single()));
        void Machine(Action<InstanceTypeInfo> change) => Change("type",scan=>change(scan.Types.InstanceTypes.Single()));

        var preferred = Sample(input,now);
        preferred.Images.Images[0].BootMode="uefi-preferred";
        preferred.Images.Images[0].DeprecationTime="1970-01-01T00:30:01.000Z";
        preferred.Images.Images[0].BlockDeviceMappings[0].Ebs.VolumeSize=30;
        foreach (var supported in new[] { "legacy-bios","uefi" })
        {
            preferred.Types.InstanceTypes[0].SupportedBootModes=[supported];
            check(Ec2Probe.Draft(input,preferred,now).BlockDeviceMappings.Single().Ebs.VolumeSize==50,
                $"grow to quoted capacity, {supported}");
        }
        Reject("trial",input with { Approval=null },valid);
        Reject("trial",input with { Budget=input.Budget! with { Active=1 } },valid);
        Reject("trial",input with { Budget=input.Budget! with { SettledYen=2501 } },valid);
        Reject("trial",input with { Budget=input.Budget! with { UnresolvedResources=true } },valid);
        Reject("trial",Input(plan with { Purchase=Demiglace.Cloud.Purchase.Spot },now),valid);
        Reject("trial",input,valid,plan.QuoteExpires);
        var brief = Input(plan with { QuoteExpires=now.AddSeconds(20) },now);
        Reject("trial",brief,Sample(brief,now),now.AddSeconds(20));
        Price("trial",price with { Sku="m6i.large" });
        Price("trial",price with { WindowsImage="ami-00000004" });
        Price("trial",price with { Scope=price.Scope with { Zone="ap-northeast-1b" } });
        Price("trial",price with { Storage=401 });
        Price("price",price with { WindowsIncluded=false });
        Price("price",price with { MinimumSeconds=0 });
        Price("price",price with { YenPerMinute=17 });
        Price("price",price with { Storage=196 });
        var exact = input with { Candidate=input.Candidate with { Price=price with { Storage=195,Windows=null } } };
        check(Ec2Probe.Draft(exact,valid,now).MaxCount==1,"covered through deadline at exactly 500 yen");
        Price("price",price with { Windows=1 });
        Price("price",price with { Storage=0 });
        Price("price",price with { OtherSoftware=1 });
        Reject("price",input with { QuotedDiskGiB=30 },valid);
        Reject("price",Input(plan with { Sku="unknown.large" },now),valid);
        Reject("scope",input with { Target=input.Target with { Account="111111111111" } },valid);
        Reject("scope",input with { Target=input.Target with { Subnet="" } },valid);
        Reject("observation",input,null);
        Reject("observation",input,valid with { Target=input.Target with {
            Attempt=plan.Key with { Id=Guid.NewGuid() } } });
        Reject("observation",input,valid with { Started=now.AddSeconds(1) });
        Reject("observation",input,valid with { Started=now.AddSeconds(-1) });
        Reject("observation",input,valid,now.AddSeconds(31));
        check(Ec2Probe.Draft(input,valid,now.AddSeconds(30)).MaxCount==1,"fresh through 30 s");

        Change("image",s=>s.Images.NextToken="more");
        Change("image",s=>s.Images.Images.Clear());
        Change("image",s=>s.Images.Images.Add(s.Images.Images[0]));
        Change("image",s=>s.Images.HttpStatusCode=HttpStatusCode.Forbidden);
        Image(i=>i.ImageId="ami-00000009");
        Image(i=>i.ImageOwnerAlias="aws-marketplace");
        Image(i=>i.Public=false);
        Image(i=>i.Name=i.Name.Replace("Full","Core"));
        Image(i=>i.State="pending");
        Image(i=>i.Platform=null);
        Image(i=>i.PlatformDetails="Windows BYOL");
        Image(i=>i.UsageOperation="RunInstances:0006");
        Image(i=>i.ProductCodes.Add(new()));
        Image(i=>i.Architecture="arm64");
        Image(i=>i.DeprecationTime="1970-01-01T00:30:00.000Z");
        Image(i=>i.DeprecationTime="bad");
        Image(i=>i.BlockDeviceMappings.Add(new()));
        Image(i=>i.BlockDeviceMappings[0].Ebs.VolumeSize=51);
        Image(i=>i.BlockDeviceMappings[0].Ebs.VolumeSize=0);
        Image(i=>i.BlockDeviceMappings[0].Ebs.SnapshotId=null);
        Image(i=>i.BlockDeviceMappings[0].DeviceName="/dev/sdb");
        Image(i=>i.BlockDeviceMappings[0].NoDevice="");
        Change("type",s=>s.Types.NextToken="more");
        Machine(t=>t.InstanceType="m6i.large");
        Machine(t=>t.VCpuInfo.DefaultVCpus=1);
        Machine(t=>t.MemoryInfo.SizeInMiB=8192);
        Machine(t=>t.ProcessorInfo.SupportedArchitectures=["arm64"]);
        Machine(t=>t.SupportedBootModes=["uefi"]);
        Change("type",s=>s.Images.Images[0].BootMode="unknown");
        Change("type",s=> { s.Images.Images[0].BootMode="uefi"; s.Types.InstanceTypes[0].SupportedBootModes=["legacy-bios"]; });
        Machine(t=>t.SupportedVirtualizationTypes=[]);
        Machine(t=>t.SupportedRootDeviceTypes=["instance-store"]);
        Machine(t=>t.SupportedUsageClasses=["spot"]);
        Change("offering",s=>s.Offers.NextToken="more");
        Change("offering",s=>s.Offers.InstanceTypeOfferings.Clear());
        Change("offering",s=>s.Offers.InstanceTypeOfferings[0].LocationType="region");
        Change("offering",s=>s.Offers.InstanceTypeOfferings[0].Location="ap-northeast-1b");
        Change("offering",s=>s.Offers.InstanceTypeOfferings[0].InstanceType="m6i.large");
        Change("subnet",s=>s.Subnets.NextToken="more");
        Change("subnet",s=>s.Subnets.Subnets[0].OwnerId="111111111111");
        Change("subnet",s=>s.Subnets.Subnets[0].SubnetId="subnet-00000002");
        Change("subnet",s=>s.Subnets.Subnets[0].AvailabilityZone="ap-northeast-1b");
        Change("subnet",s=>s.Subnets.Subnets[0].AvailableIpAddressCount=0);
        Change("subnet",s=>s.Subnets.Subnets[0].AssignIpv6AddressOnCreation=true);
        Change("group",s=>s.Groups.NextToken="more");
        Change("group",s=>s.Groups.SecurityGroups[0].GroupId="sg-00000003");
        Change("group",s=>s.Groups.SecurityGroups[0].VpcId="vpc-00000005");
        Change("group",s=>s.Groups.SecurityGroups[0].OwnerId="111111111111");
    }
}
