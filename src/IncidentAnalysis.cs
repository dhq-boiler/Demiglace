using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record IncidentQuery(int Revision,string? Monitor=null,int? Step=null,int? First=null,int? Lines=null);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record PreventionVote(Guid RequestId,IncidentQuery Query,string Digest,string Key,string Action,string Reason);
record IncidentReview(int Revision,string Key,string Action,string Reason,string Actor,DateTimeOffset At,
    int[] Sources,int? Change,int? LogStep,Guid? File,string Digest);
record ComparableIncident(int Number,string Scope,string Impact,string? Version,string Severity,
    int Revision,string[] Procedure,string Outcome,double Score,bool SameVersion,bool SameSeverity);
record DeploymentObservation(int Number,int Edition,string Version,string Impact,string? Check,DateTimeOffset At);
record DiagnosticObservation(int Revision,string Service,string Environment,string Scope,string Impact,string Signal,
    string? Monitor,string? Excerpt,DeploymentObservation? Change,ComparableIncident[] Candidates,int[] Dismissed,
    string[] Hypotheses,string[] Prevention);

static class IncidentClassifier
{
    static readonly (string Name,string[] Words)[] Types=[
        ("latency",["timeout","timed out","latency","slow","遅延","応答待ち","タイムアウト"]),
        ("capacity",["disk full","storage","out of memory","no space","容量","メモリ不足","ディスク"]),
        ("contention",["deadlock","lock wait","contention","ロック待ち","競合","デッドロック"]),
        ("dependency",["upstream","connection refused","unreachable","依存先","接続拒否","接続失敗"]),
        ("validation",["schema","invalid","validation","入力エラー","不正な形式","形式変更"])];
    public static string[] Classify(string observations)=>Types.Where(type=>type.Words.Any(w=>
        observations.Contains(w,StringComparison.OrdinalIgnoreCase))).Select(x=>x.Name).ToArray();

    public static string Values(OperationsIncident x)=>x.Scope+" "+x.Impact;
}

sealed partial class Store
{
    static readonly Regex SensitiveLog=new(
        @"\b(?:cookie|authorization|token|password|passwd|key|secret|session|credential|auth|code_verifier)\b[\s""']*[:=]|\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b|\b[a-z0-9+/=_-]{32,}",
        RegexOptions.IgnoreCase|RegexOptions.NonBacktracking|RegexOptions.CultureInvariant);
    static string IncidentObservation(string s,int max=700)
    {
        var text=OpsText(s,max);
        if(SensitiveLog.IsMatch(text.Normalize(NormalizationForm.FormKC)) || UntrustedText.Unsafe(text))throw new Denied(422);
        return text;
    }
    static string? UsableSignal(string? text)
    {
        if(string.IsNullOrEmpty(text))return null;
        try{return IncidentObservation(text);}
        catch(Denied){return null;}
    }
    static string AnalysisRoot(Guid p,int n)=>IncidentKey(p,n)+"/analysis";
    (string? Text,Guid? Id) EvidenceExcerpt(Guid p,Human actor,Grant grant,OperationsIncident x,IncidentQuery input)
    {
        if(input.Step is not int step)
        {
            if(input.First.HasValue || input.Lines.HasValue)throw new Denied(400);
            return (null,null);
        }
        if(!grant.CanRead("log"))throw new Denied(403);
        if(step<1 || step>x.Revision || input.First is not int first || input.Lines is not int count ||
            first<1 || first>65536 || count is <1 or >10)throw new Denied(400);
        if(OpsFile(p,IncidentStep(p,x.Number,step).Evidence,grant,false) is not Guid id ||
            Meta(p,id) is not {Kind:"log",Bytes:<=65536})throw new Denied(404);
        var raw=Download(p,actor.Id,id);
        string[] lines;
        try{lines=new UTF8Encoding(false,true).GetString(raw).ReplaceLineEndings("\n").Split('\n');}
        catch(DecoderFallbackException){throw new Denied(422);}
        if(first+count-1>lines.Length)throw new Denied(400);
        return (IncidentObservation(string.Join('\n',lines.Skip(first-1).Take(count)),2000),id);
    }

