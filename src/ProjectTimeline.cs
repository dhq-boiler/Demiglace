record RenameProject(string Name,int Revision);
record ProjectNameEvent(int Revision,DateTimeOffset At,string Actor,string? Previous,string Name);

sealed partial class Store
{
    public object ProjectTimeline(Guid id,Human actor,int? before)
    {
        var project=Find(id,actor.Id);
        var key=$"project-names/{id}";
        var latest=Count(key);
        if(before is int cursor && (cursor<1 || cursor>latest)) throw new Denied(400);
        var start=before-1??latest;
        var events=new List<ProjectNameEvent>();
        var first=Math.Max(0,start-19);
        for(var i=start;i>=first;i--)
        {
            if(i==0)
            {
                var created=Load<Audit>($"audit/{id}/1");
                if(created is { Action:"create",Grant:not null })
                    events.Add(new(0,created.At,created.Grant.Name,null,
                        latest==0 ? project.Name : (Load<ProjectNameEvent>($"{key}/1")?.Previous??throw new Denied(409))));
            }
            else events.Add(Load<ProjectNameEvent>($"{key}/{i}")??throw new Denied(409));
        }
        return new {project.Name,revision=latest,events,more=first>0};
    }

    public object ChangeProjectName(Guid id,Human actor,RenameProject input)
    {
        var project=Require(id,actor.Id,"manage");
        var key=$"project-names/{id}";
        var latest=Count(key);
        if(input.Revision!=latest) throw new Denied(409);
        if(string.IsNullOrWhiteSpace(input.Name)||input.Name.Length>80||input.Name.Any(char.IsControl))
            throw new Denied(400);
        var name=input.Name.Trim();
        if(name==project.Name) throw new Denied(400);
        // Membership revision also guards outstanding invitations.
        var next=checked(latest+1);
        Save($"project/{id}",project with {Name=name});
        Save($"{key}/{next}",new ProjectNameEvent(next,DateTimeOffset.UtcNow,actor.Name,project.Name,name));
        Save(key,new IssueCount(next));
        Log(id,actor.Id,"project.rename",id,$"v{next}");
        return ProjectTimeline(id,actor,null);
    }
}
