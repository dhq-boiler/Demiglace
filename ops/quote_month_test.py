"""Exercise the product pricing function at fixed instants without changing a host clock."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import uuid

from cloud_quote_test import sample_quote


def cases():
    for date in ('2026-12-31','2028-02-29'):
        end=datetime.fromisoformat(date+'T15:00:00+00:00')
        for remaining,count,expected in [(601,1,'X'),(600,1,'Y'),(599,1,'Y'),(300,1,None),
                                         (1201,2,'X'),(1200,2,'Y'),(600,2,None)]:
            now=end-timedelta(seconds=remaining)
            data=sample_quote(now,date[:8]+'01')
            data['demand']['count']=count
            x=data['offers'][0]
            x['seconds']=240
            yield [now.isoformat(),data,expected,remaining<=600*count,remaining<=300*count]


def freshness_cases():
    now=datetime(2026,12,15,3,tzinfo=timezone.utc)
    for kind in ('price','fx'):
        for delta in (-1,0,1):
            data=sample_quote(now,'2026-12-01')
            cutoff=now+timedelta(microseconds=delta)
            start=cutoff-timedelta(minutes=15)
            if kind=='fx':
                data['fxAt']=start.isoformat()
            else:
                data['offers'][1]['rate'].update(asOf=start.isoformat(),expires=cutoff.isoformat())
            expired=delta<=0
            selected=('X' if kind=='price' else None) if expired else 'Y'
            yield [now.isoformat(),data,selected,kind,delta]


if __name__=='__main__':
    root=Path(__file__).resolve().parents[1]
    dockerfile=(root/'Dockerfile').read_text().split('RUN dotnet publish src ')[0]
    dockerfile+="""RUN <<'END'
cat > /tmp/check <<'CS'
if(args.Length==1 && args[0]=="month-check"){
    var options=System.Text.Json.JsonSerializerOptions.Web;
    using var cases=System.Text.Json.JsonDocument.Parse(Console.In.ReadToEnd());
    var legacy=new {
        attempt=Guid.NewGuid(),refresh=Guid.NewGuid(),
        observation=new {
            scope=System.Text.Json.JsonSerializer.Deserialize<CloudInput>(cases.RootElement[0][1],options)!.Offers[0].Scope,
            observed=cases.RootElement[0][0].GetDateTimeOffset(),availableVms=0,quotaVms=1
        }
    };
    var before=System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(legacy,options);
    var restored=System.Text.Json.JsonSerializer.Deserialize<CapacityBasis>(before,options)!;
    if(restored.Observation.Checks!=null ||
       !before.SequenceEqual(System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(restored,options)))
        throw new Exception("Legacy capacity basis changed");
    Console.WriteLine("PASS legacy capacity basis retains original journal bytes without implicit permissions");
    foreach(var test in cases.RootElement.EnumerateArray()){
        var data=System.Text.Json.JsonSerializer.Deserialize<CloudInput>(test[1],options)!;
        var result=CloudPricing.Compare(data,test[0].GetDateTimeOffset());
        if(test[3].ValueKind==System.Text.Json.JsonValueKind.String){
            bool fx=test[3].GetString()=="fx", expired=test[4].GetInt32()<=0;
            string? reason=expired?(fx?"basis":"expired"):null;
            if(result.Selected!=test[2].GetString() || result.Incomplete!=expired ||
                result.Rows[0].Excluded!=(fx?reason:null) || result.Rows[1].Excluded!=reason ||
                result.Rows[2].Excluded!="gpu")
                throw new Exception($"cutoff {test[3]} {test[4]}us selected={result.Selected} incomplete={result.Incomplete}");
            continue;
        }
        if(result.Selected!=test[2].GetString() || result.Rows[2].Excluded!="gpu")
            throw new Exception(test[0].GetString());
        for(int i=0;i<2;i++){
            var row=result.Rows[i];
            if(row.Excluded!=(test[3+i].GetBoolean()?"monthBoundary":null) || row.UpperYen==null)
                throw new Exception(row.Id);
        }
    }
    Console.WriteLine("PASS JST month cutoff: "+cases.RootElement.EnumerateArray().Count(t=>t[3].ValueKind!=System.Text.Json.JsonValueKind.String));
    Console.WriteLine("PASS price and FX cutoff: "+cases.RootElement.EnumerateArray().Count(t=>t[3].ValueKind==System.Text.Json.JsonValueKind.String));
    return 0;
}
CS
cat src/Program.cs >> /tmp/check
mv /tmp/check src/Program.cs
END
RUN dotnet publish src -c Release -o /out
FROM mcr.microsoft.com/dotnet/aspnet:10.0
COPY --from=build /out /app
WORKDIR /app
USER $APP_UID
"""
    name='dgmonth'+uuid.uuid4().hex
    subprocess.run(['docker','build','--progress=plain','-t',name,'-f','-','.'],cwd=root,input=dockerfile.encode(),check=True)
    try:
        subprocess.run(['docker','run','--rm','--network=none','-i',name,'dotnet','Demiglace.dll','month-check'],
                       input=json.dumps([*cases(),*freshness_cases()]).encode(),check=True)
    finally:
        subprocess.run(['docker','image','rm',name],check=True)
