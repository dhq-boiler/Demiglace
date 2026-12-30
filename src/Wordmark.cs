record DecisionOption(string Label,string Description);
record DecisionPrompt(string Title,string Guidance,DecisionOption[] Options)
{
    public void Validate()
    {
        static bool Valid(string value,int limit)=>!string.IsNullOrWhiteSpace(value) &&
            value.Length<=limit && value.Trim()==value && !value.Any(char.IsControl);
        if(!Valid(Title,80)||!Valid(Guidance,400)||Options is not {Length:>=2 and <=8} ||
           Options.Any(x=>x==null||!Valid(x.Label,40)||!Valid(x.Description,240)) ||
           Options.Select(x=>x.Label).Distinct(StringComparer.OrdinalIgnoreCase).Count()!=Options.Length)
            throw new Denied(400);
    }

    public DecisionOption? Resolve(string? key)=>Options.Where((_,i)=>key==$"choice{i+1}").FirstOrDefault();
}
record WordmarkRequest(Guid Issue,int Revision,string Recipient,DecisionPrompt? Prompt=null);
record WordmarkSelection(Guid Request,string Option,FollowupConsent? Followup=null);
record WordmarkChoice(Guid Id,Guid Issue,int Number,int Revision,Guid Owner,string Name,
    DateTimeOffset Requested,string? Option=null,DateTimeOffset? Decided=null,DecisionPrompt? Prompt=null);

sealed partial class Store
{
    static string WordmarkRoot(Guid project,Guid owner)=>$"wordmark/{project}/{owner}";

    object? MyWordmark(Guid project,Human actor)
    {
        var root=WordmarkRoot(project,actor.Id);
        if(Load<WordmarkChoice>($"{root}/{Count(root)}") is not {} choice) return null;
        var stale=GetIssue(project,choice.Issue).Revision!=choice.Revision;
        return new {choice,sequence=DecisionNumber(project,choice.Id),stale,followup=ChoiceFollowup(project,choice,stale)};
    }

    public object ReadChoice(Guid project,Human actor,string number)
    {
        Require(project,actor.Id,"manage");
        Require(project,actor.Id,"read");
        var root=WordmarkRoot(project,actor.Id);
        int last=Count(root);
        for(int n=last;n>=1;n--)
        {
            var choice=Load<WordmarkChoice>($"{root}/{n}")??throw new Denied(404);
            if(choice.Owner==actor.Id && DecisionNumber(project,choice.Id)==number)
            {
                var stale=n!=last||GetIssue(project,choice.Issue).Revision!=choice.Revision;
                return new {choice,sequence=number,stale,followup=ChoiceFollowup(project,choice,stale)};
            }
        }
        throw new Denied(404);
    }

    public WordmarkChoice RequestWordmark(Guid project,Human actor,WordmarkRequest input)
    {
        Require(project,actor.Id,"manage");
        Require(project,actor.Id,"read");
        if(input.Recipient!=actor.Name) throw new Denied(403);
        input.Prompt?.Validate();
        var issue=GetIssue(project,input.Issue);
        if(issue.Revision!=input.Revision || issue.Resolution!=null) throw new Denied(409);
        var root=WordmarkRoot(project,actor.Id);
        var n=Count(root);
        if(n>0)
        {
            var previous=Load<WordmarkChoice>($"{root}/{n}")??throw new Denied(409);
            if(previous.Option==null && GetIssue(project,previous.Issue).Revision==previous.Revision)
                throw new Denied(409);
        }
        var request=new WordmarkChoice(Guid.NewGuid(),issue.Id,issue.Number,issue.Revision,actor.Id,
            actor.Name,DateTimeOffset.UtcNow,Prompt:input.Prompt);
        NumberDecision(project,request.Id);
        Save(root,new IssueCount(checked(n+1)));
        Save($"{root}/{n+1}",request);
        Log(project,actor.Id,input.Prompt==null?"wordmark.request":"decision.request",issue.Id,$"{request.Id} v{issue.Revision}");
        return request;
    }

    public WordmarkChoice ChooseWordmark(Guid project,Human actor,WordmarkSelection input)
    {
        Require(project,actor.Id,"manage");
        Require(project,actor.Id,"read");
        var root=WordmarkRoot(project,actor.Id);
        var key=$"{root}/{Count(root)}";
        var choice=Load<WordmarkChoice>(key)??throw new Denied(404);
        if(choice.Id!=input.Request) throw new Denied(404);
        if(choice.Option!=null || GetIssue(project,choice.Issue).Revision!=choice.Revision) throw new Denied(409);
        if(choice.Prompt is {} prompt ? prompt.Resolve(input.Option)==null : input.Option is not ("playfairdisplay" or "cormorantgaramond" or "bodonimoda" or "parisienne"))
            throw new Denied(400);
        var answer=choice with { Option=input.Option,Decided=DateTimeOffset.UtcNow };
        if(input.Followup is {} consent)
            EnqueueFollowup(Find(project,actor.Id),actor,ChoiceSource(project,answer,input.Option),consent);
        Save(key,answer);
        Log(project,actor.Id,choice.Prompt==null?"wordmark.choose":"decision.choose",choice.Issue,$"{choice.Id} {answer.Option}");
        return answer;
    }
}
