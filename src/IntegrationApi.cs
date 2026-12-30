using System.Text.Json;
using Microsoft.AspNetCore.Http.Features;
using ModelContextProtocol.AspNetCore;
using ModelContextProtocol.Protocol;

sealed class IntegrationApi(SemaphoreSlim slots)
{
    // Match the Web proxy even when a translator connects directly to the container.
    const int PublicTranslationBytes=2*1024*1024;
    readonly HttpContextAccessor accessor=new();
    HttpContext Current=>accessor.HttpContext??throw new Denied(401);
    static readonly JsonSerializerOptions Json=JsonSerializerOptions.Web;

    public void Configure(IServiceCollection services)
    {
        services.AddSingleton<IHttpContextAccessor>(accessor);
        services.AddMcpServer().WithHttpTransport(o=>o.SessionMode=HttpServerSessionMode.Stateless)
            .WithListToolsHandler((_,_)=>{
                var client=(ClientKey)Current.Items[typeof(ClientKey)]!;
                return ValueTask.FromResult(new ListToolsResult {Tools=Operation.All
                    .Where(x=>client.Scopes.Contains(x.Value.Scope))
                    .Select(x=>new Tool {Name=x.Key,Description=x.Value.Description,
                        InputSchema=JsonSerializer.SerializeToElement(x.Value.Schema(),Json),
                        Annotations=new ToolAnnotations {ReadOnlyHint=x.Value.Scope is "read" or "observe" || x.Key is "get_document_impact" or "get_explanation" or "get_handoffs" or "get_tag_triage" or "get_translation" or "get_inspection",
                            DestructiveHint=x.Key=="cancel_replay",OpenWorldHint=false}}).ToList()});
            })
            .WithCallToolHandler(async (request,ct)=>{
                var args=request.Params;
                var input=args?.Arguments==null?JsonSerializer.SerializeToElement(new {}):
                    JsonSerializer.SerializeToElement(args.Arguments,Json);
                var (code,result)=await Execute(Current,"mcp",args?.Name??"",input);
                return new CallToolResult {IsError=code!=200,
                    Content=[new TextContentBlock {Text=JsonSerializer.Serialize(result,Json)}]};
            });
    }

    static object Error(int status)=>new {status,error=status switch {
        400=>"invalid_arguments",401=>"invalid_client",403=>"not_authorized",404=>"not_found",
        409=>"conflict",410=>"expired",413=>"quota",422=>"empty_plan",429=>"queue_full",_=>"unavailable"}};

    async Task<(int Status,object Result)> Execute(HttpContext c,string transport,string? action,JsonElement input)
    {
        var ct=c.RequestAborted;
        if(!await AccessApi.Gate.WaitAsync(1000,ct)) return (503,Error(503));
        try
        {
            if(!await slots.WaitAsync(100,ct)) return (503,Error(503));
            try
            {
                using var db=new Store();
                db.BeginAccess();
                var principal=db.VerifyClient(c.Request.Headers.Authorization.ToString());
                var (user,client)=principal;
                if(action==null)
                {
                    c.Items[typeof(ClientKey)]=client;
                    db.FinishAccess();
                    return (200,new {});
                }
                var safe=Operation.All.ContainsKey(action)?action:"unknown";
                var context=$"{client.Name} {client.Id} {c.TraceIdentifier}";
                object result;
                try { result=db.Integrate(principal,action,input); }
                catch(Denied denied)
                {
                    db.AbortAccess();
                    db.BeginAccess();
                    var reason=denied.AuditReason is {} detail?" "+detail:"";
                    db.Log(client.Project,user.Id,transport+"."+safe,client.Id,$"{context} HTTP {denied.Status}{reason}");
                    db.FinishAccess();
                    return (denied.Status,Error(denied.Status));
                }
                if(result is WorkRefusal refusal)
                {
                    db.Log(client.Project,user.Id,transport+"."+safe,refusal.Order,$"{context} HTTP {refusal.Status}");
                    db.FinishAccess();
                    return (refusal.Status,Error(refusal.Status));
                }
                Guid target=client.Run??client.Id;
                foreach(var field in new[]{"run","batch","issue"})
                    if(input.TryGetProperty(field,out var id) && id.TryGetGuid(out var parsed)) {target=parsed;break;}
                if(result is ReplayBatch b) target=b.Id;
                db.Log(client.Project,user.Id,transport+"."+safe,target,$"{context} HTTP 200");
                db.FinishAccess();
                return (200,result);
            }
            finally { slots.Release(); }
        }
        catch(Denied denied) {return (denied.Status,Error(denied.Status));}
        catch(Exception ex)
        {
            Console.Error.WriteLine($"Integration failure {ex.GetType().Name}");
            return (503,Error(503));
        }
        finally {AccessApi.Gate.Release();}
    }

