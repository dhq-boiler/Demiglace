using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

record PrCredential(string? Digest);
record PrUncertain(Guid Id,string Action,bool Checked=false);
record PrTask(Guid Id,Guid Actor,string Name,string Action,string Pin,DateTimeOffset Until,
    string? Text,PrPosition? Position,bool PublishReady=false,bool Claimed=false,bool Authorized=false);
record PrDelivery(string Action,Guid? Id=null,int? Number=null,PrObservation? Observation=null,string? Error=null,string? UpstreamActor=null);
record PrMark(DateTimeOffset At,string Actor,int Number,string State);

static partial class AccessApi
{
    sealed class PrEndpoint {}
    static void MapChangeRequests(RouteGroupBuilder projects)
    {
        var routes=projects.MapGroup("/{id:guid}/pulls");
        routes.MapGet("/",(HttpContext c,Guid id,Guid? issue,string? state,string? q,int? page)=>
            Results.Ok(Db(c).ListPr(id,Actor(c),issue,state,q,page??0)));
        routes.MapPost("/repositories",(HttpContext c,Guid id,PrRegistration input)=>
            Results.Ok(Db(c).ConfigurePr(id,Actor(c),input)));
        routes.MapPost("/repositories/{repo:guid}/connection",(HttpContext c,Guid id,Guid repo,PrConnection input)=>
            Results.Ok(Db(c).ConnectPr(id,repo,Actor(c),input)));
        routes.MapPost("/repositories/{repo:guid}/connector",(HttpContext c,Guid id,Guid repo,PrDelivery input)=>
            Results.Ok(Db(c).DeliverPr(id,repo,c,input))).WithMetadata(new PrEndpoint());
        routes.MapPost("/",(HttpContext c,Guid id,PrCreate input)=>Results.Ok(Db(c).NewPr(id,Actor(c),input)));
        routes.MapGet("/{number:int}",(HttpContext c,Guid id,int number,int? before)=>
            Results.Ok(Db(c).ReadPr(id,number,Actor(c),before)));
        routes.MapGet("/{number:int}/editions/{version:int}",(HttpContext c,Guid id,int number,int version)=>
            Results.Ok(Db(c).ReadPrEdition(id,number,version,Actor(c))));
        routes.MapPost("/{number:int}",(HttpContext c,Guid id,int number,PrCommand input)=>
            Results.Ok(Db(c).ChangePr(id,number,Actor(c),input)));
    }
}

sealed partial class Store
{
    static string PrBridgeKey(Guid project,Guid repo)=>$"{PrRoot(project)}/bridge/{repo}";
    List<int> PrQueue(Guid project,Guid repo)=>Load<List<int>>(PrBridgeKey(project,repo)+"/queue")??[];

    public object ConnectPr(Guid project,Guid id,Human actor,PrConnection cmd)
    {
        Require(project,actor.Id,"manage");
        Require(project,actor.Id,"environment");
        if(!cmd.Confirm || cmd.Action is not ("enable" or "disable"))throw new Denied(400);
        var list=PrRepositories(project);
        var repo=list.SingleOrDefault(r=>r.Id==id)??throw new Denied(404);
        bool enable=cmd.Action=="enable";
        if(repo.Revision!=cmd.Revision || enable && (Control(project).Stopped || PrQueue(project,id).Count!=0))
            throw new Denied(409);
        var next=repo with {Enabled=enable,Revision=repo.Revision+1};
        list[list.IndexOf(repo)]=next;
        Save(PrDirectory(project),list);
        string? secret=enable?"dp1."+Convert.ToHexString(RandomNumberGenerator.GetBytes(32)):null;
        Save(PrBridgeKey(project,id),new PrCredential(secret==null?null:Hash(Encoding.ASCII.GetBytes(secret))));
        if(!enable)
            foreach(var number in PrQueue(project,id))PrFailure(project,PrRead(project,number),actor,"cancelled");
        Log(project,actor.Id,"pr."+cmd.Action,id,$"v{next.Revision}");
        return new {repository=next,secret};
    }

