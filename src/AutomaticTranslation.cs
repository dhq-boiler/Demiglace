using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

record TranslationRegistration(int Revision=0,IssueAgent? Agent=null,string? Language=null,
    Guid Term=default,Guid PublicOwner=default,Guid PublicTerm=default,string? Digest=null,int After=0);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record TranslationRegistrationEdit(string Action,[property:JsonRequired] int Revision,
    int? Book=null,IssueAgent? Agent=null,bool Consent=false);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record TranslationWork(string Action,Guid Request=default,string[]? Translations=null,string? Reason=null);
record TimedTranslation(Guid Request,Guid Issue,int Number,string Stamp,int Control,
    DateTimeOffset Published,string State,DateTimeOffset Updated)
{
    [JsonIgnore] public bool Pending=>State is "queued" or "running";
    [JsonIgnore] public DateTimeOffset Until=>Published.AddMinutes(5);
}
record TranslationSchedule(int Seen,TimedTranslation[] Jobs,int Overflow=0);

static partial class AccessApi
{
    sealed class AutoTranslationEndpoint {}
    static void MapAutoTranslation(RouteGroupBuilder group,RouteGroupBuilder guest)
    {
        const string path="/locales/{language}/automatic";
        guest.MapGet(path,(HttpContext c,Guid id,string language)=>
            Results.Ok(Db(c).ReadAutoTranslation(id,Actor(c),language)));
        guest.MapPost(path,(HttpContext c,Guid id,string language,TranslationRegistrationEdit input)=>
            Results.Ok(Db(c).ConfigureAutoTranslation(id,Actor(c),language,input)));
        group.MapPost("/{id:guid}/translation-runner",(HttpContext c,Guid id,TranslationWork input)=>
            Results.Ok(Db(c).RunAutoTranslation(id,input))).WithMetadata(new AutoTranslationEndpoint());
    }
}

sealed partial class Store
{
    const int MaxTimedTranslations=500;
    static string AutoLocaleRoot(Guid id)=>$"public-translation/{id}";
    TranslationRegistration AutoTranslator(Guid id)=>Load<TranslationRegistration>(AutoLocaleRoot(id))??new();
    TranslationSchedule Schedule(Guid id)=>ReadGuest<TranslationSchedule>(AutoLocaleRoot(id)+"/queue")??new(0,[]);
    void SaveSchedule(Guid id,TranslationSchedule queue)
    {
        // Only terminal summaries can age out. The public number watermark also covers removed and expired rows.
        var kept=queue.Jobs.Where(j=>j.Pending).Concat(queue.Jobs.Where(j=>!j.Pending).TakeLast(100))
            .OrderBy(j=>j.Number).ToArray();
        WriteGuest(AutoLocaleRoot(id)+"/queue",queue with {Jobs=kept});
    }

    bool CurrentTranslator(Project p,TranslationRegistration grant,GuestBook? book)=>
        grant.Agent is {} agent && grant.Digest!=null && grant.Language!=null &&
        PublicLanguages.Contains(grant.Language) && Translator(p)==agent &&
        DocumentReviewer(p,agent.Owner,"manage") && IsGuestOwner(p,agent.Owner) &&
        TermFor(p.Id,agent.Owner,"access-owner")==grant.Term &&
        GuestLive(p,book) && book!.Owner==grant.PublicOwner && book.Term==grant.PublicTerm;

    public object ReadAutoTranslation(Guid id,Human actor,string language)
    {
        LocalePath(id,language);
        return AutoTranslationStatus(DocumentPublisher(id,actor),actor.Id,language,ActiveGuestBook(id));
    }

    object AutoTranslationStatus(Project p,Guid viewer,string language,GuestBook? book)
    {
        var id=p.Id;
        var grant=AutoTranslator(id);
        bool registered=grant.Agent!=null && grant.Language==language;
        bool enabled=registered && CurrentTranslator(p,grant,book);
        var queue=registered?Schedule(id):new TranslationSchedule(0,[]);
        var pulse=Load<RunnerHeartbeat>(AutoLocaleRoot(id)+"/pulse");
        var control=AiControl(id);
        var now=DateTimeOffset.UtcNow;
        var jobs=queue.Jobs.Select(j=>new {
            key=TicketKey(j.Number),j.Published,j.Until,j.Updated,
            state=!j.Pending?j.State:!enabled?"revoked":control.Stopped||DeniesAi(id,j.Issue)||control.Revision!=j.Control?"stopped":
                now>=j.Until?"expired":j.State
        }).ToArray();
        return new {
            grant.Revision,registered,enabled,agent=registered?grant.Agent?.Name:null,grant.After,
            canEnroll=book!=null && grant.Agent==null && IsGuestOwner(p,viewer) && Translator(p)?.Owner==viewer,
            control.Stopped,online=enabled && pulse?.At>=now.AddSeconds(-90),queue.Overflow,
            pending=jobs.Count(x=>x.state is "queued" or "running"),jobs
        };
    }

