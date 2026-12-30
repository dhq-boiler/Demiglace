using System.Text.Json;

record DocumentRead(string Stamp);
record DocumentDelivery(int Number,string Origin,string[] Changed,string Status,DateTimeOffset At,
    bool Author,Guid? Pm,Guid? Po);
record DocumentReceipt(int Through,string? Pending);
record DocumentSignal(int Number,string Origin,string[] Changed,string Stage,DateTimeOffset At,
    bool Author,string[] Roles,string[] Waiting,bool Unread);
record DocumentInbox(DocumentSignal? Task,DocumentSignal[] Results,int Unread,string? Stamp);

sealed partial class Store
{
    static string DocumentMailbox(Guid project,Guid user)=>$"document-notices/{project}/{user}";

    void ClearDocumentNotifications(Guid project,Guid user)
    {
        var key=DocumentMailbox(project,user);
        foreach(var path in new[]{key,key+"/read"})
            if(db.Get(Key(path))!=null)db.Delete(Key(path));
    }

    // Until closure the same proposal can change with a Git refresh or a role expiring, without a write to the proposal.
    string[] WaitingFor(Project p,DocumentChange change)=>DocumentRoles
        .Where(r=>!change.Approvals.Any(a=>a.Role==r && LiveApproval(p,a))).ToArray();

    static string DocumentStage(DocumentChange change,GitMatch? git,string[] waiting)=>
        git is {Valid:false}?"gitCheck":
        change.Analysis==null?"analysis":
        change.Analysis.Items.Any(x=>x.Impact=="uncertain")?"uncertain":
        waiting.Length>0?"approval":
        git is {Integrated:true}?"publish":"integration";

    void SaveDocumentDecision(Project p,DocumentChange change)
    {
        Save($"{DocumentsKey(p.Id)}/{change.Number}",change);
        if(change.ClosedAt is not {} at)return;
        foreach(var (user,grant) in p.Members)
        {
            if(!grant.Current || grant.Pending || grant.Allows("audit"))continue;
            bool author=change.Author==user;
            if(!author && !grant.Allows("pm") && !grant.Allows("po"))continue;
            if(Load<Human>("user/"+grant.Name) is not {Digest.Length:>0} h || h.Id!=user)continue;
            Guid? Term(string role)=>grant.Allows(role)?TermFor(p.Id,user,role):null;
            var key=DocumentMailbox(p.Id,user);
            var recent=Load<List<DocumentDelivery>>(key)??[];
            recent.Add(new(change.Number,change.Origin,change.Changed,change.Status,at,author,Term("pm"),Term("po")));
            // The complete record remains in the proposal history. Keep the inbox independent of the size of the books.
            Save(key,recent.TakeLast(20).ToArray());
        }
    }

    public DocumentInbox DocumentNotifications(Guid project,Guid user)
        =>DocumentNotifications(Find(project,user),user,out _);

    DocumentInbox DocumentNotifications(Project p,Guid user,out DocumentReceipt receipt)
    {
        var grant=p.Members[user];
        var key=DocumentMailbox(p.Id,user);
        var head=DocumentIndex(p.Id);
        receipt=new(0,null);
        if(head.Latest==0)return new(null,[],0,null);
        var latest=ChangeAt(p.Id,head.Latest);
        var read=Load<DocumentReceipt>(key+"/read");
        Guid? Term(string role)=>grant.Allows(role)?TermFor(p.Id,user,role):null;
        var pm=Term("pm");
        var po=Term("po");
        var roles=DocumentRoles.Where(grant.Allows).ToArray();
        var personal=!grant.Allows("audit");
        var results=new List<DocumentSignal>();
        if(personal)
        {
            foreach(var row in Load<DocumentDelivery[]>(key)??[])
            {
                var live=roles.Where(r=>r=="pm"?row.Pm==pm:row.Po==po).ToArray();
                if(!row.Author && live.Length==0)continue;
                results.Add(new(row.Number,row.Origin,row.Changed,row.Status,row.At,
                    row.Author,live,[],row.Number>(read?.Through??0)));
            }
        }
        DocumentSignal? task=null;
        string? pending=null;
        if(latest.Status=="pending")
        {
            var waiting=WaitingFor(p,latest);
            var git=latest.Git==null?null:GitComparison(ReadGit(p.Id),latest.Git);
            var stage=DocumentStage(latest,git,waiting);
            var author=personal && latest.Author==user;
            var at=latest.Approvals.LastOrDefault()?.At??latest.Analysis?.At??latest.Created;
            if(author || roles.Length!=0)
                pending=Hash(JsonSerializer.SerializeToUtf8Bytes(new {latest.Id,at,stage,waiting,pm,po}));
            task=new(latest.Number,latest.Origin,latest.Changed,stage,at,author,roles,waiting,
                pending!=null && pending!=read?.Pending);
        }
        receipt=new(results.LastOrDefault()?.Number??0,pending);
        var unread=results.Count(x=>x.Unread)+(task?.Unread==true?1:0);
        var stamp=results.Count==0 && pending==null?null:
            Hash(JsonSerializer.SerializeToUtf8Bytes(new {p.Id,user,receipt,pm,po}));
        return new(task,results.ToArray(),unread,stamp);
    }

    public void ReadDocumentNotifications(Guid project,Guid user,string stamp)
    {
        var inbox=DocumentNotifications(Find(project,user),user,out var receipt);
        if(inbox.Stamp==null)throw new Denied(403);
        if(inbox.Stamp!=stamp)throw new Denied(409);
        if(inbox.Unread>0)Save(DocumentMailbox(project,user)+"/read",receipt);
    }
}
