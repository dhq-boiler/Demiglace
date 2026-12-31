using System.Text.Json;
using System.Text.Json.Serialization;

record OpsChapter(string Kind,string Path,string Service,string Environment,string Title,string[] Versions,string Body);
record OpsManualVersion(int Revision,string Branch,string Commit,string Digest,DateTimeOffset FetchedAt,
    DateTimeOffset At,DocumentApproval[] Approvals,int Size);
record OpsManualVote(string Digest,DocumentApproval[] Approvals);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record ManualConsent(int Revision,string Digest,string Role);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record ManualUse(int Revision,int Edition,string Path,string Commit,Guid RequestId);
record ManualCitation(int Step,int Edition,string Path,string Title,string Commit,DateTimeOffset At,string By);

sealed partial class Store
{
    static readonly string[] ManualKinds=["design","routine","incident","maintenance","infrastructure","recovery"];
    static string ManualKey(Guid p)=>OpsRoot(p)+"/manuals";
    static string ManualEditionKey(Guid p,int edition)=>ManualKey(p)+"/"+edition;
    static string CitationKey(Guid p,int n)=>IncidentKey(p,n)+"/citations";
    static bool ManualScope(OpsChapter c,OperationsIncident item)=>item.Service==c.Service && item.Environment==c.Environment;
    static bool CanCompareManuals(Grant grant)=>grant.Allows("write") || grant.Allows("manage") ||
        grant.Allows("pm") || grant.Allows("po") || grant.Allows("approve");

    static OpsChapter Chapter(string path,string kind,string service,string environment,string body)
    {
        var lines=body.Split('\n');
        var title=lines.FirstOrDefault(x=>x.StartsWith("# "))?[2..].Trim();
        var range=lines.Take(12).Select(x=>x.Trim()).Where(x=>x.StartsWith("Versions:",StringComparison.OrdinalIgnoreCase)
            || x.StartsWith("対象版:",StringComparison.Ordinal)).ToArray();
        var versions=range.Length==1?range[0].Split(':',2)[1].Split(',',StringSplitOptions.TrimEntries):[];
        if(versions.Length>20 || versions.Any(x=>!RefToken(x)))versions=[];
        return new(kind,path,service,environment,string.IsNullOrEmpty(title)?path:title[..Math.Min(title.Length,150)],versions,body);
    }

    static OpsChapter[] ManualChapters(GitFeed feed,GitTree tree)
    {
        var items=new List<OpsChapter>();
        foreach(var f in tree.Files)
        {
            var root=feed.Roots[Array.IndexOf(ManualKinds,f.Kind)];
            if(!f.Path.StartsWith(root+"/",StringComparison.Ordinal))throw new Denied(422);
            var parts=f.Path[(root.Length+1)..].Split('/');
            if(parts.Length<3 || !GitText(parts[0],90) || !GitText(parts[1],60) ||
                parts[0].Trim()!=parts[0] || parts[1].Trim()!=parts[1])throw new Denied(422);
            CheckPostText(f.Body);
            CheckGuestText(f.Path);
            UntrustedText.RequireSafe(f.Path,f.Body);
            items.Add(Chapter(f.Path,f.Kind,parts[0],parts[1],f.Body));
        }
        return items.OrderBy(x=>x.Path,StringComparer.Ordinal).ToArray();
    }

    static string ManualDigest(GitFeed feed)=>Hash(JsonSerializer.SerializeToUtf8Bytes(new {
        feed.Project,feed.Repository,feed.Roots,target=feed.Trees[0]
    }));

    DocumentApproval[] ManualVotes(Project project,string? digest)
    {
        var prior=Load<OpsManualVote>(ManualKey(project.Id)+"/confirm");
        return prior!=null && digest==prior.Digest?prior.Approvals.Where(a=>LiveApproval(project,a)).ToArray():[];
    }

    OpsChapter[] StoredChapters(Guid p,OpsManualVersion version)
    {
        var dir=ManualEditionKey(p,version.Revision);
        return Enumerable.Range(0,version.Size).Select(i=>{
            var k=dir+"/"+i;
            var item=Load<OpsChapter>(k)??throw new Denied(503);
            var body=DocumentEncoding.GetString(db.Get(Key(k+"/body"))??throw new Denied(503));
            return item with {Body=body};
        }).ToArray();
    }

    public object ConfirmManuals(Guid p,Human actor,ManualConsent input)
    {
        var project=Require(p,actor.Id,"read");
        if(!DocumentRoles.Contains(input.Role) || !DocumentReviewer(project,actor.Id,input.Role))throw new Denied(403);
        var k=ManualKey(p);
        var feed=ReadGit(p,true);
        var current=Load<OpsManualVersion>(k);
        if(feed==null || !Fresh(feed) || input.Revision!=(current?.Revision??0) || input.Digest!=ManualDigest(feed)
            || input.Digest==current?.Digest)throw new Denied(409);
        var tree=feed.Trees[0];
        var chapters=ManualChapters(feed,tree);
        var votes=ManualVotes(project,input.Digest);
        var term=TermFor(p,actor.Id,input.Role);
        if(term==Guid.Empty || votes.Any(a=>a.Role==input.Role))throw new Denied(409);
        var now=DateTimeOffset.UtcNow;
        votes=[..votes,new(input.Role,actor.Id,actor.Name,term,now)];
        Save(k+"/confirm",new OpsManualVote(input.Digest,votes));
        Log(p,actor.Id,"operations.manual."+input.Role,p,tree.Commit);
        if(DocumentRoles.All(r=>votes.Any(a=>a.Role==r)))
        {
            var version=new OpsManualVersion(checked(input.Revision+1),tree.Branch,tree.Commit,input.Digest,
                feed.FetchedAt,now,votes,chapters.Length);
            var dir=ManualEditionKey(p,version.Revision);
            for(int i=0;i<chapters.Length;i++)
            {
                Save(dir+"/"+i,chapters[i] with {Body=""});
                db.Put(Key(dir+"/"+i+"/body"),DocumentEncoding.GetBytes(chapters[i].Body));
            }
            Save(dir,version);
            Save(k,version);
            Log(p,actor.Id,"operations.manual.accepted",p,tree.Commit);
        }
        return new {accepted=votes.Length==2};
    }