    public object ConfigureAutoTranslation(Guid id,Human actor,string language,TranslationRegistrationEdit edit)
    {
        LocalePath(id,language);
        var p=DocumentPublisher(id,actor);
        var prior=AutoTranslator(id);
        if(prior.Revision!=edit.Revision)throw new Denied(409);
        if(edit.Action=="disable")
        {
            if(prior.Agent==null || prior.Language!=language)throw new Denied(409);
            RetireAutoTranslator(id,actor.Id);
            return ReadAutoTranslation(id,actor,language);
        }
        if(edit.Action!="enroll" || !edit.Consent || edit.Agent==null)throw new Denied(400);
        if(edit.Agent.Owner!=actor.Id || !IsGuestOwner(p,actor.Id) || edit.Agent!=Translator(p))throw new Denied(403);
        var book=ActiveGuestBook(id)??throw new Denied(409);
        if(edit.Book!=book.Revision || prior.Agent!=null || AiControl(id).Stopped)throw new Denied(409);
        var token="dl1."+Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
        var grant=new TranslationRegistration(checked(prior.Revision+1),edit.Agent,language,
            TermFor(id,actor.Id,"access-owner"),book.Owner,book.Term,Hash(Encoding.ASCII.GetBytes(token)),book.Last);
        if(!CurrentTranslator(p,grant,book))throw new Denied(403);
        Save(AutoLocaleRoot(id),grant);
        SaveSchedule(id,new(book.Last,[]));
        Save(AutoLocaleRoot(id)+"/pulse",new RunnerHeartbeat(DateTimeOffset.UnixEpoch));
        Log(id,actor.Id,"locale.auto.enable",id,$"v{grant.Revision} {language} {edit.Agent.Name} after={book.Last} Codex 300s");
        return new {grant.Revision,grant.After,token};
    }

    void RetireAutoTranslator(Guid id,Guid? actor,Guid? owner=null,string? agent=null)
    {
        var prior=AutoTranslator(id);
        if(prior.Agent==null || owner!=null&&prior.Agent.Owner!=owner || agent!=null&&prior.Agent.Name!=agent)return;
        Save(AutoLocaleRoot(id),new TranslationRegistration(checked(prior.Revision+1)));
        SaveSchedule(id,new(0,[]));
        Log(id,actor,"locale.auto.disable",id,$"v{prior.Revision} {prior.Language} {prior.Agent.Name}");
    }

    public void AuthenticateAutoTranslator(HttpContext c)
    {
        var value=c.Request.Headers.Authorization.ToString();
        if(c.Request.Headers.ContainsKey("Origin") || !Guid.TryParse(c.Request.RouteValues["id"]?.ToString(),out var id) ||
            value.Length!=75 || !value.StartsWith("Bearer dl1.",StringComparison.Ordinal) ||
            AutoTranslator(id).Digest is not {} digest ||
            !CryptographicOperations.FixedTimeEquals(Convert.FromHexString(digest),SHA256.HashData(Encoding.ASCII.GetBytes(value[7..]))))
            throw new Denied(401);
    }

    static string[] PublicTicketParts(GuestTicket ticket)=>string.IsNullOrWhiteSpace(ticket.Body)
        ?[ticket.Title]:[ticket.Title,ticket.Body];

    static bool SafeAutomaticText(string[] parts)
    {
        try
        {
            foreach(var text in parts)
            {
                CheckGuestText(text);
                var normalized=text.Normalize(NormalizationForm.FormKC);
                if(TriagePrivate.IsMatch(normalized) || ActiveTranslationText.IsMatch(normalized))return false;
            }
            return !TranslationBlocked(parts) && !UntrustedText.Unsafe(string.Join("\n",parts));
        }
        catch(Denied e) when(e.Status==422){return false;}
        catch(ArgumentException){return false;}
    }

    static bool SamePublicTicket(GuestBook book,TimedTranslation job)=>
        book.Items.GetValueOrDefault(job.Issue)?.Ticket is {} t && t.Number==job.Number && TicketStamp(t)==job.Stamp;

    void TranslationEvent(Guid id,TimedTranslation job,Guid? actor=null)=>
        Log(id,actor,"locale.auto."+job.State,job.Issue,$"{TicketKey(job.Number)} {job.Request}");

