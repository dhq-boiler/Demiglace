using Amazon.EC2;
using Amazon.EC2.Model;
using Demiglace.AwsPoc;
using Demiglace.Cloud;
using State = Demiglace.Cloud.State;

if (args is ["observe" or "observe-once" or "watch" or "watch-once" or "supervise" or "supervise-receipt" or "watch-child" or "notify-creation", var directory])
{
    try
    {
        if (args[0]=="watch-child")
        {
            // The supervisor owns the write end. Never leave an orphan holding watch.lock.
            _ = Task.Run(() => { Console.ReadLine(); Environment.Exit(2); });
        }
        Environment.ExitCode=args[0]=="notify-creation" ? await Watcher.NotifyCreation(directory)
            : args[0] is "observe" or "observe-once" ? await Watcher.Observe(directory,args[0]=="observe-once")
            : args[0] is "supervise" or "supervise-receipt" ? await Supervisor.Run(directory,args[0]=="supervise-receipt")
            : await Watcher.Run(directory,args[0]=="watch-once",args[0]=="watch-child");
    }
    catch (Exception error)
    {
        Console.Error.WriteLine("Watcher stopped: "+error.GetType().Name);
        Environment.ExitCode=2;
    }
    return;
}

if (args is ["recheck", var stateDirectory])
{
    try
    {
        Environment.ExitCode=Watcher.Recheck(stateDirectory,Console.ReadLine() ?? "") ? 0 : 5;
    }
    catch (Exception error)
    {
        Console.Error.WriteLine("Recheck stopped: "+error.GetType().Name);
        Environment.ExitCode=2;
    }
    return;
}

if (args is ["cleanup-check",var folder,var priorAttempt])
{
    // Probe only the cleanup veto. No approval, pricing or provider operation is performed.
    var emptyLedger=new Budget(TrialPolicy.Month(DateTimeOffset.UtcNow),0,0,0,0);
    Environment.ExitCode=Guid.TryParse(priorAttempt,out var prior) &&
        !Watcher.GuardCleanup(folder,prior,emptyLedger).UnresolvedResources ? 0 : 5;
    return;
}

if (args is ["--monitored-launch-fixture", var monitorFolder])
{
    await LaunchSubmissionChecks.Wire(monitorFolder);
    return;
}

if (args is ["--lost-launch-fixture", var testFolder, var testAttempt])
{
    await LaunchSubmissionChecks.LostReply(testFolder,Guid.ParseExact(testAttempt,"N"));
    return;
}

if (args.Length == 1) { FixtureCheck.Verify(args[0]); return; }

var now = DateTimeOffset.UnixEpoch;
var key = new Attempt(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),
    new(Provider.Aws,TrialPolicy.TrialAlias,"ap-northeast-1","ap-northeast-1a"));
var plan = new Plan(key,"t3.medium",Demiglace.Cloud.Purchase.OnDemand,"ami-0123456789abcdef0","recipe","app","pdb","policy",
    "quote",now.AddMinutes(10),now.AddMinutes(30));
var request = LaunchChecks.Draft(plan,now);
var count = 0;
void Check(bool ok,string name)
{
    if (!ok) throw new Exception(name);
    count++;
}
List<Tag> Tags() => request.TagSpecifications[0].Tags.Select(t => new Tag(t.Key,t.Value)).ToList();
Check(request.ClientToken==key.Id.ToString("N") && request.MinCount==1 && request.MaxCount==1,"one VM");
Check(request.TagSpecifications.Select(t => t.ResourceType).ToHashSet()
    .SetEquals([ResourceType.Instance,ResourceType.Volume,ResourceType.NetworkInterface]),"tracked types");
Check(request.TagSpecifications.All(t => t.Tags.Count==4 && t.Tags.Any(x=>x.Key=="Attempt" &&
    x.Value==request.ClientToken)),"ownership");
Check(!request.NetworkInterfaces.Single().AssociatePublicIpAddress &&
    request.MetadataOptions.HttpTokens==HttpTokensState.Required,"network defaults");

