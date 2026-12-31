using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record ServiceTarget(int ResponseSeconds,int RestoreSeconds,int StartHour,int EndHour,bool Weekdays,
    DateTimeOffset? ExcludeFrom=null,DateTimeOffset? ExcludeTo=null,string? Reason=null);
record TargetResult(string State,long? Seconds,int? Target,DateTimeOffset? At);
record ServiceMeasurement(int Incident,string State,DateTimeOffset Detected,string? Version,
    int? Configuration,TargetResult Response,TargetResult Restore);

sealed partial class Store
{
    static ServiceTarget ValidateTarget(ServiceTarget value)
    {
        if(value==null || value.ResponseSeconds is <1 or >31536000 ||
            value.RestoreSeconds<value.ResponseSeconds || value.RestoreSeconds>31536000 ||
            value.StartHour is <0 or >=24 || value.EndHour<=value.StartHour || value.EndHour>24)
            throw new Denied(400);
        if(value.ExcludeFrom==null)
        {
            if(value.ExcludeTo!=null || value.Reason!=null)throw new Denied(400);
            return value;
        }
        if(value.ExcludeTo==null || value.ExcludeFrom>=value.ExcludeTo ||
            value.ExcludeTo-value.ExcludeFrom>TimeSpan.FromDays(366))throw new Denied(400);
        return value with {ExcludeFrom=value.ExcludeFrom?.ToUniversalTime(),ExcludeTo=value.ExcludeTo?.ToUniversalTime(),
            Reason=OpsText(value.Reason,240)};
    }

    static long ActiveTicks(ServiceTarget target,DateTimeOffset start,DateTimeOffset stop)
    {
        if(stop<=start)return 0;
        // Count whole weeks at once so an old detection cannot cause a day-by-day scan.
        long Until(DateTimeOffset instant)
        {
            var days=instant.UtcTicks/TimeSpan.TicksPerDay;
            var elapsed=target.Weekdays?days/7*5+Math.Min(days%7,5):days;
            var period=(target.EndHour-target.StartHour)*TimeSpan.TicksPerHour;
            var today=target.Weekdays && days%7>=5?0:
                Math.Clamp(instant.UtcTicks%TimeSpan.TicksPerDay-target.StartHour*TimeSpan.TicksPerHour,0,period);
            return elapsed*period+today;
        }
        var counted=Until(stop)-Until(start);
        if(target.ExcludeFrom is DateTimeOffset from && target.ExcludeTo is DateTimeOffset to)
        {
            if(start>from)from=start;
            if(stop<to)to=stop;
            if(to>from)counted-=Until(to)-Until(from);
        }
        return counted;
    }

    ServiceMeasurement MeasureService(Guid p,OperationsIncident item,ServiceEntry? snapshot,DateTimeOffset now)
    {
        DateTimeOffset? response=null,restored=null;
        for(int i=2;i<=item.Revision;i++)
        {
            var e=IncidentStep(p,item.Number,i);
            if(e.Action=="respond")response??=e.At;
            if(e.Action=="confirm"){restored=e.At;break;}
        }
        var target=snapshot?.Settings.Target;
        TargetResult Evaluate(DateTimeOffset? finish,int? seconds)
        {
            var end=finish??now;
            if(target==null || !seconds.HasValue || end<item.Detected)return new("unknown",null,seconds,finish);
            var ticks=ActiveTicks(target,item.Detected,end);
            var over=ticks>seconds.Value*TimeSpan.TicksPerSecond;
            var state=finish.HasValue?(over?"breach":"met"):(over?"overdue":"pending");
            return new(state,(ticks+TimeSpan.TicksPerSecond-1)/TimeSpan.TicksPerSecond,seconds,finish);
        }
        return new(item.Number,item.State,item.Detected,item.Version,snapshot?.Revision,
            Evaluate(response,target?.ResponseSeconds),Evaluate(restored,target?.RestoreSeconds));
    }
}