    void TrackNewPublicTickets(Guid id,GuestBook book,bool live)
    {
        var grant=AutoTranslator(id);
        if(grant.Agent==null)return;
        if(!live || book.Owner!=grant.PublicOwner || book.Term!=grant.PublicTerm)
        {
            RetireAutoTranslator(id,null);
            return;
        }
        var queue=Schedule(id);
        var now=DateTimeOffset.UtcNow;
        var control=AiControl(id);
        var changed=false;
        for(int i=0;i<queue.Jobs.Length;i++)
        {
            var row=queue.Jobs[i];
            if(!row.Pending)continue;
            var state=!SamePublicTicket(book,row)?"changed":control.Stopped||DeniesAi(id,row.Issue)||row.Control!=control.Revision?"stopped":
                now>=row.Until?"expired":null;
            if(state==null)continue;
            queue.Jobs[i]=row with {State=state,Updated=now};
            TranslationEvent(id,queue.Jobs[i]);
            changed=true;
        }
        if(book.Last<=queue.Seen)
        {
            if(changed)SaveSchedule(id,queue);
            return;
        }
        // Internal issue numbers, timestamps and the visibility of old tickets can all change independently.
        var jobs=queue.Jobs.ToList();
        int room=MaxTimedTranslations-jobs.Count(j=>j.Pending),overflow=queue.Overflow;
        var project=Load<Project>($"project/{id}")??throw new Denied(404);
        bool enabled=CurrentTranslator(project,grant,book);
        foreach(var (issue,record) in book.Items.Where(x=>x.Value.Number>queue.Seen).OrderBy(x=>x.Value.Number))
        {
            if(record.Ticket is not {} ticket)continue;
            var state=!enabled?"revoked":control.Stopped||DeniesAi(id,issue)?"stopped":!SafeAutomaticText(PublicTicketParts(ticket))?"unsafe":
                room==0?"full":"queued";
            if(state=="queued")room--;
            if(state=="full")overflow++;
            var job=new TimedTranslation(Guid.NewGuid(),issue,ticket.Number,TicketStamp(ticket),control.Revision,now,state,now);
            jobs.Add(job);
            TranslationEvent(id,job);
        }
        SaveSchedule(id,new(book.Last,jobs.ToArray(),overflow));
    }

    void PreferManualTranslation(Guid id,string language,string[] keys,Guid? actor)
    {
        if(AutoTranslator(id).Language!=language)return;
        var queue=Schedule(id);
        bool changed=false;
        for(int i=0;i<queue.Jobs.Length;i++)
        {
            var job=queue.Jobs[i];
            if(!job.Pending || !keys.Contains(TicketKey(job.Number)))continue;
            queue.Jobs[i]=job with {State=actor==null?"reviewed":"manual",Updated=DateTimeOffset.UtcNow};
            TranslationEvent(id,queue.Jobs[i],actor);
            changed=true;
        }
        if(changed)SaveSchedule(id,queue);
    }

    static readonly Regex TranslationLiterals=new(
        @"`[^`\n]+`|[A-Z]{1,12}-[0-9]+|#?[0-9]+(?:[.,:/-][0-9]+)*|(?m:^[ \t]*(?:#{1,6} |[-*+] \[[ xX]\]|[-*+] |`{3,}|\|))",
        RegexOptions.CultureInvariant|RegexOptions.NonBacktracking);
    static readonly Regex ActiveTranslationText=new(
        @"(?:</?[a-zA-Z]|!\[|\]\s*[(\[]|(?m:^\s*\[[^\]\n]+\]:)|(?:javascript|data|vbscript)\s*:|[a-z][a-z0-9-]*\.[a-z]{2,}/|@[a-z0-9_])",
        RegexOptions.IgnoreCase|RegexOptions.CultureInvariant|RegexOptions.NonBacktracking);

    static bool SafeAutomaticAnswer(string[] source,string[]? answer) =>
        answer!=null && answer.Length==source.Length && !answer.Any(string.IsNullOrWhiteSpace) &&
        !answer.Any(s=>s.Length>32000) && SafeAutomaticText(answer) && TranslationShape(source,answer,true);

    static bool TranslationLineLiterals(string original,string result)
    {
        static IEnumerable<string> Literals(string s)=>TranslationLiterals.Matches(s).Select(x=>x.Value.Trim());
        return Literals(original).SequenceEqual(Literals(result));
    }

    static bool TranslationShape(string[] source,string[] answer,bool singleLineTitle)
    {
        if(answer.Length==0 || answer.Length!=source.Length || answer.Any(string.IsNullOrWhiteSpace) ||
            singleLineTitle && (answer[0].Length>640 || answer[0].IndexOfAny(['\r','\n'])>=0))return false;
        for(int i=0;i<source.Length;i++)
        {
            var result=answer[i].ReplaceLineEndings("\n");
            var original=source[i].ReplaceLineEndings("\n");
            if(result.Length>Math.Max(160,original.Length*8) || result.Length*4<original.Length)return false;
            var prose=Regex.Replace(result,@"`[^`\n]+`","");
            if(prose.Any(c=>c is >= '\u3041' and <= '\u309f' or >= '\u30a1' and <= '\u30fa'
                or >= '\u3400' and <= '\u9fff') ||
                original.Any(char.IsLetter) && !result.Any(char.IsAsciiLetter))return false;
            if(!TranslationLineLiterals(original,result))return false;
        }
        return true;
    }

