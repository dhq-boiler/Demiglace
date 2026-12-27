using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

record BuildReport(Guid Issue,string Run,string Commit,string Artifact,string Outcome,
    int Passed,int Failed,string LogDigest,string? Repository=null,int? Pull=null);
record ReleaseRef(Guid Id,Guid Issue,Guid Verdict,string Artifact,string Tag,string ApprovalDigest,
    Guid RecordedBy,DateTimeOffset At);
record DocumentPin(Guid Issue,string Kind,string Reference,string Digest);

sealed partial class Store
{
    static bool Sha(string? value)=>value!=null && Regex.IsMatch(value,@"\A[0-9a-fA-F]{64}\z");
    static bool RefToken(string? value)=>value!=null && Regex.IsMatch(value,@"\A[A-Za-z0-9][A-Za-z0-9._-]{0,95}\z");

    public TraceRef PinDocument(Guid p,Human actor,DocumentPin input)
    {
        Require(p,actor.Id,"manage");
        GetIssue(p,input.Issue);
        if(input.Kind is not ("minutes" or "design" or "wbs") || !RefToken(input.Reference) || !Sha(input.Digest))
            throw new Denied(400);
        var digest=input.Digest.ToUpperInvariant();
        var node=IndexNode(p,new(input.Kind+"_snapshot",$"{input.Reference}.{digest}"),digest,input.Reference);
        Connect(p,IssueRefOf(input.Issue),node,"references");
        if(input.Kind=="wbs")Connect(p,IndexNode(p,new("wbs",input.Reference)),node,"snapshot");
        Log(p,actor.Id,"trace.document",input.Issue,digest);
        TraceAudit(p,node);
        return node;
    }

    public TraceRef ImportBuild(Guid p,Human actor,BuildReport input)
    {
        Require(p,actor.Id,"environment");
        GetIssue(p,input.Issue);
        if(!RefToken(input.Run) || !Regex.IsMatch(input.Commit??"", @"\A[a-f0-9]{40}\z") ||
           !Sha(input.LogDigest) || !Sha(input.Artifact) || input.Passed<0 || input.Failed<0 ||
           input.Outcome is not ("pass" or "fail" or "cancelled") ||
           input.Outcome=="pass" && (input.Failed!=0 || input.Passed==0) ||
           input.Pull is <=0 || input.Pull!=null && input.Repository==null)throw new Denied(400);
        var repo=input.Repository?.ToLowerInvariant();
        if(repo!=null && (!GitHubLink.ValidRepository(repo) ||
           !GitHubSettings.Read(p).Repositories.Contains(repo,StringComparer.OrdinalIgnoreCase)))throw new Denied(403);
        var artifact=input.Artifact.ToUpperInvariant();
        if(Load<GuidRef>($"trace/submission/{p}/{artifact}")?.Id!=input.Issue)throw new Denied(404);
        var id=Hash(JsonSerializer.SerializeToUtf8Bytes(new {repo,input.Run}));
        var key=$"trace/ci/{p}/{id}";
        var ci=new TraceRef("ci_run",id);
        if(Load<BuildReport>(key) is {} previous)
        {
            if(previous!=input)throw new Denied(409);
            return ci;
        }
        Save(key,input);
        var git=repo==null?null:$"https://github.com/{repo}";
        TraceRef External(string kind,string suffix,string version)
        {
            var url=git+suffix;
            return IndexNode(p,new(kind,Hash(Encoding.UTF8.GetBytes(url))),version,git==null?null:url,repository:repo);
        }
        var commit=External("git_commit","/commit/"+input.Commit,input.Commit!);
        if(input.Pull!=null)
        {
            var pr=External("git_pr","/pull/"+input.Pull,input.Pull.ToString()!);
            Connect(p,pr,commit,"includes");
            Connect(p,IssueRefOf(input.Issue),pr,"references");
        }
        IndexNode(p,ci,input.LogDigest,$"{input.Run} {input.Outcome} {input.Passed}/{input.Failed}",repository:repo);
        Connect(p,IssueRefOf(input.Issue),commit,"implements");
        Connect(p,commit,ci,"built");
        Connect(p,new("submission",artifact),ci,"tested_by");
        Log(p,actor.Id,"trace.ci",input.Issue,id);
        TraceAudit(p,ci);
        return ci;
    }

