using System.Text.Json;
using System.Text.RegularExpressions;

record PrRepository(Guid Id,string Provider,string Path,string Target,string Mode,int Revision=1,bool Enabled=false);
record PrRegistration(string Provider,string Path,string Target,string Mode="independent",Guid? Repository=null,int Revision=0);
record PrConnection(int Revision,string Action,bool Confirm=false);
record PrCreate(Guid Repository,string? Source,Guid[] Issues,string? Title=null,string? Body=null,
    int? External=null,bool Draft=true,int RepositoryRevision=0);
record PrPosition(string Path,string Side,int Line);
record PrCommand(int Revision,string Action,string? Text=null,string? Pin=null,Guid? Issue=null,int? Thread=null,
    PrPosition? Position=null,bool Confirm=false,Guid? Reviewer=null,string? Title=null,int? External=null,bool PublishReady=false);
record PrCommit(string Sha,string Subject,string Author);
record PrFile(string Path,string Status,string Patch,bool Binary=false);
record PrDiff(string Base,string Head,string? Tree,bool Conflict,PrCommit[] Commits,PrFile[] Files);
record PrRemark(string Id,string Author,string Kind,string Text,DateTimeOffset At,string? Head=null,
    PrPosition? Position=null,bool? Resolved=null,Guid? Account=null);
record PrOrigin(int Number,string Id,string Source,string Author,string Title,string Body,string State,string Checks,
    bool Mergeable,PrRemark[] Remarks,string? Merged=null,bool Truncated=false);
record PrObservation(PrDiff? Diff=null,PrOrigin? Origin=null,string? Merged=null);
record PrReceipt(string Id,string Author,DateTimeOffset At,string Pin,Guid Reviewer);
record PrEdition(int Version,DateTimeOffset At,string Content,string Base,string Head);
record PrVote(Guid Actor,string Name,string Action,string Pin,DateTimeOffset At);
record PrDiscussion(int Number,Guid Actor,string Name,PrPosition Position,string Pin,string Head,int Edition,bool Resolved=false);
record PrEvent(int Number,DateTimeOffset At,Guid Actor,string Name,string Action,string? Text,
    string? Pin,string? Head,PrPosition? Position,int? Thread);
record PrIssue(Guid Id,int Number,string Title,int Revision,string State,int Entries,string? Check,int Review);
record PrRow(int Number,Guid Repository,string Mode,string Title,string Source,string State,string Name,
    int? External,Guid[] Issues,DateTimeOffset Updated,string? Head,string? Pending,string? Error,string? Uncertain);
record PrItem(Guid Id,int Number,Guid Repository,string Mode,Guid Author,string Name,string Title,string Body,
    string Source,Guid[] Issues,string State,int? External,DateTimeOffset Created,
    int Revision=0,int Generation=1,Guid? Reviewer=null,DateTimeOffset? CheckedAt=null,string? Content=null,
    string? Merged=null,PrVote? Proof=null,PrVote[]? Votes=null,PrDiscussion[]? Threads=null,
    PrTask? Work=null,string? Error=null,PrUncertain? Uncertain=null,int Edition=0,PrReceipt[]? Receipts=null)
{
    public bool Linked => Mode=="linked";
    public bool Active => State is "draft" or "open";
}
record PrGate(string Pin,PrIssue[] Issues,bool CanReview,bool CanVerify,bool CanMerge,
    string[] Blockers,string[] Approved,string[] Changes,bool Verified);

sealed partial class Store
{
    const int PrPage=32;
    static string PrRoot(Guid project)=>$"pr/{project}";
    static string PrKey(Guid project,int number)=>$"{PrRoot(project)}/items/{number}";
    static string PrDirectory(Guid project)=>PrRoot(project)+"/repositories";
    static string PrByIssue(Guid project,Guid id)=>$"{PrRoot(project)}/issues/{id}";
    List<PrRepository> PrRepositories(Guid project)=>Load<List<PrRepository>>(PrDirectory(project))??[];
    PrRepository PrRepo(Guid project,Guid id)=>PrRepositories(project).SingleOrDefault(r=>r.Id==id)??throw new Denied(404);
    PrItem PrRead(Guid project,int n)=>Load<PrItem>(PrKey(project,n))??throw new Denied(404);
    PrObservation? PrData(Guid project,int n)
    {
        var root=PrKey(project,n);
        var observation=Load<PrObservation>(root+"/observation");
        if(observation!=null && PrRead(project,n).Content is {} content)
            return observation with {Diff=Load<PrDiff>(root+"/diff/"+content)??throw new Denied(503)};
        return observation;
    }

