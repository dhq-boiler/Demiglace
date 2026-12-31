using System.Text.Json;
using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record RoutineSetup(Guid RequestId,int ServiceRevision,string Name,string Procedure,int EveryHours,
    DateTimeOffset FirstDue,Guid Owner);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record RoutineUpdate(Guid RequestId,int Revision,string Action,string Result,
    string? Proof=null,Guid? File=null,Guid? Owner=null);
record ServiceRoutine(int Number,string Name,string Procedure,int EveryHours,DateTimeOffset FirstDue,
    int Revision,int Cycle,Guid Owner,string Assignee,string? LastResult,bool Retired);
record RoutineState(ServiceRoutine Job,string State,DateTimeOffset Due,int Late,string? LastResult);
record RoutineEntry(int Revision,int Cycle,string Action,string Result,string? Proof,Guid? File,DateTimeOffset Due,
    bool Late,DateTimeOffset At,string Actor,string Assignee,int ServiceRevision);
sealed partial class Store
{
    static string RoutineRoot(Guid p,int n)=>ServiceKey(p,n)+"/routines";
    static string RoutineKey(Guid p,int n,int job)=>$"{RoutineRoot(p,n)}/{job}";
    static RoutineState TrackCycle(ServiceRoutine row,DateTimeOffset now)
    {
        var period=row.EveryHours*TimeSpan.TicksPerHour;
        var due=row.FirstDue.AddTicks(period*row.Cycle);
        if(row.Retired)return new(row,"retired",due,0,row.LastResult);
        var diff=now.UtcTicks-due.UtcTicks;
        var late=diff>0?checked((int)((diff-1)/period+1)):0;
        return new(row,late>0?"overdue":diff<=-period?"future":"pending",due,late,row.LastResult);
    }

    RoutineState[] ListRoutines(Guid p,int n,DateTimeOffset now)=>
        Enumerable.Range(1,Count(RoutineRoot(p,n))).Select(i=>TrackCycle(
            Load<ServiceRoutine>(RoutineKey(p,n,i))??throw new Denied(503),now)).OrderBy(x=>x.Job.Retired)
            .ThenBy(x=>x.Due).ToArray();

    object RoutineView(Project p,Human actor,Grant grant,int number,RoutineState state)
    {
        var job=state.Job;
        var assigned=Operator(p,job.Owner)!=null;
        var manage=grant.Allows("manage") && grant.Allows("write");
        var events=Enumerable.Range(1,job.Revision).Select(i=>
        {
            var step=Load<RoutineEntry>($"{RoutineKey(p.Id,number,job.Number)}/log/{i}")??throw new Denied(503);
            var file=OpsFile(p.Id,step.File,grant,false);
            var restricted=step.File!=null && file==null;
            return new {step.Revision,step.Cycle,step.Action,step.Due,step.Late,step.At,step.Actor,step.Assignee,
                step.ServiceRevision,file,restricted,proof=restricted?null:step.Proof,result=restricted?null:step.Result};
        }).ToArray();
        return new {job,state.State,state.Due,state.Late,events,assigned,
            mayManage=manage && !job.Retired,mayReport=!job.Retired && assigned && state.State!="future" &&
                grant.Allows("write") && (manage || actor.Id==job.Owner)};
    }

    void StoreRoutine(Guid p,int n,ServiceRoutine job,RoutineEntry step,Human user,string receipt,string digest)
    {
        var path=RoutineKey(p,n,job.Number);
        Save(path,job);
        Save($"{path}/log/{step.Revision}",step);
        Save(receipt,new OperationsReceipt(digest,job.Number));
        Log(p,user.Id,"routine."+step.Action,p,$"SVC-{n} job {job.Number} v{job.Revision}");
    }

