using Amazon.EC2;
using Amazon.EC2.Model;
using Demiglace.Cloud;
using Resource = Demiglace.Cloud.Resource;

namespace Demiglace.AwsPoc;

internal sealed record Inventory(
    DescribeInstancesResponse Instances, DescribeVolumesResponse Disks,
    DescribeNetworkInterfacesResponse Nics, DescribeAddressesResponse Ips,
    DescribeSnapshotsResponse Snapshots, bool CreationSettled, bool GuestReady);

internal static class Ec2Probe
{
    static List<Tag> Tags(Plan plan) =>
    [
        new("Project",plan.Key.Project.ToString("N")),
        new("Run",plan.Key.Run.ToString("N")),
        new("Attempt",plan.Key.Id.ToString("N")),
        new("Expires",plan.Deadline.ToUnixTimeSeconds().ToString(System.Globalization.CultureInfo.InvariantCulture))
    ];

    public static RunInstancesRequest Draft(Plan plan, string subnet, string securityGroup, string rootDevice)
    {
        if (plan.Key.Scope.Provider != Provider.Aws || plan.Key.Scope.AccountRef != TrialPolicy.TrialAlias ||
            plan.Purchase != Demiglace.Cloud.Purchase.OnDemand || plan.Key.Id == Guid.Empty ||
            string.IsNullOrWhiteSpace(rootDevice) || string.IsNullOrWhiteSpace(subnet) || string.IsNullOrWhiteSpace(securityGroup))
            throw new ArgumentException("Unexpected trial scope");

        return new RunInstancesRequest
        {
            ImageId = plan.ImageId, InstanceType = InstanceType.FindValue(plan.Sku),
            MinCount = 1, MaxCount = 1, ClientToken = plan.Key.Id.ToString("N"),
            BlockDeviceMappings = [new() { DeviceName=rootDevice, Ebs=new() {
                DeleteOnTermination=true, Encrypted=true, VolumeType=VolumeType.Gp3,
                VolumeSize=50, Iops=3000, Throughput=125 } }],
            CreditSpecification = plan.Sku.Split('.')[0] is "t3" or "t3a"
                ? new() { CpuCredits="standard" } : null,
            MetadataOptions = new() { HttpTokens = HttpTokensState.Required },
            NetworkInterfaces = [new() { DeviceIndex=0, SubnetId=subnet, Groups=[securityGroup],
                AssociatePublicIpAddress=false, DeleteOnTermination=true }],
            TagSpecifications = new[] { ResourceType.Instance, ResourceType.Volume, ResourceType.NetworkInterface }
                .Select(type => new TagSpecification { ResourceType=type, Tags=Tags(plan) }).ToList()
        };
    }

    public static Observation Inspect(Plan plan, Inventory? scan)
    {
        if (scan == null) return new(Presence.Unknown,false,false,[]);
        var resources = new List<Resource>();
        var expected = Tags(plan);
        void Add(string id,ResourceKind kind,List<Tag> tags)
        {
            var owned = expected.All(t => tags.Count(x => x.Key==t.Key)==1 &&
                tags.Any(x => x.Key==t.Key && x.Value==t.Value));
            resources.Add(new(id,kind,owned ? plan.Key : null));
        }
        var ready = false;
        foreach (var vm in scan.Instances.Reservations.SelectMany(r => r.Instances))
        {
            if (vm.State?.Name == InstanceStateName.Terminated) continue;
            Add(vm.InstanceId,ResourceKind.Vm,vm.Tags);
            ready = vm.State?.Name == InstanceStateName.Running && scan.GuestReady;
        }
        foreach (var disk in scan.Disks.Volumes) Add(disk.VolumeId,ResourceKind.Disk,disk.Tags);
        foreach (var nic in scan.Nics.NetworkInterfaces) Add(nic.NetworkInterfaceId,ResourceKind.NetworkInterface,nic.TagSet);
        foreach (var ip in scan.Ips.Addresses) Add(ip.AllocationId,ResourceKind.Address,ip.Tags);
        foreach (var snap in scan.Snapshots.Snapshots) Add(snap.SnapshotId,ResourceKind.Snapshot,snap.Tags);
        var complete = new[] { scan.Instances.NextToken,scan.Disks.NextToken,
            scan.Nics.NextToken,scan.Snapshots.NextToken }.All(string.IsNullOrEmpty);
        var presence = resources.Count > 0 ? Presence.Present :
            complete && scan.CreationSettled ? Presence.ConfirmedAbsent : Presence.Unknown;
        return new(presence,complete,scan.CreationSettled,resources,ready);
    }
}
