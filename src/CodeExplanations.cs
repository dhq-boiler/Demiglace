using System.Text.Json;

record ExplanationInput(int Number,Guid Version,int Latest,int Directory,int ControlRevision,string Importance,string Purpose,
    string Source,string Code,string? Test);
record ExplanationStep(int Line,string Text);
record ExplanationAnswer(string Summary,ExplanationStep[] Steps,string Counterexample,string Question,
    string Answer,string Limits,int TestLine)
{
    public static object Schema()
    {
        object Text(int max)=>new {type="string",minLength=1,maxLength=max};
        return new {type="object",additionalProperties=false,
            required=new[]{"requestId","summary","steps","counterexample","question","answer","limits","testLine"},
            properties=new {
                requestId=new {type="string",format="uuid"},summary=Text(500),counterexample=Text(500),
                question=Text(500),answer=Text(500),limits=Text(500),
                testLine=new {type="integer",minimum=0,description="テスト抜粋の先頭を1とする行番号。抜粋がない場合のみ0。"},
                steps=new {type="array",minItems=2,maxItems=7,items=new {type="object",additionalProperties=false,
                    required=new[]{"line","text"},properties=new {line=new {type="integer",minimum=1},text=Text(300)}}}}};
    }

    public static ExplanationAnswer Parse(JsonElement input,ExplanationInput task)
    {
        string Field(JsonElement row,string key,int max=500)=>
            row.TryGetProperty(key,out var el) && el.ValueKind==JsonValueKind.String &&
            !string.IsNullOrWhiteSpace(el.GetString()) && el.GetString()!.Length<=max?
                el.GetString()!.Trim():throw new Denied(400);
        int Line(JsonElement row,string key,string[] lines)
        {
            if(!row.TryGetProperty(key,out var n) || n.ValueKind!=JsonValueKind.Number || !n.TryGetInt32(out var index) ||
                (lines.Length==0?index!=0:index<1 || index>lines.Length || string.IsNullOrWhiteSpace(lines[index-1])))
                throw new Denied(400);
            return index;
        }
        if(!input.TryGetProperty("steps",out var rows) || rows.ValueKind!=JsonValueKind.Array ||
            rows.GetArrayLength()<(task.Importance=="high"?3:2) || rows.GetArrayLength()>7)throw new Denied(400);
        var lines=task.Code.Split('\n');
        var steps=rows.EnumerateArray().Select(row=>{
            if(row.ValueKind!=JsonValueKind.Object || row.EnumerateObject().Count()!=2)throw new Denied(400);
            return new ExplanationStep(Line(row,"line",lines),Field(row,"text",300));
        }).ToArray();
        return new(Field(input,"summary"),steps,Field(input,"counterexample"),Field(input,"question"),
            Field(input,"answer"),Field(input,"limits"),Line(input,"testLine",task.Test?.Split('\n')??[]));
    }
}

record ExplanationJob(Guid Id,Guid Author,Guid WriteTerm,string Name,string Agent,Guid AgentTerm,DateTimeOffset At,ExplanationInput Input,
    ExplanationAnswer? Result=null,DateTimeOffset? Answered=null,bool Canceled=false);
record ExplanationSlot(int Number,int Index);

sealed partial class Store
{
    static string ExplanationKey(Guid p)=>$"explanations/{p}";
    ExplanationJob JobAt(Guid p,ExplanationSlot slot)=>
        Load<ExplanationJob>($"{ExplanationKey(p)}/{slot.Number}/{slot.Index}")??throw new Denied(404);

    // The latest proposal may have been withdrawn. Only an approved change contributes a current source.
    bool ActiveVersion(Guid p,DocumentChange change)
    {
        var head=DocumentIndex(p);
        return change.Status=="pending" && change.Number==head.Latest ||
            change.Status=="approved" && change.Number==head.Current.Max(v=>v.Source);
    }

    static AgentPolicy? Explainer(IssueAgents agents)=>
        agents.Policies?.SingleOrDefault(a=>a.Permissions.Contains("explain"));

    ExplanationJob? WaitingExplanation(Guid p)
    {
        if(Load<ExplanationSlot>(ExplanationKey(p)) is not {} slot)return null;
        var job=JobAt(p,slot);
        if(job.Result!=null || job.Canceled || job.At.AddHours(24)<=DateTimeOffset.UtcNow ||
            job.Input.ControlRevision!=AiControl(p).Revision)return null;
        var agents=Agents(p);
        var change=ChangeAt(p,slot.Number);
        if(Explainer(agents)?.ExplanationTerm!=job.AgentTerm ||
           change.Id!=job.Input.Version || !ActiveVersion(p,change) || job.WriteTerm!=TermFor(p,job.Author,"write") ||
           Load<Project>($"project/{p}") is not {} project || !DocumentReviewer(project,job.Author,"write"))
            return null;
        return job;
    }