    public void Map(WebApplication app)
    {
        app.Use(async (c,next)=>{
            bool mcp=c.Request.Path.StartsWithSegments("/mcp");
            if(mcp || c.Request.Path.StartsWithSegments("/api/integration"))
            {
                c.Response.Headers.CacheControl="private, no-store";
                if(c.Request.Headers.ContainsKey("Origin"))
                {
                    c.Response.StatusCode=403;
                    return;
                }
                if(mcp)
                {
                    var (status,error)=await Execute(c,"mcp",null,default);
                    if(status!=200)
                    {
                        c.Response.StatusCode=status;
                        await c.Response.WriteAsJsonAsync(error);
                        return;
                    }
                }
                if(c.Request.Path.StartsWithSegments("/api/integration/translation/public/answer") ||
                    mcp && c.Items[typeof(ClientKey)] is ClientKey {Scopes:["translate"]})
                {
                    if(c.Request.ContentLength>PublicTranslationBytes)
                    {
                        c.Response.StatusCode=413;
                        await c.Response.WriteAsJsonAsync(Error(413));
                        return;
                    }
                    // Chunked requests have no Content-Length. Bound them before JSON deserialization.
                    if(c.Features.Get<IHttpMaxRequestBodySizeFeature>() is {IsReadOnly:false} limit &&
                        !(limit.MaxRequestBodySize<=PublicTranslationBytes))
                        limit.MaxRequestBodySize=PublicTranslationBytes;
                }
            }
            await next();
        });
        app.MapMcp("/mcp");
        var api=app.MapGroup("/api/integration");
        api.MapPost("/moderation/status",(HttpContext c,JsonElement body)=>Rest(c,"get_moderation",body));
        api.MapPost("/moderation/ban",(HttpContext c,JsonElement body)=>Rest(c,"ban_poster",body));
        api.MapPost("/moderation/unban",(HttpContext c,JsonElement body)=>Rest(c,"unban_poster",body));
        api.MapPost("/assignment/claim",(HttpContext c,JsonElement body)=>Rest(c,"claim_assignment",body));
        api.MapPost("/assignment/report",(HttpContext c,JsonElement body)=>Rest(c,"report_assignment",body));
        api.MapPost("/triage/options",(HttpContext c,JsonElement body)=>Rest(c,"get_tag_triage",body));
        api.MapPost("/triage/initial-tags",(HttpContext c,JsonElement body)=>Rest(c,"set_initial_tags",body));
        api.MapPost("/handoff/options",(HttpContext c,JsonElement body)=>Rest(c,"get_handoffs",body));
        api.MapPost("/handoff/change",(HttpContext c,JsonElement body)=>Rest(c,"handoff_issue",body));
        api.MapPost("/translation/public/claim",(HttpContext c,JsonElement body)=>Rest(c,"claim_public_translation",body));
        api.MapPost("/translation/public/answer",(HttpContext c,JsonElement body)=>Rest(c,"answer_public_translation",body));
        api.MapPost("/translation/get",(HttpContext c,JsonElement body)=>Rest(c,"get_translation",body));
        api.MapPost("/translation/answer",(HttpContext c,JsonElement body)=>Rest(c,"answer_translation",body));
        api.MapPost("/inspection/get",(HttpContext c,JsonElement body)=>Rest(c,"get_inspection",body));
        api.MapPost("/inspection/answer",(HttpContext c,JsonElement body)=>Rest(c,"answer_inspection",body));
        api.MapGet("/explanation",(Func<HttpContext,Task<IResult>>)(c=>Get(c,"get_explanation",new {})));
        api.MapPost("/explanation",(HttpContext c,JsonElement body)=>Rest(c,"answer_explanation",body));
        Task<IResult> Get(HttpContext c,string name,object args)=>Rest(c,name,JsonSerializer.SerializeToElement(args,Json));
        api.MapGet("/document-impact",(Func<HttpContext,Task<IResult>>)(c=>Get(c,"get_document_impact",new {})));
        api.MapPost("/document-impact",(HttpContext c,JsonElement body)=>Rest(c,"answer_document_impact",body));
        api.MapGet("/issues",(HttpContext c,int? page)=>Get(c,"list_issues",new {page=page??0}));
        api.MapGet("/issues/{issue:guid}",(HttpContext c,Guid issue)=>Get(c,"get_issue",new {issue}));
        api.MapGet("/issues/{issue:guid}/recipes/{version:int}",(HttpContext c,Guid issue,int version)=>
            Get(c,"get_recipe",new {issue,version}));
        api.MapGet("/issues/{issue:guid}/recipes/{version:int}/replays",(HttpContext c,Guid issue,int version,Guid? requestId)=>
            Get(c,"get_replay",requestId==null?(object)new {issue,version}:new {issue,version,requestId}));
        api.MapPost("/replays",(HttpContext c,JsonElement body)=>Rest(c,"request_replay",body));
        api.MapPost("/replays/{batch:guid}/cancel",(HttpContext c,Guid batch)=>Get(c,"cancel_replay",new {batch}));
        api.MapPost("/evidence",(HttpContext c,JsonElement body)=>Rest(c,"register_evidence",body));
        api.MapPost("/constitution",(HttpContext c,JsonElement body)=>Rest(c,"get_constitution",body));
        api.MapPost("/judiciary",(HttpContext c,JsonElement body)=>Rest(c,"judiciary",body));
        api.MapPost("/rechecks/get",(HttpContext c,JsonElement body)=>Rest(c,"get_recheck",body));
        api.MapPost("/rechecks/answer",(HttpContext c,JsonElement body)=>Rest(c,"answer_recheck",body));
        api.MapPost("/work",(HttpContext c,JsonElement body)=>Rest(c,"work_order",body));
        api.MapPost("/governance",(HttpContext c,JsonElement body)=>Rest(c,"govern_issue",body));
        api.MapGet("/observation",(Func<HttpContext,Task<IResult>>)(c=>Get(c,"get_observation",new {})));
    }

    async Task<IResult> Rest(HttpContext c,string name,JsonElement args)
    {
        var (code,result)=await Execute(c,"rest",name,args);
        return Results.Json(result,statusCode:code);
    }
}
