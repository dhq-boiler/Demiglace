using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

sealed class ReviewBinding
{
    public required Guid Project {get;init;}
    public required Guid Actor {get;init;}
    public required string Digest {get;init;}
    [JsonIgnore] public bool SelfDevelopment {get;init;}

    public static IReadOnlyDictionary<Guid,ReviewBinding> Read()
    {
        var result=new Dictionary<Guid,ReviewBinding>();
        var actors=new HashSet<Guid>();
        var keys=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        void Add(ReviewBinding? b)
        {
            if(b==null || b.Project==Guid.Empty || b.Actor==Guid.Empty ||
               b.Digest is not {Length:64} || !b.Digest.All(char.IsAsciiHexDigit) ||
               !actors.Add(b.Actor) || !keys.Add(b.Digest) || !result.TryAdd(b.Project,b))
                throw new InvalidOperationException("Invalid or duplicate review runner binding");
        }
        var project=Environment.GetEnvironmentVariable("DG_JUDGE_PROJECT");
        var actor=Environment.GetEnvironmentVariable("DG_JUDGE_ACTOR");
        var digest=Environment.GetEnvironmentVariable("DG_JUDGE_DIGEST");
        if(project!=null || actor!=null || digest!=null)
        {
            if(!Guid.TryParseExact(project,"D",out var p) || !Guid.TryParse(actor,out var a))
                throw new InvalidOperationException("Incomplete review runner binding");
            Add(new(){Project=p,Actor=a,Digest=digest??"",SelfDevelopment=true});
        }
        if(Environment.GetEnvironmentVariable("DG_JUDGE_PROJECTS") is {} json)
        {
            var options=new JsonSerializerOptions {
                PropertyNamingPolicy=JsonNamingPolicy.CamelCase, AllowDuplicateProperties=false,
                UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow
            };
            var bindings=JsonSerializer.Deserialize<ReviewBinding[]>(json,options)
                ?? throw new InvalidOperationException("Expected review runner bindings");
            foreach(var b in bindings)Add(b);
        }
        return result;
    }
}

record RunnerCommand(string Action,Guid RequestId,Guid Issue,string? Outcome,string? Artifact,string? Report,ReviewFinding[]? Findings=null,CombinedAnswer? Combined=null,string? Evidence=null,string? CatalogDigest=null,CheckPacket? Captures=null);
record ReviewJob(Guid Issue,Guid Request);
record ReviewLease(Guid Client,DateTimeOffset Until,bool Multiple=false,string? CombinationId=null,bool Single=false);
record RunnerHeartbeat(DateTimeOffset At);

static partial class AccessApi
{
    sealed class ReviewRunnerEndpoint {}
    static void AuthenticateRunner(HttpContext c)
    {
        var header=c.Request.Headers.Authorization.ToString();
        if(c.Request.Headers.ContainsKey("Origin") || !header.StartsWith("Bearer dj1.",StringComparison.Ordinal)
           || header.Length!=75 || !Guid.TryParse(c.Request.RouteValues["id"]?.ToString(),out var id)
           || !Store.ReviewBindings.TryGetValue(id,out var binding)) throw new Denied(401);
        if(!CryptographicOperations.FixedTimeEquals(Convert.FromHexString(binding.Digest),
           SHA256.HashData(Encoding.ASCII.GetBytes(header[7..])))) throw new Denied(401);
    }
}

sealed partial class Store
{
    internal static readonly IReadOnlyDictionary<Guid,ReviewBinding> ReviewBindings=ReviewBinding.Read();