    public object Explanations(Guid p,Human actor,int number,int? index)
    {
        var grant=Require(p,actor.Id,"read").Members[actor.Id];
        var change=ChangeAt(p,number);
        var agents=Agents(p);
        var latest=Count($"{ExplanationKey(p)}/{number}");
        if(index is <=0 || index>latest)throw new Denied(404);
        var entry=latest==0?null:JobAt(p,new(number,index??latest));
        var waiting=WaitingExplanation(p);
        var control=AiControl(p);
        return new {number,version=change.Id,latest,index=index??latest,directory=agents.Revision,
            agent=Explainer(agents)?.Agent.Name,control.Stopped,controlRevision=control.Revision,active=ActiveVersion(p,change),
            canRequest=grant.Allows("write"),waiting=waiting?.Input.Number,
            canCancel=waiting!=null && waiting.Id==entry?.Id && (waiting.Author==actor.Id || grant.Allows("manage")),
            item=entry==null?null:new {entry.Id,entry.Name,entry.Agent,entry.At,entry.Input,entry.Result,entry.Answered,
                status=entry.Canceled?"canceled":entry.Result!=null?"answered":waiting?.Id==entry.Id?"waiting":"stale"}};
    }

    public object RequestExplanation(Guid p,Human actor,ExplanationInput input)
    {
        Require(p,actor.Id,"write");
        if(input.Number<=0 || input.Importance is not ("normal" or "high") ||
            !Filled(input.Purpose,2000) || !Filled(input.Source,300) || !Filled(input.Code,12000) ||
            input.Test?.Length>6000)throw new Denied(400);
        var change=ChangeAt(p,input.Number);
        var agents=Agents(p);
        var path=$"{ExplanationKey(p)}/{input.Number}";
        var control=AiControl(p);
        if(control.Stopped || control.Revision!=input.ControlRevision ||
            Explainer(agents) is not {ExplanationTerm:Guid term} agent || input.Directory!=agents.Revision ||
            !ActiveVersion(p,change) || change.Id!=input.Version || Count(path)!=input.Latest ||
            WaitingExplanation(p)!=null)throw new Denied(409);
        UntrustedText.RequireSafe(input.Purpose,input.Source,input.Code,input.Test);
        var slot=new ExplanationSlot(input.Number,checked(input.Latest+1));
        var task=input with {Code=input.Code.ReplaceLineEndings("\n"),
            Test=string.IsNullOrWhiteSpace(input.Test)?null:input.Test.ReplaceLineEndings("\n")};
        var job=new ExplanationJob(Guid.NewGuid(),actor.Id,TermFor(p,actor.Id,"write"),actor.Name,
            agent.Agent.Name,term,DateTimeOffset.UtcNow,task);
        Save($"{path}/{slot.Index}",job);
        Save(path,new IssueCount(slot.Index));
        Save(ExplanationKey(p),slot);
        Log(p,actor.Id,"explanation.request",job.Id,$"proposal={slot.Number} index={slot.Index} {input.Importance}");
        return Explanations(p,actor,slot.Number,null);
    }

    public object CancelExplanation(Guid p,Human actor,Guid id)
    {
        var grant=Require(p,actor.Id,"read").Members[actor.Id];
        if(WaitingExplanation(p) is not {} job || job.Id!=id)throw new Denied(409);
        if(job.Author!=actor.Id && !grant.Allows("manage"))throw new Denied(403);
        Save($"{ExplanationKey(p)}/{job.Input.Number}/{job.Input.Latest+1}",job with {Canceled=true});
        Log(p,actor.Id,"explanation.cancel",id,$"proposal={job.Input.Number}");
        return Explanations(p,actor,job.Input.Number,null);
    }

    ExplanationJob? AssignedExplanation(ClientKey client)
    {
        if(Explainer(Agents(client.Project))?.Agent!=new IssueAgent(client.Owner,client.AgentName!))throw new Denied(403);
        return WaitingExplanation(client.Project);
    }

    object ExplanationTask(ClientKey client)
    {
        if(AssignedExplanation(client) is not {} job)return new {pending=false};
        var input=job.Input;
        UntrustedText.RequireSafe(input.Purpose,input.Source,input.Code,input.Test);
        return new {pending=true,requestId=job.Id,input.Number,input.Importance,input.Purpose,input.Source,input.Code,input.Test};
    }

    object AnswerExplanation(ClientKey client,Guid id,JsonElement input)
    {
        if(AssignedExplanation(client) is not {} job || id!=job.Id)throw new Denied(409);
        UntrustedText.RequireSafe(job.Input.Purpose,job.Input.Source,job.Input.Code,job.Input.Test);
        var result=ExplanationAnswer.Parse(input,job.Input);
        Save($"{ExplanationKey(client.Project)}/{job.Input.Number}/{job.Input.Latest+1}",
            job with {Result=result,Answered=DateTimeOffset.UtcNow});
        Log(client.Project,client.Owner,"explanation.answer",id,$"proposal={job.Input.Number} client={client.Id}");
        return new {requestId=id,received=true};
    }
}

static partial class AccessApi
{
    static void MapExplanations(RouteGroupBuilder routes)
    {
        routes.MapGet("/explanations",(HttpContext c,Guid id,int number,int? index)=>
            Results.Ok(Db(c).Explanations(id,Actor(c),number,index)));
        routes.MapPost("/explanations",(HttpContext c,Guid id,ExplanationInput input)=>
            Results.Ok(Db(c).RequestExplanation(id,Actor(c),input)));
        routes.MapPost("/explanations/{requestId:guid}/cancel",(HttpContext c,Guid id,Guid requestId)=>
            Results.Ok(Db(c).CancelExplanation(id,Actor(c),requestId)));
    }
}
