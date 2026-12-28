record Proposal(string Title,string Body,string Acceptance,string Reason,Guid[] Issues,Guid[] Voters,
    int? Quorum,int? RequiredYes,Guid[] Vetoes,bool Conflict,int Revision);
record VoteInput(int Revision,string Choice,string Reason);
record Elector(Guid Id,string Name,Guid Term);
record Ballot(Guid Voter,string Choice,string Reason,DateTimeOffset At);
record Bill(Guid Id,int Revision,Guid Author,string AuthorName,DateTimeOffset Created,
    Proposal Text,Elector[] Electors,List<Ballot> Ballots,int CharterRevision=0);
record DecisionCount(string Status,string Basis,int Yes,int No,int Hold,int Objections,Guid[] Invalid);
record RequirementIds(List<Guid> Items);

sealed partial class Store
{
    static string TermKey(Guid project,Guid person)=>$"elector/{project}/{person}";
    void ResetElector(Guid project,Guid person)=>Save(TermKey(project,person),new GuidRef(Guid.NewGuid()));
    static string BillKey(Guid project,Guid id)=>$"requirement/{project}/{id}";
    static string ImpactKey(Guid project,Guid issue)=>$"impact/{project}/{issue}";
    RequirementIds RequirementIndex(string key)=>Load<RequirementIds>(key)??new([]);
    void AddRequirement(string key,Guid id)
    {
        var index=RequirementIndex(key);
        if(index.Items.Contains(id)) return;
        index.Items.Add(id);
        Save(key,index);
    }

    Elector? Eligible(Project p,Guid person)
    {
        if(!p.Members.TryGetValue(person,out var grant) || !grant.Allows("legislate")) return null;
        var user=Load<Human>("user/"+grant.Name);
        if(user==null || user.Id!=person || user.Digest.Length==0) return null;
        return new(person,grant.Name,Load<GuidRef>(TermKey(p.Id,person))?.Id??Guid.Empty);
    }

    Bill ReadBill(Guid project,Guid id,int? revision=null)
    {
        string key=BillKey(project,id);
        return Load<Bill>($"{key}/{revision??Count(key)}")??throw new Denied(404);
    }

    void RequireApprovedMandates(Project project,Guid issue)
    {
        // A draft must not remove the approval gate by dropping its own issue reference.
        foreach(var id in RequirementIndex(ImpactKey(project.Id,issue)).Items)
            if(Tally(project,ReadBill(project.Id,id)).Status!="approved") throw new Denied(409);
    }

    DecisionCount Tally(Project p,Bill bill)
    {
        var rules=bill.Text;
        var invalid=bill.Electors.Where(e=>Eligible(p,e.Id)!=e).Select(e=>e.Id).ToArray();
        var ballots=bill.Ballots.Where(b=>!invalid.Contains(b.Voter)).ToArray();
        int yes=ballots.Count(b=>b.Choice=="yes"), no=ballots.Count(b=>b.Choice=="no");
        int hold=ballots.Count(b=>b.Choice=="hold"), objections=ballots.Count(b=>b.Choice=="object");
        int remaining=rules.Voters.Length-invalid.Length-ballots.Length;
        DecisionCount Result(string status,string basis)=>new(status,basis,yes,no,hold,objections,invalid);
        if(Count(BillKey(p.Id,bill.Id))!=bill.Revision) return Result("superseded","改版済み");
        if(rules.Conflict || objections>0) return Result("pending","矛盾・異議の解消待ち");
        if(rules.Quorum==null || rules.RequiredYes==null) return Result("pending","議決規則の設定待ち");
        if(ballots.Length<rules.Quorum) return Result("pending","定足数未達");
        if(ballots.Any(b=>b.Choice=="no" && rules.Vetoes.Contains(b.Voter)))
            return Result("rejected","拒否権行使");
        if(yes==no) return Result("pending","賛否同数");
        if(rules.Vetoes.Except(ballots.Select(b=>b.Voter)).Any())
            return Result("pending","拒否権者の有効票待ち");
        if(yes>=rules.RequiredYes && yes>no+remaining) return Result("approved","承認条件を充足");
        if(remaining==0 && no>yes) return Result("rejected","反対多数");
        return Result("pending","必要賛成数または多数の確定待ち");
    }