    object SubmitPr(Guid project,PrRepository repo,PrItem item,Human actor,PrCommand cmd)
    {
        var queue=PrQueue(project,repo.Id);
        if(!repo.Enabled || queue.Count>=64 || queue.Contains(item.Number))throw new Denied(409);
        queue.Add(item.Number);
        Save(PrBridgeKey(project,repo.Id)+"/queue",queue);
        string? text=cmd.Action is "comment" or "inline" or "approve" or "changes" or "merge"?
            PrText(cmd.Text,2000,true):null;
        var work=new PrTask(Guid.NewGuid(),actor.Id,actor.Name,cmd.Action,cmd.Pin!,DateTimeOffset.UtcNow.AddMinutes(5),
            text,cmd.Action=="inline"?cmd.Position:null,cmd.Action=="publish" && cmd.PublishReady);
        return PrSave(project,actor,item with {Work=work},"queue",cmd.Action,cmd.Pin);
    }

    void PrDequeue(Guid project,PrItem item)
    {
        var queue=PrQueue(project,item.Repository);
        if(!queue.Remove(item.Number))throw new Denied(409);
        Save(PrBridgeKey(project,item.Repository)+"/queue",queue);
    }

    object CancelPr(Project p,PrRepository repo,PrItem item,Human actor)
    {
        if(item.Work is not {} work)throw new Denied(409);
        if(work.Actor!=actor.Id && !p.Members[actor.Id].Allows("manage"))throw new Denied(403);
        if(work.Claimed && repo.Enabled && work.Until>DateTimeOffset.UtcNow && !Control(p.Id).Stopped)
            throw new Denied(409);
        return PrFailure(p.Id,item,actor,"cancelled");
    }

    object PrFailure(Guid project,PrItem item,Human actor,string? reason)
    {
        var work=item.Work!;
        string? error=reason is "cancelled" or "network" or "conflict" or "limit" or "configuration" or "missing"
            or "denied" or "changed" or "duplicate" or "timeout" or "unsupported"?reason:"unavailable";
        var unknown=work.Authorized?new PrUncertain(work.Id,work.Action):item.Uncertain;
        PrDequeue(project,item);
        return PrSave(project,actor,item with {Work=null,Error=error,Uncertain=unknown},
            unknown!=null?"uncertain":"failed",work.Action+" / "+error,work.Pin);
    }

    static void PrAuthenticate(HttpContext c,PrCredential? stored)
    {
        var header=c.Request.Headers.Authorization.ToString();
        if(c.Request.Headers.ContainsKey("Origin") || !header.StartsWith("Bearer dp1.",StringComparison.Ordinal) ||
           header.Length!=75 || stored?.Digest==null ||
           !CryptographicOperations.FixedTimeEquals(Convert.FromHexString(stored.Digest),
               SHA256.HashData(Encoding.ASCII.GetBytes(header[7..]))))throw new Denied(401);
    }

    void PrRecheck(Project p,PrRepository repo,PrItem item,Human actor)
    {
        var work=item.Work!;
        var data=PrData(p.Id,item.Number);
        var candidate=item with {Work=null};
        var gate=PrCheck(p,repo,candidate,data,actor.Id);
        if(Control(p.Id).Stopped || !repo.Enabled || work.Until<=DateTimeOffset.UtcNow ||
            gate.Pin!=work.Pin || !p.Members.TryGetValue(actor.Id,out var grant) || !grant.Allows("read") ||
            Load<Human>("user/"+grant.Name)?.Digest.Length is not >0)throw new Denied(409);
        PrAllowExternal(p,candidate,actor.Id,gate,new(item.Revision,work.Action,work.Text,work.Pin,
            Position:work.Position,Confirm:true),data);
    }