    public object ReadManuals(Guid p,Human actor,int? number)
    {
        var project=Require(p,actor.Id,"read");
        var g=project.Members[actor.Id];
        var item=number is int n?IncidentAt(p,n):null;
        var source=Load<OpsManualVersion>(ManualKey(p));
        bool Show(OpsChapter x)=>item==null || ManualScope(x,item);
        var approved=source==null?[]:StoredChapters(p,source).Where(Show).ToArray();
        var feed=ReadGit(p,true);
        var live=Fresh(feed);
        var digest=live?ManualDigest(feed!):null;
        object? Candidate(GitTree tree,bool target)
        {
            var chapters=ManualChapters(feed!,tree);
            var votes=target?ManualVotes(project,digest):[];
            return new {tree.Branch,tree.Commit,feed!.FetchedAt,chapters,digest=target?digest:null,
                confirmed=votes.Select(v=>v.Role).ToArray(),
                roles=target?DocumentRoles.Where(r=>g.Allows(r) && !votes.Any(a=>a.Role==r)).ToArray():[]};
        }
        object? target=null,proposal=null;
        var invalid=false;
        if(live && CanCompareManuals(g) && item==null)
        {
            try
            {
                if(digest!=source?.Digest)target=Candidate(feed!.Trees[0],true);
                if(feed!.Trees.Length==2)proposal=Candidate(feed.Trees[1],false);
            }
            catch(Denied){invalid=true;}
        }
        var citations=item==null?[]:Citations(p,item.Number);
        var stopped=AiControl(p).Stopped;
        return new {live,invalid,source,approved,target,proposal,stopped,
            fetchedAt=digest==source?.Digest?feed?.FetchedAt:null,changed=live && digest!=source?.Digest,
            citations,canRecord=item!=null && MayRespond(g,actor.Id,item),revision=item?.Revision,
            impact=!stopped && item==null?ManualImpacts(p,approved):null,
            guidance=stopped || item==null?null:RecoveryAdvice(item,approved)};
    }

    ManualCitation[] Citations(Guid p,int number)
    {
        var k=CitationKey(p,number);
        return Enumerable.Range(1,Count(k)).Select(i=>Load<ManualCitation>(k+"/"+i)??throw new Denied(503)).ToArray();
    }

    public object CiteManual(Guid p,Human actor,int number,ManualUse input)
    {
        var project=Require(p,actor.Id,"write");
        var item=IncidentAt(p,number);
        if(!MayRespond(project.Members[actor.Id],actor.Id,item))throw new Denied(403);
        if(input.RequestId==Guid.Empty)throw new Denied(400);
        var k=CitationKey(p,number);
        var receipt=k+"/"+actor.Id+"/"+input.RequestId;
        if(Load<ManualUse>(receipt) is {} used)
        {
            if(used!=input)throw new Denied(409);
            return new {repeated=true};
        }
        var current=Load<OpsManualVersion>(ManualKey(p))??throw new Denied(409);
        if(current.Revision!=input.Edition || current.Commit!=input.Commit || input.Revision!=item.Revision)throw new Denied(409);
        var chapter=StoredChapters(p,current).SingleOrDefault(x=>x.Path==input.Path && ManualScope(x,item))??throw new Denied(404);
        var now=DateTimeOffset.UtcNow;
        item=item with {Revision=checked(item.Revision+1),At=now};
        var citation=new ManualCitation(item.Revision,input.Edition,input.Path,chapter.Title,current.Commit,now,actor.Name);
        var next=checked(Count(k)+1);
        Save(k+"/"+next,citation);
        Save(k,new IssueCount(next));
        Save(receipt,input);
        SaveIncident(p,item,actor,"manual",chapter.Path+" @ "+current.Commit,null);
        return new {repeated=false};
    }

    public object ReadManualAt(Guid p,Human actor,int number,int step)
    {
        Require(p,actor.Id,"read");
        var item=IncidentAt(p,number);
        var citation=Citations(p,number).SingleOrDefault(x=>x.Step==step)??throw new Denied(404);
        var source=Load<OpsManualVersion>(ManualEditionKey(p,citation.Edition))??throw new Denied(503);
        if(source.Commit!=citation.Commit)throw new Denied(503);
        var chapter=StoredChapters(p,source).SingleOrDefault(x=>x.Path==citation.Path && ManualScope(x,item))??throw new Denied(503);
        return new {source,chapter,citation};
    }
}
