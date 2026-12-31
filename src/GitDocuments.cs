using System.Text.Json;
using System.Text.RegularExpressions;

record GitChapter(string Path,string Body);
record GitFile(string Kind,string Path,string Body);
record GitTree(string Branch,string Commit,GitFile[] Files);
record GitFeed(Guid Project,string Label,string Repository,string[] Roots,GitTree[] Trees,DateTimeOffset FetchedAt);
record GitPin(string Label,string Repository,string[] Roots,string[] Paths,string Target,string Branch,string Commit,
    DateTimeOffset FetchedAt,string[] Digests,string? IntegratedCommit=null,DateTimeOffset? IntegratedAt=null);
record GitMatch(bool Valid,bool Integrated,string? Commit,DateTimeOffset? At);
record GitDocumentInput(int Latest,string Repository,string Target,string Branch,string Commit,string[] Paths,
    string? Reason=null,Guid? Replace=null,string[]? Digests=null);

sealed partial class Store
{
    static readonly JsonSerializerOptions GitJson=new(JsonSerializerDefaults.Web);
    static bool GitText(string? value,int max)=>Filled(value,max) &&
        !value!.Any(c=>char.IsControl(c) || c is >= '\u202a' and <= '\u202e' or >= '\u2066' and <= '\u2069');
    static bool GitPath(string? path)=>GitText(path,240) && !path!.Contains('\\') &&
        path.Split('/').All(s=>s is not ("" or "." or ".."));
    static bool IncludesPath(string root,string path)=>path==root || path.StartsWith(root+"/",StringComparison.Ordinal);

    // Only the operator's project-specific export is visible. No URLs, commands or local paths come from the browser.
    static GitFeed? ReadGit(Guid project,bool manuals=false)
    {
        try
        {
            var kinds=manuals?ManualKinds:DocumentKinds;
            var suffix=manuals?".runbooks":"";
            var file=new FileInfo($"/git-documents/{project}{suffix}.json");
            if(!file.Exists || file.Length>6_000_000 || file.LinkTarget!=null)return null;
            using var input=file.Open(FileMode.Open,FileAccess.Read,FileShare.Read|FileShare.Delete);
            var feed=JsonSerializer.Deserialize<GitFeed>(input,GitJson);
            if(feed==null || feed.Project!=project || !GitText(feed.Label,80) ||
                !GitText(feed.Repository,64) || !Regex.IsMatch(feed.Repository,@"\A[a-f0-9]{64}\z") ||
                feed.Roots?.Length!=kinds.Length || !feed.Roots.All(GitPath) || feed.Roots.Distinct().Count()!=kinds.Length ||
                feed.Trees is not {Length:1 or 2} || feed.FetchedAt>DateTimeOffset.UtcNow.AddMinutes(1))return null;
            var branches=new HashSet<string>();
            foreach(var tree in feed.Trees)
            {
                if(tree==null || !GitText(tree.Branch,160) || !branches.Add(tree.Branch) ||
                    !GitText(tree.Commit,64) || !Regex.IsMatch(tree.Commit,@"\A[a-f0-9]{40}([a-f0-9]{24})?\z") ||
                    tree.Files is not {Length:>=1 and <=96})return null;
                var paths=new HashSet<string>();
                int total=0;
                foreach(var f in tree.Files)
                {
                    if(f==null || !GitPath(f.Path) || !f.Path.EndsWith(".md",StringComparison.OrdinalIgnoreCase) ||
                        !paths.Add(f.Path) || !Filled(f.Body,48000) || f.Body.Contains('\0') ||
                        (total+=f.Body.Length)>400000)return null;
                    var root=feed.Roots.Where(r=>IncludesPath(r,f.Path)).MaxBy(r=>r.Length);
                    if(root==null || Array.IndexOf(feed.Roots,root)!=Array.IndexOf(kinds,f.Kind))return null;
                }
            }
            return feed;
        }
        catch(Exception e) when(e is IOException or UnauthorizedAccessException or JsonException or ArgumentException)
        {
            return null;
        }
    }

    static bool Fresh(GitFeed? feed)=>feed!=null && feed.FetchedAt>=DateTimeOffset.UtcNow.AddMinutes(-15);
    static bool SameGit(GitFeed feed,GitPin pin)=>feed.Repository==pin.Repository && feed.Roots.SequenceEqual(pin.Roots)
        && feed.Trees[0].Branch==pin.Target;
    static GitChapter[][] Books(GitTree tree,string[] paths)=>DocumentKinds.Select((k,i)=>
        tree.Files.Where(f=>f.Kind==k && IncludesPath(paths[i],f.Path)).OrderBy(f=>f.Path,StringComparer.Ordinal)
            .Select(f=>new GitChapter(f.Path,f.Body)).ToArray()).ToArray();
    static string[] Digests(GitChapter[][] books)=>books.Select(b=>Hash(JsonSerializer.SerializeToUtf8Bytes(b))).ToArray();

    static GitMatch GitComparison(GitFeed? feed,GitPin pin)
    {
        if(feed==null || !Fresh(feed) || !SameGit(feed,pin))return new(false,false,null,null);
        var main=feed.Trees[0];
        var integrated=Digests(Books(main,pin.Paths)).SequenceEqual(pin.Digests);
        var source=feed.Trees.SingleOrDefault(t=>t.Branch==pin.Branch);
        // A merged branch may have been deleted. A moved branch still requires a new review.
        var valid=source==null?integrated:source.Commit==pin.Commit &&
            Digests(Books(source,pin.Paths)).SequenceEqual(pin.Digests);
        return new(valid,valid && integrated,main.Commit,feed.FetchedAt);
    }

