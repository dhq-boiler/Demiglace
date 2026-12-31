using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record ModerationEdit(int Revision,string Action,string Reason,string? Key=null,int? Number=null,DateTimeOffset? Until=null);
record ModerationEvent(DateTimeOffset At,string Actor,string Action,string Target,string Reason,DateTimeOffset? Until);
record Moderator(Guid Term,Guid Seat);
record Ban(Guid Id,DateTimeOffset? Until,bool Active);
record ModerationCandidate(string Key,string Name,Guid Owner,bool Granted);

static partial class AccessApi
{
    static void MapModeration(RouteGroupBuilder group)
    {
        var routes=group.MapGroup("/{id:guid}/moderation");
        routes.MapGet("/",(HttpContext c,Guid id)=>Results.Ok(Db(c).Moderate(id,Actor(c))));
        routes.MapPost("/",(HttpContext c,Guid id,ModerationEdit edit)=>Results.Ok(Db(c).Moderate(id,Actor(c),edit)));
    }
}

sealed partial class Store
{
    static string ModeratorKey(Guid owner,string? agent=null)=>agent==null?$"member:{owner:N}":$"ai:{owner:N}:{agent}";
    static string ModPath(Guid project,string key)=>$"{PublicRoot(project)}/moderator/{key}";
    string BanPath(Guid project,Guid author)=>$"{PublicRoot(project)}/ban/{author}";
    Ban? Blocked(Guid project,Guid author)=>Load<Ban>(BanPath(project,author)) is {Active:true} ban &&
        (ban.Until==null || ban.Until>DateTimeOffset.UtcNow)?ban:null;
    int ModerationVersion(Guid project)=>Count($"{PublicRoot(project)}/revision");
    void BumpModeration(Guid project)=>Save($"{PublicRoot(project)}/revision",new IssueCount(checked(ModerationVersion(project)+1)));

    Guid? ModeratorTerm(Project p,Guid owner,string? agent=null)
    {
        if(!IsGuestProject(p.Id) || !DocumentReviewer(p,owner,"read") ||
           agent!=null && (!CanOwnAgent(p,owner) || !Agents(p.Id).Items.Contains(new(owner,agent))))return null;
        var role=Load<Moderator>(ModPath(p.Id,ModeratorKey(owner,agent)));
        return role!=null && role.Term!=Guid.Empty && role.Seat==Load<LimitedReference>(LimitedReadKey(p.Id,owner))?.Id
            ?role.Term:null;
    }

    void RetireModerator(Guid project,IssueAgent agent)
    {
        var key=ModPath(project,ModeratorKey(agent.Owner,agent.Name));
        if(!IsGuestProject(project) || Load<Moderator>(key)==null)return;
        Save(key,new Moderator(Guid.Empty,Guid.Empty));
        BumpModeration(project);
    }

    bool CanModerate(Project p,Guid actor)=>p.Members[actor].Allows("manage") || ModeratorTerm(p,actor)!=null;

    IEnumerable<ModerationCandidate> ModeratorCandidates(Project p)
    {
        foreach(var (id,g) in p.Members)
            if(!g.Allows("manage") && DocumentReviewer(p,id,"read"))
                yield return new(ModeratorKey(id),g.Caption(),id,ModeratorTerm(p,id)!=null);
        foreach(var a in Agents(p.Id).Items)
            if(CanOwnAgent(p,a.Owner))
                yield return new(ModeratorKey(a.Owner,a.Name),$"AI · {a.Name} ({p.Members[a.Owner].Caption()})",
                    a.Owner,ModeratorTerm(p,a.Owner,a.Name)!=null);
    }