    static string BillDigest(Guid project,Bill bill) =>
        Hash(System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(new {
            project,bill.Id,bill.Revision,bill.Author,bill.Created,bill.Text,bill.Electors
        }));

    object BillDetail(Project p,Bill bill)
    {
        var t=Tally(p,bill);
        var r=bill.Text;
        var digest=BillDigest(p.Id,bill);
        return new {bill.Id,bill.Revision,bill.CharterRevision,bill.Author,bill.AuthorName,bill.Created,
            contentDigest=digest,
            r.Title,r.Body,r.Acceptance,r.Reason,r.Issues,r.Voters,r.Quorum,r.RequiredYes,r.Vetoes,r.Conflict,
            t.Status,t.Basis,t.Yes,t.No,t.Hold,t.Objections,t.Invalid,
            electors=bill.Electors.Select(e=>new {e.Id,e.Name}),
            ballots=bill.Ballots.Select(b=>new {b.Voter,b.Choice,b.Reason,b.At,valid=!t.Invalid.Contains(b.Voter)})};
    }

    public object Bills(Guid project,Human actor,int page)
    {
        var p=Require(project,actor.Id,"legislate");
        var ids=RequirementIndex("requirements/"+project).Items;
        if(page<0 || page>ids.Count/20) throw new Denied(400);
        var items=ids.AsEnumerable().Reverse().Skip(page*20).Take(20).Select(id=>{
            var b=ReadBill(project,id);
            var t=Tally(p,b);
            return new {b.Id,b.Revision,b.Text.Title,t.Status,t.Basis};
        }).ToArray();
        var voters=p.Members.Keys.Select(id=>Eligible(p,id)).OfType<Elector>()
            .OrderBy(e=>e.Name).Select(e=>new {e.Id,e.Name}).ToArray();
        var charter=Charter(project);
        return new {items,voters,page,rules=new {charter.Revision,charter.Quorum,charter.RequiredYes,charter.SeparateAuthor},more=ids.Count>(page+1)*20};
    }

    public object Requirement(Guid project,Human actor,Guid id,int? revision)
    {
        var p=Require(project,actor.Id,"legislate");
        return BillDetail(p,ReadBill(project,id,revision));
    }

    static bool Filled(string? value,int max)=>!string.IsNullOrWhiteSpace(value) && value.Length<=max;

    public object Propose(Guid project,Human actor,Guid? existing,Proposal input)
    {
        var p=Require(project,actor.Id,"legislate");
        var prior=existing is Guid old?ReadBill(project,old):null;
        if(input.Revision!=(prior?.Revision??0)) throw new Denied(409);
        if(!Filled(input.Title,160) || !Filled(input.Body,8000) || !Filled(input.Acceptance,4000) ||
           !Filled(input.Reason,500) || input.Issues is not {Length:<=50} ||
           input.Voters is not {Length:>=2 and <=32} || input.Vetoes==null ||
           input.Quorum<2 || input.Quorum>input.Voters.Length ||
           input.RequiredYes<1 || input.RequiredYes>input.Voters.Length ||
           input.Vetoes.Except(input.Voters).Any() ||
           new[]{input.Issues,input.Voters,input.Vetoes}.Any(a=>a.Distinct().Count()!=a.Length))
            throw new Denied(400);
        var charter=Charter(project);
        if(charter.Revision>0 && (input.Quorum==null || input.Quorum<charter.Quorum ||
            input.RequiredYes==null || input.RequiredYes<charter.RequiredYes ||
            charter.SeparateAuthor && input.Voters.Contains(actor.Id)))throw new Denied(422);
        foreach(var issue in input.Issues) GetIssue(project,issue);
        var voters=input.Voters.Select(v=>Eligible(p,v)??throw new Denied(403)).ToArray();
        var id=existing??Guid.NewGuid();
        var bill=new Bill(id,checked(input.Revision+1),actor.Id,actor.Name,DateTimeOffset.UtcNow,input,voters,[],charter.Revision);
        var key=BillKey(project,id);
        if(existing==null)NumberDecision(project,id);
        Save(key,new IssueCount(bill.Revision));
        Save($"{key}/{bill.Revision}",bill);
        AddRequirement("requirements/"+project,id);
        foreach(var issue in input.Issues) AddRequirement(ImpactKey(project,issue),id);
        Log(project,actor.Id,prior==null?"requirement.propose":"requirement.amend",id,
            $"v{bill.Revision} voters={voters.Length} quorum={input.Quorum} required={input.RequiredYes}");
        TraceBill(project,bill);
        return BillDetail(p,bill);
    }