    public static bool AutomaticReview(Guid project,out Guid actor)
    {
        actor=ReviewBindings.TryGetValue(project,out var binding) ? binding.Actor : Guid.Empty;
        return actor!=Guid.Empty;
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
        if(AiControl(project).Stopped)
        {
            if(cmd.Action=="claim")return new {available=false};
            throw new Denied(409);
        }
        if(cmd.Captures!=null && cmd.Action!="answer")throw new Denied(400);
        if(cmd.Action=="claim")CheckCatalogDigest(project,cmd.CatalogDigest);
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
            var state=ReviewState(project,item,Count($"entries/{project}/{issue}"),request);
            if(WasPullWorker(project,issue,actor) || job.Request!=request.Id || state is not ("pending" or "running") ||
               Governance(project,issue)!=null || !p.Members.TryGetValue(request.Requester,out var grant) ||
               !grant.Allows("write") || Load<Human>("user/"+grant.Name)?.Digest.Length is not >0)
            {
                Save(root+"/cursor",new IssueCount(++cursor));
                continue;
            }
            if(cmd.Action=="claim" && request.Lease!=null) return new {available=false};
            if(cmd.Action!="claim" && (cmd.RequestId!=job.Request || cmd.Issue!=issue || request.Lease==null))
                throw new Denied(409);
            var links=GitData(project,issue).Links.Where(l=>l.Kind=="pull").ToArray();
            var single=links.Length==1;
            var multiple=links.Length>=2;
            var combination=links.Length==0?null:Combination(project,issue,request,links,
                GitHubSettings.Read(project),PullPlans(project),allowSingle:true);
            if(cmd.Action=="claim")
            {
                var lease=new ReviewLease(Guid.NewGuid(),now.AddMinutes(20),multiple,combination?.Id,single);
                Save($"{key}/{request.Sequence}",request with { Lease=lease });
                StartAiReview(p,item,request);
                Log(project,actor,"recheck.claim",issue,$"{job.Request} {lease.Client}");
                return new {available=true,project,issue,requestId=job.Request,request.Sequence,item.Number,item.Revision,request.Criteria,lease.Until,request.Entries,single,multiple,combination,
                    acceptanceArtifact=request.Acceptance?.Artifact};
            }
            var claimed=request.Lease??throw new Denied(409);
            var changed=multiple!=claimed.Multiple || single!=claimed.Single || combination?.Id!=claimed.CombinationId;
            if(cmd.Action=="check")return new {active=true,changed};
            if(cmd.Combined!=null && (claimed.CombinationId==null || cmd.Combined.CombinationId!=claimed.CombinationId))
                throw new Denied(409);
            if(changed || links.Length>0 && cmd.Combined==null && cmd.Outcome!="inconclusive")
            {
                const string reason="PRの変更または検証記録の不足により判定を保留しました。再照合してください。";
                cmd=cmd with {Outcome="inconclusive",Combined=null,Captures=null,Report=reason,
                    Findings=request.Criteria?.Select(c=>new ReviewFinding(c.Key,"inconclusive",reason)).ToArray()};
            }
            if(cmd.Report is not {Length:>0 and <=4000}) throw new Denied(400);
            PullProof? proof=null;
            if(single && cmd.Combined!=null)
            {
                var pin=combination!.Parts[0].Pin;
                if(cmd.Combined.CombinedTree!=pin.Tree) throw new Denied(409);
                proof=new(pin.Url,pin.Target.Sha,pin.Head.Sha,pin.Tree);
            }
            var receipt=RecordOpinion(project,item,request,actor,"demiglace-justice",claimed.Client,
                "gpt-6.2-sol",cmd.Outcome,cmd.Artifact,cmd.Report,cmd.Findings,proof,multiple?cmd.Combined:null);
            var answered=RequestAt(key,request.Sequence);
            if(cmd.Captures is {} captures)RecordCaptures(project,item.Id,answered,actor,captures);
            if(request.Acceptance!=null)EvaluateAcceptance(p,item,answered,cmd.Evidence);
            else FinishAiReview(p,item,answered);
            Save(root+"/cursor",new IssueCount(cursor+1));
            return receipt;
        }
        if(cmd.Action!="claim")throw new Denied(409);
        return new {available=false};
    }
}