    DeploymentObservation? PreviousDeployment(Guid p,OperationsIncident item)
    {
        var limit=item.Occurred??item.Detected;
        return DeploymentsOf(p).Where(x=>x.Plan.Service==item.Service && x.Plan.Environment==item.Environment)
            .SelectMany(deployment=>Enumerable.Range(1,deployment.Revision).Select(index=>
                (Deployment:deployment,Event:Load<OpsDeploymentEvent>(DeploymentKey(p,deployment.Number)+"/history/"+index))))
            .Where(t=>t.Event is {Action:"apply" or "rollback"} && t.Event.At<=limit &&
                t.Event.At>=limit.AddDays(-Math.Min(30,(limit.Date-DateTime.MinValue).Days)) &&
                UsableSignal(t.Event.Observed)!=null && UsableSignal(t.Deployment.Plan.Impact)!=null)
            .OrderByDescending(x=>x.Event!.At)
            .Select(x=>new DeploymentObservation(x.Deployment.Number,x.Deployment.Edition,x.Event!.Observed!,
                x.Deployment.Plan.Impact,UsableSignal(x.Deployment.Plan.Check),x.Event.At))
            .FirstOrDefault();
    }

    ComparableIncident[] RelatedExamples(Guid p,OperationsIncident item)
    {
        var corpus=IncidentsOf(p).Where(row=>row.Service==item.Service && row.Environment==item.Environment &&
            row.State=="restored" && row.Detected<item.Detected && row.Number!=item.Number &&
            UsableSignal(row.Impact)!=null && UsableSignal(row.Scope)!=null).ToArray();
        var scores=OperationsModel.Similarity(IncidentClassifier.Values(item),corpus.Select(IncidentClassifier.Values).ToArray());
        List<ComparableIncident> matched=[];
        foreach(var idx in Enumerable.Range(0,corpus.Length).Where(i=>scores[i]>=0.30)
            .OrderByDescending(i=>scores[i]).ThenByDescending(i=>corpus[i].Detected))
        {
            var row=corpus[idx];
            var events=Enumerable.Range(1,row.Revision).Select(r=>IncidentStep(p,row.Number,r))
                .Where(e=>e.At<=item.Detected).ToArray();
            var resolved=events.LastOrDefault(e=>e.Action is "relapse" or "confirm");
            if(resolved is not {Action:"confirm"} || UsableSignal(resolved.Basis) is not string outcome)continue;
            var steps=events.Where(e=>e.Action is "respond" or "mitigate" or "manual" or "note" &&
                    e.At<=resolved.At && UsableSignal(e.Basis)!=null)
                .Select(e=>e.Basis).TakeLast(4).ToArray();
            matched.Add(new(row.Number,row.Scope,row.Impact,UsableSignal(row.Version),row.Severity,row.Revision,steps,
                outcome,Math.Round(scores[idx],3),row.Version!=null && row.Version==item.Version,row.Severity==item.Severity));
            if(matched.Count==5)break;
        }
        return matched.ToArray();
    }

    IncidentReview[] AvailableDecisions(Guid p,int number,Grant g)
    {
        var path=AnalysisRoot(p,number);
        return Enumerable.Range(1,Count(path)).Select(i=>Load<IncidentReview>(path+"/"+i)??throw new Denied(503))
            .Where(row=>row.File==null || OpsFile(p,row.File,g,false)!=null).ToArray();
    }

