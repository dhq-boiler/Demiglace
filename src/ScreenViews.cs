record SystemRole(bool Administrator);

sealed partial class Store
{
    public bool SystemAdmin(Guid actor)=>Load<SystemRole>("system-admin/"+actor)?.Administrator==true;

    public object SystemCatalog(Guid actor)
    {
        if(!SystemAdmin(actor))throw new Denied(403);
        return Keys("project").Select(key=>Load<Project>(key)??throw new Denied(409))
            .OrderBy(p=>p.Name).ThenBy(p=>p.Id).Select(p=>new {p.Id,p.Name}).ToArray();
    }

    // Opening an oversight screen must not grant access to its operational API.
    public object ScreenView(Guid id,Human actor,string view,int page)
    {
        var project=Find(id,actor.Id);
        var g=project.Members[actor.Id];
        bool audit=g.Allows("audit"),manage=g.Allows("manage");
        if(page is <0 or >1000000)throw new Denied(400);
        if(view=="decisions" && (audit || manage || g.Allows("read") || g.Allows("legislate")))
            return Dashboard(id,actor,true);
        if(!audit && !manage)throw new Denied(403);
        const int size=40;
        int start=page*size;
        object Slice(IEnumerable<object> source)
        {
            var rows=source.Take(size+1).ToArray();
            return new {items=rows.Take(size).ToArray(),more=rows.Length>size};
        }
        IEnumerable<int> Descending(string key)
        {
            for(int n=Count(key)-start;n>0;n--)yield return n;
        }
        switch(view)
        {
            case "issues":
                int count=Count($"count/{id}");
                var refs=Load<List<IssueRef>>($"refs/{id}/{page}")??[];
                return new {listStamp=ListStamp(id),flow=Flow(id),items=refs.Select(r=>new {r.Number,r.Title,r.State,r.Priority,r.Revision}).ToArray(),
                    translatedTitles=MemberTitles(project,GuestAt(id),refs),more=count>start+size};
            case "clients":
                return Slice(Keys("delegations/"+id).SelectMany(key=>Load<ClientIds>(key)?.Items??[])
                    .Select(Client).Where(c=>c.Project==id).OrderByDescending(c=>c.Expires).ThenBy(c=>c.Id)
                    .Skip(start).Select(c=>new {c.Account,c.Name,c.Scopes,Expires=c.Expiration(),c.Revoked}));
            case "inbox":
                var inbox=$"inbox/{id}/{actor.Id}";
                return Slice(Descending(inbox).Select(n=>{
                    var notice=Load<Notice>($"{inbox}/{n}")??throw new Denied(409);
                    return new {notice.Number,notice.Action,notice.At};
                }));
            case "admin" when audit:
                return Slice(project.Members.Values.OrderBy(m=>m.Name).Skip(start)
                    .Select(m=>new {m.Name,m.Roles,m.Pending,m.Current,m.Until,m.Sensitive}));
            case "protection" when audit:
                var key=$"inventory/{id}";
                var policy=Rules(id);
                return new {policy.QuotaBytes,policy.RetentionSeconds,used=Used(id),more=Count(key)>start+size,
                    items=Descending(key).Take(size).Select(n=>{
                        var file=Guid.Parse(Load<string>($"{key}/{n}")!);
                        var m=Meta(id,file);
                        return new {file,m.Kind,m.Bytes,m.Expires,m.ProtectUntil,m.Expired,deleted=m.DeletedAt!=null};
                    }).ToArray()};
            default:throw new Denied(403);
        }
    }
}
