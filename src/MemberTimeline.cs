sealed partial class Store
{
    public object MemberTimeline(Guid id,Human actor,int? before)
    {
        var project=Find(id,actor.Id);
        var access=project.Members[actor.Id];
        if(!access.Allows("manage")&&!access.Allows("audit"))throw new Denied(403);
        if(before is int cursor&&(cursor<1||cursor>project.Revision))throw new Denied(400);
        var last=before-1??project.Revision;
        var first=Math.Max(1,last-19);
        Audit Read(int n)=>Load<Audit>($"audit/{id}/{n}")??throw new Denied(409);
        var page=new List<(int Revision,Audit Row)>();
        for(var i=last;i>=first;i--)page.Add((i,Read(i)));

        // Older records only stored the post-change grant. Recover names as of the event.
        var needed=page.Where(x=>x.Row.ActorName==null)
            .SelectMany(x=>new[]{x.Row.Actor,x.Row.Target}).ToHashSet();
        var prior=new Dictionary<Guid,Grant>();
        for(var i=first-1;i>=1&&needed.Count>0;i--)
        {
            var row=Read(i);
            if(needed.Remove(row.Target)&&row.Grant!=null)prior[row.Target]=row.Grant;
        }
        var events=new List<object>();
        foreach(var (revision,row) in page.AsEnumerable().Reverse())
        {
            var previous=row.ActorName==null?prior.GetValueOrDefault(row.Target):row.Previous;
            var name=row.Grant?.Name??previous?.Name??throw new Denied(409);
            var by=row.ActorName??(row.Actor==row.Target?name:prior.GetValueOrDefault(row.Actor)?.Name);
            events.Add(new {revision,row.At,actor=by??"不明",target=name,row.Action,previous,row.Grant});
            if(row.Grant==null)prior.Remove(row.Target);
            else prior[row.Target]=row.Grant;
        }
        events.Reverse();
        return new {events,more=first>1};
    }
}