    public object DeliverPr(Guid project,Guid id,HttpContext c,PrDelivery input)
    {
        PrAuthenticate(c,Load<PrCredential>(PrBridgeKey(project,id)));
        var repo=PrRepo(project,id);
        if(!repo.Enabled)throw new Denied(401);
        var p=Load<Project>($"project/{project}")??throw new Denied(404);
        if(input.Action=="claim")
        {
            if(Control(project).Stopped)return new {available=false};
            foreach(var number in PrQueue(project,id))
            {
                var next=PrRead(project,number);
                var task=next.Work??throw new Denied(409);
                if(next.Repository!=id)throw new Denied(409);
                var user=new Human(task.Actor,task.Name,"");
                if(task.Until.AddMinutes(task.Authorized?5:0)<=DateTimeOffset.UtcNow)
                {
                    PrFailure(project,next,user,"timeout");
                    continue;
                }
                if(task.Claimed)continue;
                try { PrRecheck(p,repo,next,user); }
                catch(Denied) { PrFailure(project,next,user,"changed");continue; }
                var claimed=task with {Claimed=true};
                Save(PrKey(project,number),next with {Work=claimed});
                Log(project,task.Actor,"pr.claim",next.Id,task.Id.ToString());
                var data=PrData(project,number);
                return new {available=true,project,repo,number,work=claimed,next.Source,next.External,next.Uncertain,
                    title=task.Action=="publish"?next.Title:null,body=task.Action=="publish"?next.Body:null,
                    Base=data?.Diff?.Base,Head=data?.Diff?.Head,Tree=data?.Diff?.Tree,originId=data?.Origin?.Id};
            }
            return new {available=false};
        }
        var item=PrRead(project,input.Number??0);
        if(item.Repository!=repo.Id || item.Work is not {Claimed:true} work || work.Id!=input.Id)
            throw new Denied(409);
        var actor=new Human(work.Actor,work.Name,"");
        if(input.Action=="fail")return PrFailure(project,item,actor,input.Error);
        // Expiry stops new writes. A receipt for a write already authorized must still be admissible.
        if(!work.Authorized && work.Until<=DateTimeOffset.UtcNow)throw new Denied(409);
        if(input.Action=="authorize")
        {
            if(work.Authorized || work.Action=="sync")throw new Denied(409);
            PrRecheck(p,repo,item,actor);
            // Bind the side effect to a fresh reading of both refs and all upstream decisions.
            var previous=PrData(project,item.Number);
            if(work.Action!="publish" && (previous==null || input.Observation==null ||
                !JsonSerializer.SerializeToUtf8Bytes(previous).AsSpan().SequenceEqual(JsonSerializer.SerializeToUtf8Bytes(input.Observation))))
                throw new Denied(409);
            var authorized=work with {Authorized=true};
            Save(PrKey(project,item.Number),item with {Work=authorized});
            Log(project,work.Actor,"pr.authorize",item.Id,work.Id+" "+work.Pin);
            return new {authorized=true};
        }
        if(input.Action!="finish" || work.Action!="sync" && !work.Authorized)throw new Denied(409);
        if(!work.Authorized)PrRecheck(p,repo,item,actor);
        return PrObserve(p,repo,item,actor,input.Observation,input.UpstreamActor);
    }

