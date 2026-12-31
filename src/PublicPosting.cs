using System.Text;
using System.Text.Json;

record PublicPost(Guid Issue,int Number,Guid Author,DateTimeOffset At,string Title,string Body);
record PublicReceipt(Guid Issue,string Fingerprint);
record PublicRate(DateTimeOffset[] Times);

sealed partial class Store
{
    public GuestBook PostingBook(Guid project)=>ActiveGuestBook(project)??throw new Denied(404);
    static Guid PostingAuthor(Guid project,Guid writer)=>
        new(Convert.FromHexString(Hash(Encoding.UTF8.GetBytes($"{project:N}/{writer:N}"))[..32]));
    static string PostingName(Guid author)=>"poster-"+author.ToString("N")[..16];
    public object PostingStatus(Guid project,GuestBook book,Guid? writer)
    {
        var author=writer.HasValue?PostingAuthor(project,writer.Value):Guid.Empty;
        if (writer != null && Load<Project>($"project/{project}") is {} p)
        {
            var triage=AcceptingTriage(p);
            var automaticTranslation=AutoTranslator(project).Agent!=null && !AiControl(project).Stopped;
            if (ActivePublicRule(p,AiPolicy(project),book))
                return new {signedIn=true,blocked=Blocked(project,author)!=null,name=PostingName(author),
                    book.Revision,automaticTriage=triage,automaticTranslation,publicAi=true};
            if (automaticTranslation)
                return new {signedIn=true,blocked=Blocked(project,author)!=null,name=PostingName(author),
                    book.Revision,automaticTriage=triage,automaticTranslation=true};
            if (triage)
                return new {signedIn=true,blocked=Blocked(project,author)!=null,name=PostingName(author),
                    book.Revision,automaticTriage=true};
        }
        return new {signedIn=writer!=null,blocked=writer!=null && Blocked(project,author)!=null,
            name=writer!=null?PostingName(author):null,book.Revision};
    }

    static string PublicRoot(Guid project)=>$"external/{project}";
    static string PostKey(Guid project,int number)=>$"{PublicRoot(project)}/post/{number}";
    PublicPost ExternalPost(Guid project,int number)=>Load<PublicPost>(PostKey(project,number))??throw new Denied(404);
    IEnumerable<PublicPost> ExternalPosts(Guid project)
    {
        var path=PublicRoot(project)+"/posts";
        var count=Count(path);
        for(int i=1;i<=count;i++)
            yield return ExternalPost(project,Count($"{path}/{i}"));
    }

    void PostingQuota(string key,int max,TimeSpan window,DateTimeOffset now)
    {
        var times=Load<PublicRate>(key)?.Times.Where(t=>t>now-window).ToArray()??[];
        if(times.Length>=max)throw new Denied(429);
        Save(key,new PublicRate([..times,now]));
    }

    public object CreatePublicIssue(Guid project,GuestBook book,Guid writer,PostingRequest request)
    {
        var author=PostingAuthor(project,writer);
        if(Poster(writer)==null || request.Name!=PostingName(author))throw new Denied(401);
        if(Blocked(project,author)!=null)throw new Denied(403);
        if(request.RequestId is not Guid id || id==Guid.Empty || request.Title?.Trim() is not {Length:>0 and <=160} title ||
           request.Body?.Trim() is not {Length:>0 and <=4000} body || title.Any(char.IsControl) ||
           body.Any(c=>char.IsControl(c) && c is not ('\n' or '\r' or '\t')))throw new Denied(400);
        CheckGuestText(title);
        CheckGuestText(body);
        var root=PublicRoot(project);
        var receipt=$"{root}/receipt/{author}/{id}";
        var digest=Hash(JsonSerializer.SerializeToUtf8Bytes(new {title,body}));
        if(Load<PublicReceipt>(receipt) is {} sent)
        {
            if(sent.Fingerprint!=digest || book.Items.GetValueOrDefault(sent.Issue)?.Ticket is not {} ticket)throw new Denied(409);
            return new {ticket.Number};
        }
        if(request.Revision!=book.Revision)throw new Denied(409);
        var now=DateTimeOffset.UtcNow;
        PostingQuota($"{root}/match/{author}/{digest}",1,TimeSpan.FromMinutes(10),now);
        PostingQuota($"{root}/rate/{author}",5,TimeSpan.FromMinutes(10),now);
        PostingQuota($"{root}/rate",30,TimeSpan.FromMinutes(5),now);
        var p=Load<Project>($"project/{project}")??throw new Denied(404);
        if (!request.TriageNotice && AcceptingTriage(p) ||
            !request.TranslationNotice && AutoTranslator(project).Agent!=null && !AiControl(project).Stopped ||
            !request.PublicAiNotice && ActivePublicRule(p,AiPolicy(project),book)) throw new Denied(409);
        var item=new Issue(Guid.NewGuid(),checked(Count($"count/{project}")+1),author,PostingName(author),now,1,
            new IssueFields(title,"task",Body:body));
        PersistIssue(p,null,null,item,"edit");
        int number=checked(book.Last+1);
        var published=new GuestTicket(number,item.Fields.Type,item.State,title,body,[new(now,"created")]);
        book.Items[item.Id]=new(number,published,true,[],null);
        SaveGuestChange(p,book with {Last=number},null,item.Id,"guest.external");
        var index=root+"/posts";
        var position=checked(Count(index)+1);
        Save(index,new IssueCount(position));
        Save($"{index}/{position}",new IssueCount(item.Number));
        Save(PostKey(project,item.Number),new PublicPost(item.Id,item.Number,author,now,title,body));
        Save(receipt,new PublicReceipt(item.Id,digest));
        BumpModeration(project);
        return new {number};
    }
}
