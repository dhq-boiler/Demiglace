using Amazon.EC2;
using Amazon.EC2.Model;
using System.Text.Json;
using Demiglace.Cloud;

namespace Demiglace.AwsPoc;

internal static class RecoveryChecks
{
    public static void Run(Plan plan, RunInstancesRequest request, DateTimeOffset start, Action<bool,string> check)
    {
        var lease = new Lease(plan,"test-account",start,"i-test","vol-test","eni-test");
        var tags = request.TagSpecifications[0].Tags;
        var vm = new Instance { InstanceId="i-test", State=new() { Name=InstanceStateName.Running }, Tags=tags };
        var empty = new Inventory(new(),new(),new(),new(),new(),true,false);
        var live = empty with { Instances=new() { Reservations=[new() { Instances=[vm] }] } };
        var disk = new Volume { VolumeId="vol-test", State=VolumeState.Available, Tags=tags };
        var residual = empty with { Disks=new() { Volumes=[disk] } };
        var nic = empty with { Nics=new() { NetworkInterfaces=[new() { NetworkInterfaceId="eni-test",TagSet=tags }] } };
        Decision Step(int seconds, Inventory? inv, Watch? saved=null, bool stop=false,
            int age=0, int delay=0, bool failed=false, Lease? entry=null, bool? gone=null)
        {
            var now = start.AddSeconds(seconds);
            var scan = inv == null ? null : new Scan(plan.Key,lease.Account,now.AddSeconds(-delay),inv,
                gone ?? inv.Instances.Reservations.Count == 0);
            return Recovery.Tick(entry ?? lease,saved ?? new(plan.Key),scan,now,now.AddSeconds(-age),stop,failed);
        }

        check(Step(1499,live).Action==RecoveryAction.Monitor,"before reserve");
        check(Step(1500,live) is { Action: RecoveryAction.Terminate, Target:"i-test", Alert:null },"25 minute reserve");
        check(Step(1800,live) is { Alert:"deadline",Action:RecoveryAction.Terminate },"overrun still reclaims");
        check(Step(1800,null) is { Alert:"deadline",Action:RecoveryAction.Inspect },"network outage");
        check(Step(90,live,age:60) is { Action:RecoveryAction.Terminate, Alert:"heartbeat" },"controller lost");
        check(Step(90,live,stop:true).Action==RecoveryAction.Terminate,"cancel");
        check(Step(90,live,failed:true) is { Alert:"cleanup-failed", State.Draining:true },"failed");
        var saved = JsonSerializer.Deserialize<Watch>(JsonSerializer.Serialize(Step(90,live,stop:true).State));
        var wrongWatch = new Watch(plan.Key with { Id=Guid.NewGuid() },true);
        check(Step(120,live,wrongWatch).Alert=="invalid-lease","wrong journal");
        check(Step(120,live,saved).Action==RecoveryAction.Terminate,"restart does not resume");
        check(Step(120,live,saved,delay:30).Action==RecoveryAction.Inspect,"stale");
        check(Step(120,live,saved,entry:lease with { Account="foreign" }).Alert=="scope","account");
        check(Step(120,live,saved,entry:lease with { InstanceId="i-other" }).Alert=="ownership","vm binding");
        check(Step(120,live,saved,entry:lease with { InstanceId=null }).Alert=="unbound","lost response");
        check(Step(120,live,saved,entry:lease with { Submitted=start.AddMinutes(-1) }).Alert=="invalid-lease","duration");
        check(Step(120,live with { Disks=new() { NextToken="more" } },saved).Action==RecoveryAction.Inspect,"pagination");
        check(Step(120,live with { CreationSettled=false },saved).Action==RecoveryAction.Inspect,"not settled");
        vm.Tags=tags.Skip(1).ToList();
        check(Step(120,live,saved).Alert=="ownership","missing tag");
        vm.Tags=tags;
        vm.State.Name=InstanceStateName.ShuttingDown;
        check(Step(150,live,saved).Action==RecoveryAction.Inspect,"termination in progress");
        check(Step(180,residual,saved) is { Action:RecoveryAction.DeleteDisk, Target:"vol-test" },"orphan");
        disk.Attachments=[new() { InstanceId="i-foreign" }];
        check(Step(180,residual,saved).Target==null,"attached");
        disk.Attachments=[];
        disk.State=VolumeState.InUse;
        check(Step(180,residual,saved).Target==null,"busy disk");
        check(Step(1800,nic,saved) is { Target:null, Alert:"deadline" },"remaining nic");
        check(Step(190,empty with { Ips=new() { Addresses=[new() { AllocationId="ip",Tags=tags }] } },saved)
            .Alert=="ownership","unexpected address");
        disk.State=VolumeState.Available;
        check(Step(180,residual,saved,gone:false).Target==null,"no disk delete on missing VM proof");
        check(Step(180,live,saved,gone:true).Alert=="contradictory-inventory","conflicting scan");
        var first = Step(200,empty,saved);
        check(first.Action==RecoveryAction.Inspect,"empty once");
        var second = Step(220,empty,first.State);
        check(second.Action==RecoveryAction.Inspect,"empty too soon");
        check(Step(230,empty,second.State).Action==RecoveryAction.Closed,"empty twice");
        check(Step(230,empty,Step(210,null,first.State).State).Action==RecoveryAction.Inspect,"gap");
        var rejected = lease with { InstanceId=null, RootDiskId=null, PrimaryNicId=null, Rejected=true };
        check(Step(230,empty,Step(200,empty,entry:rejected).State,entry:rejected).Action==RecoveryAction.Closed,
            "capacity rejection and confirmed absence");
        check(Step(230,live,entry:rejected).Alert=="conflicting-rejection","conflicting rejection");
    }
}
