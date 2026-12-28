record CharterInput(int Revision, string Principles, string Reason, int Quorum, int RequiredYes,
    bool SeparateAuthor, int PolicyRevision, string[] Mandatory,bool? AutoComplete=null,bool? PmoAcceptance=null,Guid? Confirmation=null);
record ProjectCharter(int Revision, string Principles, string Reason, int Quorum, int RequiredYes,
    bool SeparateAuthor, CourtPolicy Policy, string? Author, DateTimeOffset? At,bool AutoComplete=false,bool PmoAcceptance=false);

sealed partial class Store
{
    static string CharterKey(Guid project)=>$"constitution/{project}";

    ProjectCharter Charter(Guid project,int? revision=null)
    {
        var key=CharterKey(project);
        var version=revision??Count(key);
        if(version==0 && revision==null)return new(0,"","",2,1,false,PolicyFor(project),null,null);
        return Load<ProjectCharter>($"{key}/{version}")??throw new Denied(404);
    }

    public object ReadCharter(Guid project,Human actor,int? revision=null)
    {
        var member=Find(project,actor.Id).Members[actor.Id];
        return new {document=Charter(project,revision),latest=Count(CharterKey(project)),
            policy=PolicyFor(project),canEdit=member.Allows("manage"),canSetTests=member.Allows("environment")};
    }

    public object CharterHistory(Guid project,Human actor,int? before)
    {
        Find(project,actor.Id);
        var latest=Count(CharterKey(project));
        if(before.HasValue && (before.Value<1 || before.Value>latest))throw new Denied(400);
        var first=before.HasValue?before.Value-1:latest;
        var end=Math.Max(0,first-10);
        var items=new List<object>();
        static object Terms(ProjectCharter c)=>new {
            c.Quorum,c.RequiredYes,c.SeparateAuthor,c.Policy.Mandatory,c.AutoComplete,c.PmoAcceptance
        };
        // Compare the saved policies. The active test policy may have changed between amendments.
        var entry=first>0?Charter(project,first):null;
        for(var version=first;version>end;version--)
        {
            if(entry==null || entry.Revision!=version)throw new Denied(409);
            var previous=version>1?Charter(project,version-1):null;
            items.Add(new {entry.Revision,entry.Author,entry.At,entry.Reason,
                textChanged=previous?.Principles!=entry.Principles,
                terms=Terms(entry),previous=previous==null?null:Terms(previous)});
            entry=previous;
        }
        return new {latest,items,before=end>0?(int?)(end+1):null};
    }

    public object AmendCharter(Guid project,Human actor,CharterInput input)
    {
        Require(project,actor.Id,"manage");
        var key=CharterKey(project);
        var policy=PolicyFor(project);
        if(Count(key)!=input.Revision || policy.Revision!=input.PolicyRevision)throw new Denied(409);
        if(!Filled(input.Principles,8000)||!Filled(input.Reason,500)||
            input.Quorum is <2 or >32 || input.RequiredYes is <1 or >32 ||
            input.Mandatory==null)throw new Denied(400);
        VerifyCharterText(project,actor,input);
        if(!policy.Mandatory.SequenceEqual(input.Mandatory))
            policy=SetCourtPolicy(project,actor,new(input.PolicyRevision,input.Mandatory));
        var previous=Charter(project);
        var next=new ProjectCharter(checked(input.Revision+1),input.Principles.Trim(),input.Reason.Trim(),
            input.Quorum,input.RequiredYes,input.SeparateAuthor,policy,actor.Name,DateTimeOffset.UtcNow,
            input.AutoComplete??previous.AutoComplete,input.PmoAcceptance??previous.PmoAcceptance);
        Save($"{key}/{next.Revision}",next);
        Save(key,new IssueCount(next.Revision));
        Log(project,actor.Id,"constitution.amend",project,$"v{next.Revision} court={policy.Revision} quorum={next.Quorum} yes={next.RequiredYes} separate={next.SeparateAuthor} pmo={next.AutoComplete} acceptance={next.PmoAcceptance}");
        return ReadCharter(project,actor);
    }
}