    public object Moderate(Guid project,Human actor,ModerationEdit? edit=null,ClientKey? client=null)
    {
        var p=LimitedProject(project,actor);
        bool manager=client==null && p.Members[actor.Id].Allows("manage");
        if(client!=null)
        {
            if(client.Project!=project || client.AgentName==null || client.ModerationTerm==null ||
               client.ModerationTerm!=ModeratorTerm(p,actor.Id,client.AgentName))throw new Denied(403);
        }
        else if(!CanModerate(p,actor.Id))throw new Denied(403);
        var book=GuestAt(project);
        var audit=PublicRoot(project)+"/history";
        if(edit!=null)
        {
            if(edit.Revision!=ModerationVersion(project))throw new Denied(409);
            if(edit.Reason?.Trim() is not {Length:>0 and <=300} reason ||
                edit.Until!=null && (edit.Action!="ban" || edit.Until<=DateTimeOffset.UtcNow))throw new Denied(400);
            CheckPostText(reason);
            string target;
            Guid link;
            if(edit.Action is "grant" or "revoke")
            {
                if(!manager)throw new Denied(403);
                var candidate=ModeratorCandidates(p).SingleOrDefault(x=>x.Key==edit.Key)??throw new Denied(422);
                if(edit.Number!=null || candidate.Granted==(edit.Action=="grant"))throw new Denied(409);
                link=candidate.Owner;
                target=candidate.Name;
                var seatKey=LimitedReadKey(project,link);
                var seat=Load<LimitedReference>(seatKey)??new LimitedReference(Guid.NewGuid());
                Save(seatKey,seat);
                Save(ModPath(project,candidate.Key),new Moderator(edit.Action=="grant"?Guid.NewGuid():Guid.Empty,seat.Id));
            }
            else
            {
                if(edit.Number is not int number || edit.Key!=null)throw new Denied(400);
                var post=ExternalPost(project,number);
                if(client!=null && DeniesAi(project,post.Issue))throw new Denied(403);
                link=post.Issue;
                target=PostingName(post.Author)+" #"+number;
                if(edit.Action=="hide")
                {
                    if(!manager)throw new Denied(403);
                    if(book?.Items.GetValueOrDefault(link)?.Ticket==null || HasPublishedChild(project,book,link))throw new Denied(409);
                    book.Items[link]=new(book.Items[link].Number,null,false,[],null);
                    SaveGuestChange(p,book,actor.Id,link,"guest.restrict");
                }
                else if(edit.Action is "ban" or "unban")
                {
                    var active=Blocked(project,post.Author);
                    if((active!=null)==(edit.Action=="ban"))throw new Denied(409);
                    var next=new Ban(active?.Id??Guid.NewGuid(),edit.Until,edit.Action=="ban");
                    Save(BanPath(project,post.Author),next);
                }
                else throw new Denied(400);
            }
            var by=client==null?actor.Name:"AI · "+client.AgentName+" ("+actor.Name+")";
            var count=checked(Count(audit)+1);
            Save($"{audit}/{count}",new ModerationEvent(DateTimeOffset.UtcNow,by,edit.Action,target,reason,edit.Until));
            Save(audit,new IssueCount(count));
            BumpModeration(project);
            Log(project,actor.Id,"external."+edit.Action,link,$"entry={count} agent={client?.AgentName}");
        }
        var revision=ModerationVersion(project);
        // The moderation scope alone never transfers issue text, account names or audit reasons to a model.
        if(client!=null)return new {revision,posts=ExternalPosts(project).Where(post=>!DeniesAi(project,post.Issue)).Select(post=>new {
            post.Number,poster=PostingName(post.Author),blocked=Blocked(project,post.Author)!=null
        }).ToArray()};
        return new {revision,manage=manager,candidates=manager?ModeratorCandidates(p).ToArray():[],
            posts=ExternalPosts(project).Select(post=>{
                var ban=Blocked(project,post.Author);
                return new {post.Number,post.Title,poster=PostingName(post.Author),blocked=ban!=null,until=ban?.Until,
                    hidden=book?.Items.GetValueOrDefault(post.Issue)?.Ticket==null};
            }).ToArray(),history=Enumerable.Range(1,Count(audit)).Select(i=>Load<ModerationEvent>($"{audit}/{i}")).ToArray()};
    }

    bool HasPublishedChild(Guid project,GuestBook book,Guid issue)=>book.Items.Any(row=>row.Value.Ticket!=null &&
        GetIssue(project,row.Key).Fields.Parent==issue);
}