    public object CastVote(Guid project,Human actor,Guid id,VoteInput vote)
    {
        var p=Require(project,actor.Id,"legislate");
        var bill=ReadBill(project,id);
        if(vote.Revision!=bill.Revision || bill.Ballots.Any(b=>b.Voter==actor.Id)) throw new Denied(409);
        if(!bill.Electors.Any(e=>e.Id==actor.Id && e==Eligible(p,actor.Id))) throw new Denied(403);
        if(vote.Choice is not ("yes" or "no" or "hold" or "object") || !Filled(vote.Reason,500))
            throw new Denied(400);
        bill.Ballots.Add(new(actor.Id,vote.Choice,vote.Reason,DateTimeOffset.UtcNow));
        Save($"{BillKey(project,id)}/{bill.Revision}",bill);
        var result=Tally(p,bill);
        Log(project,actor.Id,"requirement.vote",id,$"v{bill.Revision} {vote.Choice} {result.Status}");
        TraceBill(project,bill);
        return BillDetail(p,bill);
    }
}

static partial class AccessApi
{
    static void MapLegislation(RouteGroupBuilder group)
    {
        group.MapGet("/{id:guid}/constitution/history",(HttpContext c,Guid id,int? before)=>Results.Ok(Db(c).CharterHistory(id,Actor(c),before)));
        group.MapGet("/{id:guid}/constitution",(HttpContext c,Guid id,int? revision)=>Results.Ok(Db(c).ReadCharter(id,Actor(c),revision)));
        group.MapPost("/{id:guid}/constitution/check",(HttpContext c,Guid id,CharterInput body)=>Results.Ok(Db(c).PreviewCharter(id,Actor(c),body)));
        group.MapPut("/{id:guid}/constitution",(HttpContext c,Guid id,CharterInput body)=>Results.Ok(Db(c).AmendCharter(id,Actor(c),body)));
        var r=group.MapGroup("/{id:guid}/requirements");
        r.MapGet("/",(HttpContext c,Guid id,int? page)=>Results.Ok(Db(c).Bills(id,Actor(c),page??0)));
        r.MapPost("/",(HttpContext c,Guid id,Proposal body)=>Results.Ok(Db(c).Propose(id,Actor(c),null,body)));
        r.MapGet("/{bill:guid}",(HttpContext c,Guid id,Guid bill,int? revision)=>
            Results.Ok(Db(c).Requirement(id,Actor(c),bill,revision)));
        r.MapPut("/{bill:guid}",(HttpContext c,Guid id,Guid bill,Proposal body)=>
            Results.Ok(Db(c).Propose(id,Actor(c),bill,body)));
        r.MapPost("/{bill:guid}/votes",(HttpContext c,Guid id,Guid bill,VoteInput body)=>
            Results.Ok(Db(c).CastVote(id,Actor(c),bill,body)));
    }
}
