using System.Text.Json;

record TranslationInput(int Revision,int Latest,string Field,string Language,bool Confirmed);
record TranslationTicket(Guid Author,Guid Id,int Number,int Revision,string Field,string Language,
    IssueAgent Agent,int Directory,int Membership,int Control,DateTimeOffset Until,
    string? Translation=null,bool Failed=false,bool Cancelled=false);

sealed partial class Store
{
    static string TranslationPath(Guid project,Guid issue,Guid author)=>$"translation/{project}/{issue}/{author}";
    static string TranslationOwner(Guid project,Guid issue,Guid id)=>$"translation-owner/{project}/{issue}/{id}";
    static Dictionary<string,string> Translatable(IssueFields f)=>
        new Dictionary<string,string?> {["title"]=f.Title,["body"]=f.Body,["expected"]=f.Expected,
            ["actual"]=f.Actual,["steps"]=f.Steps}
        .Where(x=>!string.IsNullOrWhiteSpace(x.Value)).ToDictionary(x=>x.Key,x=>x.Value!);

    IssueAgent? Translator(Project p)
    {
        var agent=Agents(p.Id).Policies?.SingleOrDefault(r=>r.Permissions.Contains("translate"))?.Agent;
        return agent!=null && p.Members.TryGetValue(agent.Owner,out var g) && g.Allows("read")?agent:null;
    }

    string TranslationStatus(Project p,Issue item,TranslationTicket? t)
    {
        if(t==null)return "none";
        if(t.Revision!=item.Revision || t.Membership!=p.Revision || t.Directory!=Agents(p.Id).Revision ||
            t.Control!=AiControl(p.Id,item.Id).Revision || !IssueTransferAllowed(p.Id,item) || Control(p.Id).Stopped || t.Agent!=Translator(p) ||
            !p.Members.TryGetValue(t.Author,out var g) || !g.Allows("write"))return "stale";
        if(t.Cancelled)return "cancelled";
        if(t.Failed)return "failed";
        if(t.Translation!=null)return "answered";
        return t.Until<=DateTimeOffset.UtcNow?"expired":"pending";
    }

    public object TranslationView(Guid id,Guid issue,Human user,TranslationInput? input=null,Guid? cancel=null)
    {
        var p=Require(id,user.Id,input==null && cancel==null?"read":"write");
        var item=GetIssue(id,issue);
        var path=TranslationPath(id,issue,user.Id);
        var prior=Load<TranslationTicket>(path);
        var status=TranslationStatus(p,item,prior);
        var agent=Translator(p);
        var sources=Translatable(item.Fields);
        var block=!IssueTransferAllowed(id,item)?"外部AIへの送信は未承認":Control(id).Stopped?"緊急停止中":agent==null?"翻訳専用AIが未設定または失効中":null;
        var latest=prior?.Number??0;
        if(input!=null)
        {
            if(!input.Confirmed || input.Field==null || !sources.TryGetValue(input.Field,out var original) ||
               input.Language is not ("en" or "ja" or "zh-Hans" or "zh-Hant" or "ko" or "de" or "fr" or "es" or "pt" or "vi"))
                throw new Denied(400);
            if(block!=null || input.Revision!=item.Revision || input.Latest!=latest || status=="pending")
                throw new Denied(409);
            if(original.Length>8000)throw new Denied(413);
            UntrustedText.RequireSafe(original);
            var next=new TranslationTicket(user.Id,Guid.NewGuid(),checked(latest+1),item.Revision,input.Field,
                input.Language,agent!,Agents(id).Revision,p.Revision,AiControl(id,issue).Revision,DateTimeOffset.UtcNow.AddHours(1));
            Save(path,next);
            Save(TranslationOwner(id,issue,next.Id),new GuidRef(user.Id));
            Log(id,user.Id,"translation.request",issue,$"{next.Id} v{item.Revision} {next.Field} {next.Language}");
            return TranslationView(id,issue,user);
        }
        if(cancel!=null)
        {
            if(prior==null || prior.Id!=cancel || status!="pending")throw new Denied(409);
            Save(path,prior with {Cancelled=true});
            Log(id,user.Id,"translation.cancel",issue,prior.Id.ToString());
            return TranslationView(id,issue,user);
        }
        return new {item.Revision,latest,sources,block,agent=agent?.Name,status,write=p.Members[user.Id].Allows("write"),
            request=status=="stale" || prior==null?null:new {prior.Id,prior.Field,prior.Language,prior.Until,prior.Translation}};
    }

    object TranslateAssigned(ClientKey client,Guid issue,Guid request,JsonElement? reply=null)
    {
        var id=client.Project;
        var p=Require(id,client.Owner,"read");
        var item=GetIssue(id,issue);
        var user=Load<GuidRef>(TranslationOwner(id,issue,request))??throw new Denied(404);
        var path=TranslationPath(id,issue,user.Id);
        var job=Load<TranslationTicket>(path)??throw new Denied(404);
        if(job.Agent!=new IssueAgent(client.Owner,client.AgentName!))throw new Denied(403);
        if(job.Id!=request || TranslationStatus(p,item,job)!="pending")throw new Denied(409);
        var original=Translatable(item.Fields)[job.Field];
        UntrustedText.RequireSafe(original);
        if(reply==null)return new {issue,requestId=request,job.Language,original};
        var failed=reply.Value.TryGetProperty("failed",out var flag);
        var answered=reply.Value.TryGetProperty("translation",out var value);
        if(failed==answered || failed && flag.ValueKind!=JsonValueKind.True ||
           answered && value.ValueKind!=JsonValueKind.String)throw new Denied(400);
        var text=answered?value.GetString():null;
        if(answered && (string.IsNullOrWhiteSpace(text) || text.Length>16000))throw new Denied(400);
        UntrustedText.RequireSafe(text);
        Save(path,job with {Translation=text,Failed=failed});
        Log(id,client.Owner,failed?"translation.failed":"translation.answer",issue,request.ToString());
        return new {requestId=request,failed};
    }
}