    public ReleaseRef RegisterRelease(Guid p,Human actor,ChangeCycle input)
    {
        var project=Require(p,actor.Id,"environment");
        Require(p,actor.Id,"manage");
        if(!RefToken(input.Tag) || !Sha(input.ApprovalDigest))throw new Denied(400);
        var issue=GetIssue(p,input.Issue);
        var result=CurrentFinding(project,issue);
        if(!result.Eligible || result.Finding!=input.Verdict)throw new Denied(409);
        var decision=FindDecision(p,issue.Id,input.Verdict);
        var key=$"trace/tag/{p}/{input.Tag}";
        if(Load<GuidRef>(key)!=null)throw new Denied(409);
        var release=new ReleaseRef(Guid.NewGuid(),issue.Id,decision.Id,decision.Artifact!,input.Tag,
            input.ApprovalDigest.ToUpperInvariant(),actor.Id,DateTimeOffset.UtcNow);
        Save(key,new GuidRef(release.Id));
        Save($"trace/release/{p}/{release.Id}",release);
        var node=IndexNode(p,RefOf("release",release.Id),release.Artifact,release.Tag);
        Connect(p,RefOf("verdict",decision.Id),node,"released");
        Connect(p,node,IndexNode(p,new("release_approval",release.ApprovalDigest),release.ApprovalDigest),"approval");
        Log(p,actor.Id,"trace.release",release.Id,decision.Id.ToString());
        TraceAudit(p,node);
        return release;
    }

    public TraceRef RegisterIncident(Guid p,Human actor,IncidentInput input)
    {
        Require(p,actor.Id,"write");
        var release=Load<ReleaseRef>($"trace/release/{p}/{input.Release}")??throw new Denied(404);
        var issue=GetIssue(p,input.Issue);
        if(issue.Fields.Type!="bug" || issue.Fields.FoundVersion!=release.Tag)throw new Denied(409);
        var finding=FindDecision(p,release.Issue,release.Verdict);
        var plan=Load<TestCharter>($"{CourtRoot(p,release.Issue)}/plan/{finding.Plan}")??throw new Denied(409);
        var mandate=plan.Requirements.SingleOrDefault(m=>m.Requirement==input.Requirement && m.Revision==input.Revision)
            ??throw new Denied(409);
        var node=IndexNode(p,RefOf("incident",issue.Id),release.Tag);
        Connect(p,RefOf("release",release.Id),node,"incident");
        Connect(p,node,IssueRefOf(issue.Id),"tracked");
        Connect(p,node,BillRef(mandate),"affects");
        Log(p,actor.Id,"trace.incident",issue.Id,release.Id.ToString());
        TraceAudit(p,node);
        return node;
    }
}

static partial class AccessApi
{
    static void MapSources(RouteGroupBuilder routes)
    {
        routes.MapPost("/documents",(HttpContext c,Guid id,DocumentPin input)=>
            Results.Ok(Db(c).PinDocument(id,Actor(c),input)));
        routes.MapPost("/ci",(HttpContext c,Guid id,BuildReport input)=>
            Results.Ok(Db(c).ImportBuild(id,Actor(c),input)));
        routes.MapPost("/releases",(HttpContext c,Guid id,ChangeCycle input)=>
            Results.Ok(Db(c).RegisterRelease(id,Actor(c),input)));
        routes.MapPost("/incidents",(HttpContext c,Guid id,IncidentInput input)=>
            Results.Ok(Db(c).RegisterIncident(id,Actor(c),input)));
    }
}