    public object RunAutoTranslation(Guid id,TranslationWork command)
    {
        if(command.Action is not ("claim" or "check" or "answer") ||
            (command.Action=="claim")!=(command.Request==Guid.Empty) ||
            command.Action!="answer"&&(command.Translations!=null||command.Reason!=null) ||
            command.Action=="answer"&&((command.Translations==null)==(command.Reason==null) ||
                command.Reason is not (null or "failed" or "uncertain" or "interrupted" or "expired")))
            throw new Denied(400);
        var grant=AutoTranslator(id);
        var p=Load<Project>($"project/{id}")??throw new Denied(404);
        var header=Load<GuestHeader>(GuestRoot(id));
        if(header?.Stamp==null || !CurrentTranslator(p,grant,header.Access))throw new Denied(403);
        var now=DateTimeOffset.UtcNow;
        var pulse=AutoLocaleRoot(id)+"/pulse";
        if(Load<RunnerHeartbeat>(pulse) is not {} last || now-last.At>TimeSpan.FromSeconds(30))
            Save(pulse,new RunnerHeartbeat(now));
        var control=AiControl(id);
        var queue=Schedule(id);
        var jobs=queue.Jobs;
        bool claim=command.Action=="claim";
        bool dirty=false;
        GuestBook? book=null;
        for(int i=0;i<jobs.Length;i++)
        {
            var job=jobs[i];
            if(claim?!job.Pending:job.Request!=command.Request)continue;
            if(!job.Pending)
            {
                if(command.Action!="answer")throw new Denied(409);
                return new {job.Request,job.State};
            }
            void Change(string state)
            {
                jobs[i]=job with {State=state,Updated=DateTimeOffset.UtcNow};
                TranslationEvent(id,jobs[i]);
                dirty=true;
            }
            object Finish(string state)
            {
                Change(state);
                SaveSchedule(id,queue);
                return new {job.Request,state};
            }
            var blocked=control.Stopped||DeniesAi(id,job.Issue)||control.Revision!=job.Control?"stopped":
                DateTimeOffset.UtcNow>=job.Until?"expired":null;
            if(blocked!=null)
            {
                if(!claim)return Finish(blocked);
                Change(blocked);
                continue;
            }
            if(claim && job.State=="running")continue;
            if(!claim && job.State!="running")throw new Denied(409);
            book??=ActiveGuestBook(id)??throw new Denied(409);
            if(!SamePublicTicket(book,job))
            {
                if(!claim)return Finish("changed");
                Change("changed");
                continue;
            }
            var language=grant.Language!;
            var key=TicketKey(job.Number);
            var original=PublicTicketParts(book.Items[job.Issue].Ticket!);
            var manual=ReadGuest<LocaleQueue>(LocalePath(id,language))?.Rows.Any(r=>r.Key==key)==true ||
                book.Locales?.GetValueOrDefault(language)?.ContainsKey(key)==true;
            if(manual || !SafeAutomaticText(original))
            {
                var reason=manual?"manual":"unsafe";
                if(!claim)return Finish(reason);
                Change(reason);
                continue;
            }
            if(claim)
            {
                Change("running");
                SaveSchedule(id,queue);
                return new {available=true,job.Request,job.Until,language,originals=original};
            }
            if(command.Action=="check")return new {job.Request,job.State,job.Until};
            if(command.Reason!=null)return Finish(command.Reason);
            if(!SafeAutomaticAnswer(original,command.Translations))return Finish("unsafeAnswer");
            var copies=CurrentCopies(book,Flow(id))??[];
            if(!copies.TryGetValue(language,out var published))copies[language]=published=[];
            published[key]=new(job.Stamp,command.Translations!,Automatic:true);
            var next=book with {Locales=copies,Revision=checked(book.Revision+1)};
            string json;
            try
            {
                json=GuestJson(id,Flow(id),next);
                if(JsonSerializer.SerializeToUtf8Bytes(next).Length>GuestPartBytes*GuestPartLimit)return Finish("capacity");
            }
            catch(Denied e) when(e.Status==413){return Finish("capacity");}
            if(!CurrentTranslator(p,grant,next))return Finish("revoked");
            if(DateTimeOffset.UtcNow>=job.Until)return Finish("expired");
            var result=Finish("published");
            SaveBook(id,next,json);
            Log(id,null,"guest.locale.automatic",job.Issue,$"{language} {key} v{next.Revision} {grant.Agent!.Name} {job.Request}");
            return result;
        }
        if(!claim)throw new Denied(409);
        if(dirty)SaveSchedule(id,queue);
        return new {available=false};
    }
}