    static GitMatch CheckGit(Guid project,GitPin pin)
    {
        var result=GitComparison(ReadGit(project),pin);
        return result.Valid?result:throw new Denied(409);
    }

    static object? GitOverview(Guid project,Grant grant,DocumentHead head,DocumentChange? change)
    {
        var live=head.Git;
        var pending=change is {Status:"pending"}?change.Git:null;
        var manage=grant.Allows("manage");
        var feed=ReadGit(project);
        if(live==null && pending==null && (!manage || feed==null))return null;
        var active=live!=null && feed!=null && SameGit(feed,live);
        var reviewing=pending!=null && feed!=null && SameGit(feed,pending);
        var visible=feed!=null && (manage || active || reviewing);
        var paths=active?live!.Paths:reviewing?pending!.Paths:feed?.Roots;
        return new {
            current=live,manage,match=pending==null?null:GitComparison(feed,pending),
            feed=!visible?null:new {
                feed!.Repository,feed.Label,feed.FetchedAt,fresh=Fresh(feed),paths,
                target=feed.Trees[0].Branch,roots=manage?feed.Roots:null,
                trees=feed.Trees.Select(t=>new {
                    t.Branch,t.Commit,
                    changed=!active || !Digests(Books(t,paths!)).SequenceEqual(live!.Digests),
                    files=manage?t.Files.Select(f=>new {f.Kind,f.Path}).ToArray():null
                }).ToArray()
            }
        };
    }

    GitChapter[] ChaptersAt(Guid project,int number,string kind)
    {
        var key=$"{DocumentsKey(project)}/{number}/{kind}";
        var paths=Load<string[]>(key)??throw new Denied(409);
        return paths.Select((path,i)=>new GitChapter(path,DocumentEncoding.GetString(
            db.Get(Key($"{key}/{i}"))??throw new Denied(409)))).ToArray();
    }

    public object GitDocuments(Guid project,Human actor,GitDocumentInput input,bool preview)
    {
        var p=Find(project,actor.Id);
        var grant=p.Members[actor.Id];
        if(grant.Allows("audit"))throw new Denied(403);
        var head=DocumentIndex(project);
        if(head.Latest!=input.Latest)throw new Denied(409);
        var prior=head.Latest==0?null:ChangeAt(project,head.Latest);
        if(prior is {Status:"pending"})
        {
            if(input.Replace!=prior.Id || prior.Git==null)throw new Denied(409);
            if(prior.Author!=actor.Id)throw new Denied(403);
        }
        else if(input.Replace!=null)throw new Denied(409);
        if(!grant.Allows("manage") && head.Git==null)throw new Denied(403);
        var feed=ReadGit(project)??throw new Denied(409);
        if(!Fresh(feed) || input.Repository!=feed.Repository || input.Target!=feed.Trees[0].Branch ||
            feed.Trees.SingleOrDefault(t=>t.Branch==input.Branch && t.Commit==input.Commit) is not {} tree)
            throw new Denied(409);
        if(input.Paths is not {Length:3} || !input.Paths.All(GitPath) ||
            input.Paths.Where((path,i)=>!IncludesPath(feed.Roots[i],path)).Any())throw new Denied(400);
        var live=head.Git;
        var configuring=live==null || !SameGit(feed,live) || !input.Paths.SequenceEqual(live.Paths);
        if(configuring && !grant.Allows("manage"))throw new Denied(403);
        var books=Books(tree,input.Paths);
        if(books.Any(b=>b.Length==0))throw new Denied(400);
        var digests=Digests(books);
        var changed=Enumerable.Range(0,3).Where(i=>configuring || digests[i]!=live!.Digests[i]).ToArray();
        if(changed.Length==0)throw new Denied(400);
        var pin=new GitPin(feed.Label,feed.Repository,feed.Roots,input.Paths,input.Target,tree.Branch,tree.Commit,
            feed.FetchedAt,digests);
        if(preview)return new {pin,changes=changed.Select(i=>new {kind=DocumentKinds[i],chapters=books[i]}).ToArray()};
        if(!Filled(input.Reason,500))throw new Denied(400);
        if(input.Digests==null || !digests.SequenceEqual(input.Digests))throw new Denied(409);
        UntrustedText.RequireSafe(input.Reason);
        foreach(var book in books)
            foreach(var chapter in book)UntrustedText.RequireSafe(chapter.Path,chapter.Body);
        var now=DateTimeOffset.UtcNow;
        if(prior is {Status:"pending"})
        {
            SaveDocumentDecision(p,prior with {Status="superseded",ClosedBy=actor.Name,ClosedAt=now});
            Log(project,actor.Id,"document.replace",prior.Id,$"proposal={prior.Number}");
        }
        var number=checked(head.Latest+1);
        var key=$"{DocumentsKey(project)}/{number}";
        foreach(var i in changed)
        {
            var prefix=key+"/"+DocumentKinds[i];
            Save(prefix,books[i].Select(c=>c.Path).ToArray());
            for(int j=0;j<books[i].Length;j++)db.Put(Key($"{prefix}/{j}"),DocumentEncoding.GetBytes(books[i][j].Body));
        }
        var kinds=changed.Select(i=>DocumentKinds[i]).ToArray();
        var change=new DocumentChange(number,Guid.NewGuid(),actor.Id,actor.Name,now,input.Reason!.Trim(),
            kinds[0],head.Current,kinds,"pending",null,[],Git:pin);
        Save(key,change);
        Save(DocumentsKey(project),head with {Latest=number});
        Log(project,actor.Id,"document.git",change.Id,$"proposal={number} commit={tree.Commit}");
        return Documents(project,actor);
    }
}