    public object ReadPrEdition(Guid project,int number,int version,Human actor)
    {
        var p=Require(project,actor.Id,"read");
        if(!PrVisible(p.Members[actor.Id]))throw new Denied(403);
        var key=PrKey(project,number);
        var entry=Load<PrEdition>($"{key}/editions/{version}")??throw new Denied(404);
        var diff=Load<PrDiff>(key+"/diff/"+entry.Content)??throw new Denied(503);
        return new {entry,diff};
    }
    List<int> PrLinks(Guid project,Guid issue)=>Load<List<int>>(PrByIssue(project,issue))??[];
    bool HasChangeRequest(Guid project,Guid issue)=>PrLinks(project,issue).Count!=0;
    static bool PrBranch(string? s)=>s is {Length:>0 and <=160} && s!="HEAD" &&
        Regex.IsMatch(s,@"\A[a-zA-Z0-9_][a-zA-Z0-9._/-]*\z") && !s.Contains("..") &&
        !s.Split('/').Any(x=>x.Length==0 || x.StartsWith('.') || x.EndsWith('.') || x.EndsWith(".lock",StringComparison.OrdinalIgnoreCase));
    static string PrText(string? text,int limit,bool optional=false)
    {
        var s=text?.Trim()??"";
        if(s.Length>limit || !optional && s.Length==0 || s.Any(c=>char.IsControl(c) && c is not ('\r' or '\n' or '\t')))
            throw new Denied(400);
        return s;
    }
    static string PrTitle(string? text)
    {
        var value=PrText(text,160);
        return value.Any(char.IsControl)?throw new Denied(400):value;
    }
    static void PrBound<T>(T value)
    {
        if(JsonSerializer.SerializeToUtf8Bytes(value).Length>240*1024)throw new Denied(413);
    }
    IEnumerable<PrRow> PrRows(Guid project)
    {
        var root=PrRoot(project);
        for(int i=(Count(root)+PrPage-1)/PrPage-1;i>=0;i--)
        {
            var page=Load<List<PrRow>>($"{root}/list/{i}")??throw new Denied(503);
            for(int j=page.Count-1;j>=0;j--)yield return page[j];
        }
    }
    void PrUnique(Guid project,Guid repository,string source,int? external,int except=0,bool active=true)
    {
        if(PrRows(project).Any(x=>x.Number!=except && x.Repository==repository &&
            (external!=null && x.External==external ||
             active && source!="" && x.Source==source &&
                (x.State is "open" or "draft" || x.Pending=="reopen" || x.Uncertain=="reopen"))))throw new Denied(409);
    }

    public object ConfigurePr(Guid project,Human actor,PrRegistration edit)
    {
        Require(project,actor.Id,"manage");
        if(Control(project).Stopped)throw new Denied(409);
        var path=edit.Path?.Trim().ToLowerInvariant()??"";
        if(edit.Provider is not ("github" or "gitlab") || edit.Mode is not ("independent" or "linked") ||
            !PrBranch(edit.Target) || path.Length>160 || path.EndsWith(".git",StringComparison.Ordinal) ||
            (edit.Provider=="github" ? !GitHubLink.ValidRepository(path) :
             !Regex.IsMatch(path,@"\A[a-z0-9_][a-z0-9_.-]*(/[a-z0-9_][a-z0-9_.-]*)+\z")))throw new Denied(400);
        var list=PrRepositories(project);
        if(list.Any(r=>r.Id!=edit.Repository && r.Provider==edit.Provider && r.Path==path))throw new Denied(409);
        if(edit.Mode=="independent" && edit.Provider=="github" &&
            GitHubSettings.Read(project).Repositories.Contains(path,StringComparer.OrdinalIgnoreCase))throw new Denied(409);
        PrRepository repo;
        if(edit.Repository is Guid id)
        {
            var old=list.SingleOrDefault(r=>r.Id==id)??throw new Denied(404);
            // Historical approvals belong to one immutable target and one authority.
            if(old.Revision!=edit.Revision || old.Enabled || PrRows(project).Any(x=>x.Repository==id))throw new Denied(409);
            repo=new(id,edit.Provider,path,edit.Target,edit.Mode,old.Revision+1);
            list[list.IndexOf(old)]=repo;
        }
        else
        {
            if(list.Count>=64 || edit.Revision!=0)throw new Denied(409);
            repo=new(Guid.NewGuid(),edit.Provider,path,edit.Target,edit.Mode);
            list.Add(repo);
        }
        Save(PrDirectory(project),list);
        Log(project,actor.Id,"pr.repository",repo.Id,$"{repo.Provider}/{repo.Path} {repo.Mode} {repo.Target}");
        return repo;
    }

    static bool PrVisible(Grant grant)=>grant.Allows("read") &&
        (grant.Allows("write") || grant.Allows("run") || grant.Allows("approve") || grant.Allows("manage") || grant.Allows("audit"));

