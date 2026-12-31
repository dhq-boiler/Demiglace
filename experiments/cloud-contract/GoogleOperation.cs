using System.Globalization;
using System.Text.Json;

namespace Demiglace.Cloud;

public sealed record GoogleOperation(string Project,string Zone,Guid RequestId,string Id,string Name,
    string? TargetId,CreationState Outcome)
{
    static bool Serial(string value)=>ulong.TryParse(value,NumberStyles.None,CultureInfo.InvariantCulture,out var id) &&
        id!=0 && id.ToString(CultureInfo.InvariantCulture)==value;

    internal bool ValidFor(CreationProgress progress)
    {
        var request=progress.Request;
        var key=request.Plan.Key;
        return key.Scope.Provider==Provider.Google && Project==request.AccountId && Zone==key.Scope.Zone &&
            RequestId==key.Id && Serial(Id) && FleetInventory.AllowedOperation(request,Name) &&
            (progress.Operation==null || progress.Operation==Name || progress.Operation==Id) &&
            (TargetId==null?Outcome!=CreationState.Succeeded:Serial(TargetId)) &&
            (Outcome==CreationState.Pending && progress.State is CreationState.Pending or CreationState.Unknown ||
             Outcome is CreationState.Failed or CreationState.Succeeded && Outcome==progress.State);
    }

    internal bool SameOperation(GoogleOperation next)=>
        Id==next.Id && Name==next.Name && (TargetId==null || TargetId==next.TargetId);
}

public sealed partial class FleetInventory
{
    static bool GoogleLink(string url,string path)=>
        url=="https://www.googleapis.com"+path || url=="https://compute.googleapis.com"+path;

    static bool GoogleListMatches(JsonElement page,string path)
    {
        if(!page.TryGetProperty("selfLink",out _))return true;
        string link=Field(page,"selfLink");
        return !link.Contains('#') && GoogleLink(link.Split('?',2)[0],path);
    }

    static CreationState GoogleStatus(JsonElement row)
    {
        var failed=false;
        if(row.TryGetProperty("error",out var error))
        {
            if(!error.TryGetProperty("errors",out var errors) || errors.GetArrayLength()==0 ||
                errors.EnumerateArray().Any(item=>string.IsNullOrWhiteSpace(Field(item,"code"))))
                throw new InvalidDataException();
            failed=true;
        }
        if(row.TryGetProperty("httpErrorStatusCode",out var code))
        {
            if(!code.TryGetInt32(out var status) || status is <400 or >599)throw new InvalidDataException();
            failed=true;
        }
        if(row.TryGetProperty("httpErrorMessage",out _) &&
            (!failed || string.IsNullOrWhiteSpace(Field(row,"httpErrorMessage"))))throw new InvalidDataException();
        return Field(row,"status") switch {
            "DONE"=>failed?CreationState.Failed:CreationState.Succeeded,
            "PENDING" or "RUNNING" when !failed=>CreationState.Pending,
            _=>throw new InvalidDataException()
        };
    }

    async Task<GoogleOperation?> GoogleCreation(CreationProgress current,string bearer,Action<DateTimeOffset> defer,
        CancellationToken token)
    {
        var zone=$"/compute/v1/projects/{account}/zones/{plan.Key.Scope.Zone}";
        var path=zone+"/operations";
        var endpoint="https://compute.googleapis.com"+path;
        var target=$"{zone}/instances/dg-{plan.Key.Id:N}";
        bool Matches(JsonElement row)=>row.TryGetProperty("clientOperationId",out var id) &&
            Guid.TryParseExact(id.GetString(),"D",out var uuid) && uuid==plan.Key.Id;

        GoogleOperation Parse(JsonElement row)
        {
            var name=Field(row,"name");
            if(!Matches(row) || Field(row,"kind")!="compute#operation" || Field(row,"operationType")!="insert" ||
                row.TryGetProperty("region",out _) || !GoogleLink(Field(row,"zone"),zone) ||
                !GoogleLink(Field(row,"selfLink"),path+"/"+name) || !GoogleLink(Field(row,"targetLink"),target))
                throw new InvalidDataException();
            var op=new GoogleOperation(account,plan.Key.Scope.Zone,plan.Key.Id,Field(row,"id"),name,
                row.TryGetProperty("targetId",out _)?Field(row,"targetId"):null,GoogleStatus(row));
            if(!op.ValidFor(current with {State=op.Outcome}) ||
                current.Google!=null && !current.Google.SameOperation(op))throw new InvalidDataException();
            return op;
        }

        if(current.Operation is {} operation)
        {
            using var doc=await PageAsync(new Uri(endpoint+"/"+operation),bearer,token,defer);
            return Parse(doc.RootElement);
        }

        // A later page can invalidate a unique match. Publish the observation only after the final page.
        string cursor="";
        GoogleOperation? match=null;
        var seen=new HashSet<string>();
        do
        {
            if(seen.Count>=64 || !seen.Add(cursor) || cursor.Length>8192)throw new InvalidDataException();
            var uri=new Uri(endpoint+(cursor==""?"":"?pageToken="+Uri.EscapeDataString(cursor)));
            using var doc=await PageAsync(uri,bearer,token,defer);
            var root=doc.RootElement;
            if(Field(root,"kind")!="compute#operationList" || root.TryGetProperty("error",out _) ||
                !GoogleListMatches(root,path) ||
                root.TryGetProperty("unreachables",out var failed) && failed.GetArrayLength()!=0)
                return null;
            bool empty=EmptyWarning(root);
            if(root.TryGetProperty("items",out var rows))
            {
                if(empty && rows.GetArrayLength()!=0)return null;
                foreach(var row in rows.EnumerateArray())
                {
                    if(!Matches(row))continue;
                    if(match!=null)return null;
                    match=Parse(row);
                }
            }
            else if(!empty)return null;
            cursor=root.TryGetProperty("nextPageToken",out _)?Field(root,"nextPageToken"):"";
        }while(cursor!="");
        return match;
    }
}