var rootDisk = request.BlockDeviceMappings.Single().Ebs;
Check(rootDisk.DeleteOnTermination && rootDisk.Encrypted && rootDisk.VolumeType==VolumeType.Gp3 &&
    rootDisk.VolumeSize==50 && rootDisk.Iops==3000 && rootDisk.Throughput==125,"fixed trial disk");
LaunchChecks.Run(plan,now,Check);
await LaunchCatalogChecks.Run(plan,now,Check);
await LaunchSubmissionChecks.Run(plan,now,Check);

var sent = new State(Dispatched:true,Authorized:true);
var empty = new Inventory(new(),new(),new(),new(),new(),true,false);
var vm = new Instance { InstanceId="i-test", State=new() { Name=InstanceStateName.Running }, Tags=Tags() };
var live = empty with { Instances=new() { Reservations=[new() { Instances=[vm] }] }, GuestReady=true };
void Expect(Next expected,Inventory? scan,State? state=null,int minutes=0)
{
    var action = Lifecycle.Decide(plan,state ?? sent,Ec2Probe.Inspect(plan,scan),now.AddMinutes(minutes));
    Check(action==expected,$"Expected {expected}, got {action}");
}

Expect(Next.Reconcile,null);
Expect(Next.Reconcile,empty with { CreationSettled=false });
Expect(Next.Reconcile,empty with { Disks=new() { NextToken="more" } });
Expect(Next.Alert,null,minutes:30);
Expect(Next.Run,live);
Expect(Next.Reconcile,live with { GuestReady=false });
Expect(Next.Collect,live,sent with { Stop=true });
Expect(Next.Reclaim,live,sent with { Finished=true,Evidence=Evidence.Failed });
Expect(Next.Reclaim,live,sent with { Finished=true,Evidence=Evidence.Uploading },30);
Expect(Next.Alert,live,sent with { Reclaiming=true,Overdue=true });

var disk = new Volume { VolumeId="vol-test", Tags=Tags() };
var remaining = empty with {
    Disks=new() { Volumes=[disk] },
    Nics=new() { NetworkInterfaces=[new() { NetworkInterfaceId="eni-test",TagSet=Tags() }] },
    Ips=new() { Addresses=[new() { AllocationId="eipalloc-test", Tags=Tags() }] },
    Snapshots=new() { Snapshots=[new() { SnapshotId="snap-test", Tags=Tags() }] }
};
vm.State.Name = InstanceStateName.Terminated;
var residual = remaining with { Instances=live.Instances };
Check(Ec2Probe.Inspect(plan,residual).Resources.Count==4,"four residuals after termination");
Expect(Next.Reclaim,residual);
disk.Tags.RemoveAt(0);
Expect(Next.Alert,residual);
disk.Tags=Tags();
disk.Tags.Add(new Tag("Attempt","another"));
Expect(Next.Alert,residual);
Expect(Next.Closed,live);
Expect(Next.Closed,empty);

var dir = Directory.CreateTempSubdirectory("dg-aws-");
try
{
    var path = Path.Combine(dir.FullName,"dispatch.json");
    using (var file = File.Open(path,FileMode.CreateNew,FileAccess.Write))
    {
        System.Text.Json.JsonSerializer.Serialize(file,new { Plan=plan, State=sent });
        file.Flush(true);
    }
    using var journal = System.Text.Json.JsonDocument.Parse(File.ReadAllBytes(path));
    var recovered = System.Text.Json.JsonSerializer.Deserialize<Plan>(journal.RootElement.GetProperty("Plan"))!;
    var state = System.Text.Json.JsonSerializer.Deserialize<State>(journal.RootElement.GetProperty("State"))!;
    Check(recovered==plan && state==sent,"restart");
    Check(Lifecycle.Decide(recovered,state,Ec2Probe.Inspect(recovered,null),now)==Next.Reconcile,"lost response");
    Check(Lifecycle.Decide(recovered,state,Ec2Probe.Inspect(recovered,remaining),now)==Next.Alert,"foreign disk");
}
finally { dir.Delete(true); }
RecoveryChecks.Run(plan,request,now,Check);
Console.WriteLine($"PASS {count} AWS offline checks");