    public object ListPr(Guid project,Human actor,Guid? issue,string? state,string? q,int page)
    {
        var p=Require(project,actor.Id,"read");
        var grant=p.Members[actor.Id];
        if(!PrVisible(grant))throw new Denied(403);
        if(page is <0 or >100000 || q?.Length>160 || state is not (null or "" or "active" or "open" or "draft" or "closed" or "merged"))
            throw new Denied(400);
        if(issue.HasValue)GetIssue(project,issue.Value);
        var repositories=PrRepositories(project);
        var query=q?.Trim()??"";
        bool Hit(string value)=>value.Contains(query,StringComparison.OrdinalIgnoreCase);
        var rows=PrRows(project).Where(r=>(!issue.HasValue || r.Issues.Contains(issue.Value)) &&
            (string.IsNullOrEmpty(state) || r.State==state || state=="active" && r.State is "open" or "draft") &&
            (query=="" || Hit(r.Title) || Hit(r.Source) || Hit(r.Name) || query=="#"+r.Number ||
             repositories.Any(x=>r.Repository==x.Id && Hit(x.Path))))
            .Skip(page*PrPage).Take(PrPage+1).ToList();
        return new {repositories,items=rows.Take(PrPage),more=rows.Count>PrPage,page,
            canManage=grant.Allows("manage"),canWrite=grant.Allows("write"),canConnect=grant.Allows("manage") && grant.Allows("environment"),
            stopped=Control(project).Stopped,actor=actor.Id};
    }

    void PrAttach(Guid project,PrItem item,Guid issue)
    {
        var list=PrLinks(project,issue);
        if(list.Count>=100 || list.Contains(item.Number))throw new Denied(409);
        list.Add(item.Number);
        Save(PrByIssue(project,issue),list);
    }

    public object NewPr(Guid project,Human actor,PrCreate input)
    {
        Require(project,actor.Id,"write");
        if(Control(project).Stopped)throw new Denied(409);
        var repo=PrRepo(project,input.Repository);
        if(input.RepositoryRevision!=repo.Revision)throw new Denied(409);
        if(input.Issues is not {Length:>0 and <=16} || input.Issues.Distinct().Count()!=input.Issues.Length)
            throw new Denied(400);
        foreach(var id in input.Issues)GetIssue(project,id);
        bool import=input.External.HasValue;
        string source=input.Source?.Trim()??"";
        if(import ? repo.Mode!="linked" || input.External<=0 || source.Length!=0 :
            !PrBranch(source) || source==repo.Target)throw new Denied(400);
        PrUnique(project,repo.Id,source,input.External);
        int n=checked(Count(PrRoot(project))+1);
        var title=import?$"{(repo.Provider=="github"?"PR":"MR")} #{input.External} の照合待ち":PrTitle(input.Title);
        var item=new PrItem(Guid.NewGuid(),n,repo.Id,repo.Mode,actor.Id,actor.Name,title,
            import?"":PrText(input.Body,6000,true),source,input.Issues,
            input.Draft || repo.Mode=="linked"?"draft":"open",input.External,DateTimeOffset.UtcNow);
        Save(PrRoot(project),new IssueCount(n));
        foreach(var id in item.Issues)PrAttach(project,item,id);
        return PrSave(project,actor,item,import?"import":"create");
    }

    object PrSave(Guid project,Human actor,PrItem item,string action,string? text=null,
        string? pin=null,PrPosition? position=null,int? thread=null)
    {
        var root=PrKey(project,item.Number);
        item=item with {Revision=checked(item.Revision+1)};
        PrBound(item);
        Save(root,item);
        var at=DateTimeOffset.UtcNow;
        var head=PrData(project,item.Number)?.Diff?.Head;
        var ev=new PrEvent(item.Revision,at,actor.Id,actor.Name,action,text,pin,head,position,thread);
        Save($"{root}/events/{item.Revision}",ev);
        var key=$"{PrRoot(project)}/list/{(item.Number-1)/PrPage}";
        var page=Load<List<PrRow>>(key)??[];
        var row=new PrRow(item.Number,item.Repository,item.Mode,item.Title,item.Source,item.State,item.Name,item.External,
            item.Issues,at,head,item.Work?.Action,item.Error,item.Uncertain?.Action);
        int index=(item.Number-1)%PrPage;
        if(index==page.Count || page[index].State!=item.State || action=="link")
        {
            foreach(var issue in item.Issues.Where(id=>index==page.Count || action!="link" || !page[index].Issues.Contains(id)))
            {
                var marks=PrByIssue(project,issue)+"/marks";
                var count=Count(marks)+1;
                Save(marks,new IssueCount(count));
                Save($"{marks}/{count}",new PrMark(at,actor.Name,item.Number,action=="link"?"link":item.State));
            }
        }
        if(index==page.Count)page.Add(row);else page[index]=row;
        PrBound(page);
        Save(key,page);
        Log(project,actor.Id,"pr."+action,item.Id,$"#{item.Number} v{item.Revision} {head} {pin}");
        return new {item.Number,item.Revision,item.State};
    }
}