    object PrObserve(Project p,PrRepository repo,PrItem item,Human actor,PrObservation? observation,string? upstreamActor)
    {
        var project=p.Id;
        var work=item.Work!;
        var previous=PrData(project,item.Number);
        var priorState=item.State;
        var origin=observation?.Origin;
        var diff=observation?.Diff;
        bool absent=item.Linked && item.External==null && work.Action=="sync" && item.Uncertain?.Action=="publish" &&
            observation is {Origin:null,Diff:null,Merged:null};
        if(observation==null || !absent && item.Linked!=(origin!=null))throw new Denied(400);
        PrBound(observation);
        if(diff!=null)PrValidateDiff(diff);
        if(origin!=null)
        {
            PrValidateOrigin(origin);
            if(origin.Source==repo.Target || observation.Merged!=null || origin.Number!=(item.External??origin.Number) ||
               previous?.Origin is {} old && old.Id!=origin.Id || item.Source!="" && item.Source!=origin.Source ||
               origin.State is "open" or "draft" && diff==null)throw new Denied(409);
            PrUnique(project,item.Repository,origin.Source,origin.Number,item.Number,origin.State is "open" or "draft");
            item=item with {Title=origin.Title,Body=origin.Body,Source=origin.Source,State=origin.State,
                External=origin.Number,Merged=origin.Merged};
        }
        else if(!absent)
        {
            if(diff==null)throw new Denied(400);
            if(observation.Merged is {} sha)
            {
                if(!PrSha(sha) || work.Action!="merge" && item.Uncertain?.Action!="merge" ||
                   previous?.Diff?.Head!=diff.Head || previous.Diff.Base!=diff.Base || previous.Diff.Tree!=diff.Tree)
                    throw new Denied(409);
                item=item with {State="merged",Merged=sha};
            }
            else if(work.Action=="merge")throw new Denied(409);
        }
        string? content=diff==null?null:Hash(JsonSerializer.SerializeToUtf8Bytes(diff));
        var uncertain=item.Uncertain;
        if(uncertain!=null)
        {
            bool resolved=uncertain.Action switch {
                "publish"=>origin!=null,"merge"=>item.State=="merged","close"=>item.State=="closed",
                "ready" or "reopen"=>item.State=="open", _=>false
            };
            uncertain=resolved?null:uncertain with {Checked=true};
        }
        if(work.Action=="merge" && item.State!="merged")throw new Denied(409);
        if(content!=item.Content || item.State!=priorState || item.Title!=previous?.Origin?.Title && origin!=null ||
           origin!=null && origin.Body!=previous?.Origin?.Body)item=item with {Generation=item.Generation+1};
        var key=PrKey(project,item.Number);
        if(diff!=null && content!=item.Content)
        {
            int version=checked(item.Edition+1);
            Save($"{key}/editions/{version}",new PrEdition(version,DateTimeOffset.UtcNow,content!,diff.Base,diff.Head));
            Save(key+"/diff/"+content,diff);
            item=item with {Edition=version};
        }
        item=item with {Work=null,Content=content,CheckedAt=DateTimeOffset.UtcNow,Error=null,Uncertain=uncertain};
        if(origin!=null)
        {
            // A host may keep an approval after a push or reopen. Never give that old decision a fresh pin.
            var pin=PrCheck(p,repo,item,observation,actor.Id).Pin;
            List<PrReceipt> receipts=[];
            foreach(var r in origin.Remarks.Where(r=>r.Kind=="approve"))
            {
                if(r.Account is not Guid account || !PrEligible(p,item,account,"approve"))continue;
                var old=(item.Receipts??[]).FirstOrDefault(x=>x.Id==r.Id && x.Author==r.Author && x.At==r.At);
                bool direct=work.Action=="approve" && actor.Id==account && upstreamActor==r.Author &&
                    (repo.Provider=="gitlab" || r.Head==previous?.Diff?.Head);
                // The issue may already have changed by the time the provider returns the receipt.
                if(direct)receipts.Add(new(r.Id,r.Author,r.At,work.Pin,actor.Id));
                else if(old!=null)receipts.Add(old);
                else if(!origin.Truncated && diff!=null && r.Head==diff.Head &&
                    previous?.Origin?.Remarks.Any(x=>x.Id==r.Id && x.Author==r.Author && x.At==r.At && x.Kind=="approve")!=true)
                    receipts.Add(new(r.Id,r.Author,r.At,pin,account));
            }
            item=item with {Receipts=receipts.ToArray()};
        }
        Save(key+"/observation",observation with {Diff=null});
        PrDequeue(project,item);
        var activity=item.State=="merged"?"merged":item.Linked && work.Action is "approve" or "changes" or "comment" or "inline"?
            "delivered":work.Action;
        return PrSave(project,actor,item,activity,work.Action=="merge"?work.Text:null,work.Pin);
    }
}