    DiagnosticObservation AnalyzeObservations(Guid p,Human user,Grant grant,OperationsIncident item,
        IncidentQuery query,out Guid? file,out IncidentReview[] history,out string digest)
    {
        if(item.Revision!=query.Revision)throw new Denied(409);
        var alert=IncidentObservation(IncidentStep(p,item.Number,1).Basis);
        var monitor=string.IsNullOrWhiteSpace(query.Monitor)?null:IncidentObservation(query.Monitor);
        var excerpt=EvidenceExcerpt(p,user,grant,item,query);
        file=excerpt.Id;
        var scope=IncidentObservation(item.Scope);
        var impact=IncidentObservation(item.Impact);
        var latest=PreviousDeployment(p,item);
        var candidates=RelatedExamples(p,item);
        history=AvailableDecisions(p,item.Number,grant);
        var dismissed=history.Where(x=>x.Key.StartsWith("case-",StringComparison.Ordinal) && x.File==excerpt.Id)
            .GroupBy(x=>x.Key).Where(g=>g.Last().Action=="dismiss").Select(g=>int.Parse(g.Key.AsSpan(5))).ToArray();
        var categories=IncidentClassifier.Classify(string.Join('\n',scope,impact,alert,monitor,excerpt.Text)).ToList();
        if(latest!=null)categories.Add("change");
        var repeats=candidates.Any(x=>x.Score>=0.5 && !dismissed.Contains(x.Number) && x.Procedure.Length>0);
        DiagnosticObservation result=new(item.Revision,item.Service,item.Environment,scope,impact,alert,monitor,excerpt.Text,
            latest,candidates,dismissed,categories.ToArray(),repeats?["fix","test","monitor","runbook"]:[]);
        digest=Hash(JsonSerializer.SerializeToUtf8Bytes(new {query,result,history}));
        return result;
    }

    public object IncidentInsights(Guid p,Human user,int number,IncidentQuery query)
    {
        var grant=Require(p,user.Id,"read").Members[user.Id];
        var item=IncidentAt(p,number);
        var insights=AnalyzeObservations(p,user,grant,item,query,out _,out var history,out var digest);
        return new {insights,history=history.Select(x=>new {x.Revision,x.Key,x.Action,x.Reason,x.Actor,x.At,x.Sources,x.Change,x.LogStep}),
            digest,canVote=MayRespond(grant,user.Id,item)};
    }

    public object DecidePrevention(Guid p,Human user,int number,PreventionVote vote)
    {
        var g=Require(p,user.Id,"write").Members[user.Id];
        var item=IncidentAt(p,number);
        if(!MayRespond(g,user.Id,item))throw new Denied(403);
        if(vote.RequestId==Guid.Empty || vote.Query==null || !Sha(vote.Digest) ||
            string.IsNullOrWhiteSpace(vote.Key))throw new Denied(400);
        var note=IncidentObservation(vote.Reason,500);
        var path=AnalysisRoot(p,number);
        var receipt=path+"/receipt/"+user.Id+"/"+vote.RequestId;
        var hash=Hash(JsonSerializer.SerializeToUtf8Bytes(vote));
        if(Load<OperationsReceipt>(receipt) is {} previous)
        {
            if(previous.Digest!=hash)throw new Denied(409);
            return new {previous.Number,repeated=true};
        }
        var report=AnalyzeObservations(p,user,g,item,vote.Query,out var file,out _,out var digest);
        if(digest!=vote.Digest)throw new Denied(409);
        var similar=report.Candidates.SingleOrDefault(x=>vote.Key=="case-"+x.Number);
        if(similar!=null)
        {
            if(vote.Action!=(report.Dismissed.Contains(similar.Number)?"restore":"dismiss"))throw new Denied(409);
        }
        else if(!report.Prevention.Contains(vote.Key) || vote.Action is not ("adopt" or "decline"))throw new Denied(400);
        int[] sources=similar!=null?[similar.Number]:report.Candidates.Where(x=>x.Score>=0.5 &&
            !report.Dismissed.Contains(x.Number) && x.Procedure.Length>0).Select(x=>x.Number).ToArray();
        var sequence=checked(Count(path)+1);
        var record=new IncidentReview(item.Revision,vote.Key,vote.Action,note,user.Name,DateTimeOffset.UtcNow,
            sources,report.Change?.Number,vote.Query.Step,file,digest);
        Save(path+"/"+sequence,record);
        Save(path,new IssueCount(sequence));
        Save(receipt,new OperationsReceipt(hash,sequence));
        Log(p,user.Id,"operations.analysis.decision",item.Id,"INC-"+number);
        return new {number=sequence,repeated=false};
    }
}
