using System.Security.Cryptography;
using System.Text;

record RunnerCommand(string Action,Guid RequestId,Guid Issue,string? Outcome,string? Artifact,string? Report,ReviewFinding[]? Findings=null);
record ReviewJob(Guid Issue,Guid Request);
record ReviewLease(Guid Client,DateTimeOffset Until);
record RunnerHeartbeat(DateTimeOffset At);

static partial class AccessApi
{
    sealed class ReviewRunnerEndpoint {}
    static void AuthenticateRunner(HttpContext c)
    {
        var header=c.Request.Headers.Authorization.ToString();
        if(c.Request.Headers.ContainsKey("Origin") || !header.StartsWith("Bearer dj1.",StringComparison.Ordinal)
           || header.Length!=75 || !Guid.TryParse(c.Request.RouteValues["id"]?.ToString(),out var id)
           || !Store.AutomaticReview(id,out _)) throw new Denied(401);
        var digest=Environment.GetEnvironmentVariable("DG_JUDGE_DIGEST")!;
        if(!CryptographicOperations.FixedTimeEquals(Convert.FromHexString(digest),
           SHA256.HashData(Encoding.ASCII.GetBytes(header[7..])))) throw new Denied(401);
    }
}

sealed partial class Store
{
    public static bool AutomaticReview(Guid project,out Guid actor)
    {
        actor=Guid.Empty;
        var digest=Environment.GetEnvironmentVariable("DG_JUDGE_DIGEST");
        return project!=Guid.Empty && project.ToString()==Environment.GetEnvironmentVariable("DG_JUDGE_PROJECT")
            && digest is {Length:64} && digest.All(char.IsAsciiHexDigit)
            && Guid.TryParse(Environment.GetEnvironmentVariable("DG_JUDGE_ACTOR"),out actor) && actor!=Guid.Empty;
    }

    static string RunnerRoot(Guid project)=>$"review-runner/{project}";

    void EnqueueReview(Guid project,Guid issue,ReviewRequest request)
    {
        if(!AutomaticReview(project,out _)) return;
        var root=RunnerRoot(project);
        var sequence=checked(Count(root)+1);
        Save($"{root}/{sequence}",new ReviewJob(issue,request.Id));
        Save(root,new IssueCount(sequence));
    }

    public object RunReview(Guid project,RunnerCommand cmd)
    {
        if(!AutomaticReview(project,out var actor)) throw new Denied(403);
        var p=Load<Project>($"project/{project}")??throw new Denied(404);
        if(p.Members.ContainsKey(actor)) throw new Denied(403);
        var now=DateTimeOffset.UtcNow;
        var root=RunnerRoot(project);
        var pulse=root+"/pulse";
        if(Load<RunnerHeartbeat>(pulse) is not {} seen || seen.At<now.AddSeconds(-45))
            Save(pulse,new RunnerHeartbeat(now));
        if(cmd.Action is not ("claim" or "check" or "answer")) throw new Denied(400);
        int total=Count(root), cursor=Count(root+"/cursor");
        for(int scanned=0;cursor<total && scanned<32;scanned++)
        {
            var job=Load<ReviewJob>($"{root}/{cursor+1}")??throw new Denied(409);
            var issue=job.Issue;
            var key=ReviewRoot(project,issue);
            var request=RequestAt(key,Count(key));
            var item=GetIssue(project,issue);
            var state=ReviewState(item,Count($"entries/{project}/{issue}"),request);
            if(WasPullWorker(project,issue,actor) || job.Request!=request.Id || state is not ("pending" or "running") ||
               Governance(project,issue)!=null || !p.Members.TryGetValue(request.Requester,out var grant) ||
               !grant.Allows("write") || Load<Human>("user/"+grant.Name)?.Digest.Length is not >0)
            {
                Save(root+"/cursor",new IssueCount(++cursor));
                continue;
            }
            if(cmd.Action=="claim")
            {
                if(request.Lease!=null) return new {available=false};
                var lease=new ReviewLease(Guid.NewGuid(),now.AddMinutes(20));
                Save($"{key}/{request.Sequence}",request with { Lease=lease });
                Log(project,actor,"recheck.claim",issue,$"{job.Request} {lease.Client}");
                return new {available=true,issue,requestId=job.Request,item.Number,item.Revision,request.Criteria,lease.Until};
            }
            if(cmd.RequestId!=job.Request || cmd.Issue!=issue || request.Lease==null) throw new Denied(409);
            if(cmd.Action=="check")return new {active=true};
            if(cmd.Report is not {Length:>0 and <=4000}) throw new Denied(400);
            var receipt=RecordOpinion(project,item,request,actor,"demiglace-justice",request.Lease.Client,
                "gpt-6.2-sol",cmd.Outcome,cmd.Artifact,cmd.Report,cmd.Findings);
            Save(root+"/cursor",new IssueCount(cursor+1));
            return receipt;
        }
        if(cmd.Action!="claim")throw new Denied(409);
        return new {available=false};
    }
}