    public object ScheduleRoutine(Guid p,int n,Human user,RoutineSetup input)
    {
        var project=Require(p,user.Id,"manage");
        if(!project.Members[user.Id].Allows("write"))throw new Denied(403);
        if(input==null || input.RequestId==Guid.Empty || input.EveryHours is <1 or >8784 ||
            input.FirstDue.Year is <1970 or >9000)throw new Denied(400);
        var root=RoutineRoot(p,n);
        var receipt=$"{root}/add/{user.Id}/{input.RequestId}";
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(input));
        if(Load<OperationsReceipt>(receipt) is {} saved)
        {
            if(saved.Digest!=digest)throw new Denied(409);
            return new {saved.Number,repeated=true};
        }
        var entry=ServiceAt(p,n);
        var owner=Operator(project,input.Owner)??throw new Denied(409);
        var now=DateTimeOffset.UtcNow;
        var label=OpsText(input.Name,90,true);
        var index=checked(Count(root)+1);
        if(entry.Revision!=input.ServiceRevision || index>128 ||
            ListRoutines(p,n,now).Any(x=>!x.Job.Retired && x.Job.Name==label))throw new Denied(409);
        var job=new ServiceRoutine(index,label,OpsText(input.Procedure,1200),input.EveryHours,
            input.FirstDue.ToUniversalTime(),1,0,owner.Id,owner.Name,null,false);
        var current=TrackCycle(job,now);
        Save(root,new IssueCount(index));
        StoreRoutine(p,n,job,new RoutineEntry(1,1,"schedule",job.Name,null,null,current.Due,current.Late>0,
            now,user.Name,job.Assignee,entry.Revision),user,receipt,digest);
        return new {job.Number,repeated=false};
    }

    public object ReportRoutine(Guid p,int n,int number,Human user,RoutineUpdate input)
    {
        var project=Require(p,user.Id,"write");
        var grant=project.Members[user.Id];
        var entry=ServiceAt(p,n);
        if(input.RequestId==Guid.Empty || number<=0)throw new Denied(400);
        var key=RoutineKey(p,n,number);
        var receipt=$"{key}/update/{user.Id}/{input.RequestId}";
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(input));
        var job=Load<ServiceRoutine>(key)??throw new Denied(404);
        var manage=grant.Allows("manage");
        if(!manage && (job.Owner!=user.Id || input.Action is "retire" or "assign"))throw new Denied(403);
        if(Load<OperationsReceipt>(receipt) is {} saved)
        {
            if(saved.Digest!=digest)throw new Denied(409);
            return new {saved.Number,repeated=true};
        }
        if(job.Revision!=input.Revision || job.Retired)throw new Denied(409);
        var now=DateTimeOffset.UtcNow;
        var current=TrackCycle(job,now);
        var result=OpsText(input.Result);
        var proof=input.Proof==null?null:OpsText(input.Proof);
        var file=OpsFile(p,input.File,grant,true);
        var next=job with {Revision=checked(job.Revision+1)};
        if(input.Action is "retire" or "assign")
        {
            if(file!=null || proof!=null || (input.Action=="assign")!=input.Owner.HasValue)throw new Denied(400);
            if(input.Owner is Guid person)
            {
                var member=Operator(project,person)??throw new Denied(409);
                if(member.Id==job.Owner)throw new Denied(409);
                next=next with {Owner=person,Assignee=member.Name};
            }
            else next=next with {Retired=true};
        }
        else
        {
            if(input.Owner!=null || input.Action is not ("succeeded" or "failed" or "missed") ||
                (input.Action!="missed" && proof==null && file==null))throw new Denied(400);
            if(current.State=="future" || input.Action=="missed" && current.Late==0 ||
                Operator(project,job.Owner)==null)throw new Denied(409);
            next=next with {Cycle=checked(job.Cycle+1),LastResult=input.Action};
        }
        StoreRoutine(p,n,next,new RoutineEntry(next.Revision,job.Cycle+1,input.Action,result,proof,file,
            current.Due,current.Late>0,now,user.Name,next.Assignee,entry.Revision),user,receipt,digest);
        return new {number,next.Revision,repeated=false};
    }
}
