using Microsoft.AspNetCore.Identity;
using Microsoft.Extensions.Caching.Memory;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;

// Public credentials never create a Human, a project grant, or a member session.
record PublicPoster(Guid Id,UserPasskeyInfo Passkey);
record PosterRef(Guid Id);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record PostingRequest(string? ChallengeId=null,JsonElement? Credential=null,Guid? RequestId=null,
    string? Title=null,string? Body=null,int? Revision=null,string? Name=null,bool TriageNotice=false,bool TranslationNotice=false,bool PublicAiNotice=false);

sealed partial class Store
{
    public PublicPoster? Poster(Guid id)=>Load<PublicPoster>($"public-writer/{id}");
    public PublicPoster? ByCredential(byte[] id)=>
        Load<PosterRef>($"public-credential/{Hash(id)}") is {} r ? Poster(r.Id) : null;

    public void SavePoster(PublicPoster poster,bool register)
    {
        var id=poster.Passkey.CredentialId;
        if(register)
        {
            if(ByCredential(id)!=null || Poster(poster.Id)!=null)throw new Denied(409);
            Save($"public-credential/{Hash(id)}",new PosterRef(poster.Id));
        }
        else if(ByCredential(id)?.Id!=poster.Id)throw new Denied(403);
        Save($"public-writer/{poster.Id}",poster);
    }
}

// All writes are committed with the verified ceremony, never by a general-purpose account update.
sealed class PosterStore(IHttpContextAccessor accessor):IUserPasskeyStore<PublicPoster>,IUserStore<PublicPoster>
{
    Store Db=>(Store)accessor.HttpContext!.Items[typeof(Store)]!;
    public Task<PublicPoster?> FindByIdAsync(string id,CancellationToken _)=>
        Task.FromResult(Guid.TryParseExact(id,"N",out var key)?Db.Poster(key):null);
    public Task<PublicPoster?> FindByPasskeyIdAsync(byte[] id,CancellationToken _)=>Task.FromResult(Db.ByCredential(id));
    public Task<UserPasskeyInfo?> FindPasskeyAsync(PublicPoster user,byte[] id,CancellationToken _)=>
        Task.FromResult(user.Passkey.CredentialId.SequenceEqual(id)?user.Passkey:null);
    public Task<IList<UserPasskeyInfo>> GetPasskeysAsync(PublicPoster user,CancellationToken _)=>
        Task.FromResult<IList<UserPasskeyInfo>>([user.Passkey]);
    public Task<string> GetUserIdAsync(PublicPoster user,CancellationToken _)=>Task.FromResult(user.Id.ToString("N"));
    public Task<string?> GetUserNameAsync(PublicPoster user,CancellationToken _)=>Task.FromResult<string?>(user.Id.ToString("N"));
    public Task<string?> GetNormalizedUserNameAsync(PublicPoster user,CancellationToken ct)=>GetUserNameAsync(user,ct);
    public Task<PublicPoster?> FindByNameAsync(string name,CancellationToken _)=>throw new NotSupportedException();
    public Task SetNormalizedUserNameAsync(PublicPoster u,string? name,CancellationToken _)=>throw new NotSupportedException();
    public Task SetUserNameAsync(PublicPoster u,string? name,CancellationToken _)=>throw new NotSupportedException();
    public Task<IdentityResult> CreateAsync(PublicPoster u,CancellationToken _)=>throw new NotSupportedException();
    public Task<IdentityResult> DeleteAsync(PublicPoster u,CancellationToken _)=>throw new NotSupportedException();
    public Task<IdentityResult> UpdateAsync(PublicPoster u,CancellationToken _)=>throw new NotSupportedException();
    public Task AddOrUpdatePasskeyAsync(PublicPoster u,UserPasskeyInfo key,CancellationToken _)=>throw new NotSupportedException();
    public Task RemovePasskeyAsync(PublicPoster u,byte[] id,CancellationToken _)=>throw new NotSupportedException();
    public void Dispose(){}
}

static partial class AccessApi
{
    internal static readonly string? PostingOrigin=Environment.GetEnvironmentVariable("DG_PUBLIC_POSTING_ORIGIN");
    const string PosterCookie="__Host-dgPoster";
    record Ceremony(Guid Project,string Action,string State);
    static readonly MemoryCache Ceremonies=new(new MemoryCacheOptions{SizeLimit=512});
    static readonly MemoryCache PosterSessions=new(new MemoryCacheOptions{SizeLimit=4096});
    static string PublicToken()=>Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
    static readonly TimeSpan PublicLifetime=TimeSpan.FromHours(8);
    static CookieOptions PosterOptions()=>new(){HttpOnly=true,Secure=true,SameSite=SameSiteMode.Strict,Path="/",MaxAge=PublicLifetime};

    internal static void ConfigurePosting(IServiceCollection services)
    {
        if(string.IsNullOrEmpty(PostingOrigin))return;
        var site=new Uri(PostingOrigin);
        if(site.Scheme!="https" || site.GetLeftPart(UriPartial.Authority)!=PostingOrigin || site.UserInfo!="")
            throw new InvalidOperationException("DG_PUBLIC_POSTING_ORIGIN must be an HTTPS origin");
        services.AddIdentityCore<PublicPoster>().AddUserStore<PosterStore>();
        services.AddScoped<IPasskeyHandler<PublicPoster>,PasskeyHandler<PublicPoster>>();
        services.Configure<IdentityPasskeyOptions>(o=>{
            o.ServerDomain=site.Host;
            o.ResidentKeyRequirement="required";
            o.UserVerificationRequirement="required";
            o.ValidateOrigin=context=>ValueTask.FromResult(!context.CrossOrigin && context.Origin==PostingOrigin);
        });
    }

    static void MapPosting(WebApplication app,SemaphoreSlim slots)
    {
        if(string.IsNullOrEmpty(PostingOrigin))return;
        var visitor=new SemaphoreSlim(1);
        foreach(var (project,path) in Store.GuestPaths)
        foreach(var action in new[]{"status","login-options","register-options","register","login","logout","create"})
        {
            var route="/public-actions/"+path["/public/".Length..]+"/"+action;
            app.MapPost(route,async Task<IResult>(HttpContext c)=>{
                var r=c.Request;
                c.Response.Headers.CacheControl="private, no-store";
                c.Response.Headers.XContentTypeOptions="nosniff";
                if(c.Features.Get<Microsoft.AspNetCore.Http.Features.IHttpRequestFeature>()?.RawTarget!=route)return Results.NotFound();
                if(!r.IsHttps || "https://"+r.Host!=PostingOrigin || r.Headers.Origin.ToString()!=PostingOrigin ||
                   r.Headers["X-Demiglace-Public"].ToString()!="1" || !r.HasJsonContentType())return Results.StatusCode(403);
                if(r.ContentLength is not (>0 and <=65536))return Results.StatusCode(413);
                try
                {
                    var input=await r.ReadFromJsonAsync<PostingRequest>(c.RequestAborted)??throw new Denied(400);
                    if(!visitor.Wait(0))return Results.StatusCode(503);
                    try
                    {
                        if(!await Gate.WaitAsync(500,c.RequestAborted))return Results.StatusCode(503);
                        try
                        {
                            if(!await slots.WaitAsync(100,c.RequestAborted))return Results.StatusCode(503);
                            try
                            {
                                using var db=new Store();
                                db.BeginAccess();
                                c.Items[typeof(Store)]=db;
                                var result=await PostingAction(c,db,project,action,input);
                                db.FinishAccess();
                                return Results.Json(result);
                            }
                            finally{slots.Release();}
                        }
                        finally{Gate.Release();}
                    }
                    finally{visitor.Release();}
                }
                catch(Denied e){return Results.StatusCode(e.Status);}
                catch(Exception e) when(e is JsonException or BadHttpRequestException or FormatException or PasskeyException or ArgumentException)
                {return Results.BadRequest();}
                catch(Exception e)
                {
                    app.Logger.LogWarning("Public action failed {Type}",e.GetType().Name);
                    return Results.StatusCode(503);
                }
            });
        }
    }

    static async Task<object> PostingAction(HttpContext c,Store db,Guid project,string action,PostingRequest input)
    {
        var cookie=c.Request.Cookies[PosterCookie]??"";
        var writer=PosterSessions.Get<PosterRef>(cookie)?.Id;
        if(action=="logout")
        {
            PosterSessions.Remove(cookie);
            c.Response.Cookies.Delete(PosterCookie,PosterOptions());
            writer=null;
        }
        var book=db.PostingBook(project);
        if(action=="create")return db.CreatePublicIssue(project,book,writer??throw new Denied(401),input);
        if(action is "status" or "logout")return db.PostingStatus(project,book,writer);
        var handler=c.RequestServices.GetRequiredService<IPasskeyHandler<PublicPoster>>();
        if(action is "register-options" or "login-options")
        {
            string state,json;
            if(action=="register-options")
            {
                var id=Guid.NewGuid().ToString("N");
                var name="Demiglace "+id[..10];
                var offer=await handler.MakeCreationOptionsAsync(new(){Id=id,Name=name,DisplayName=name},c);
                state=offer.AttestationState??throw new Denied(503);
                json=offer.CreationOptionsJson;
            }
            else
            {
                var offer=await handler.MakeRequestOptionsAsync(null,c);
                state=offer.AssertionState??throw new Denied(503);
                json=offer.RequestOptionsJson;
            }
            var challengeId=PublicToken();
            Ceremonies.Set(challengeId,new Ceremony(project,action,state),new MemoryCacheEntryOptions{Size=1,AbsoluteExpirationRelativeToNow=TimeSpan.FromMinutes(3)});
            return new {challengeId,options=JsonSerializer.Deserialize<JsonElement>(json)};
        }
        if(input.ChallengeId is not {Length:64} nonce || input.Credential is not {ValueKind:JsonValueKind.Object} credential ||
            Ceremonies.Get<Ceremony>(nonce) is not {} attempt || attempt.Project!=project || attempt.Action!=action+"-options")
            throw new Denied(401);
        Ceremonies.Remove(nonce);
        PublicPoster poster;
        if(action=="register")
        {
            var result=await handler.PerformAttestationAsync(new(){HttpContext=c,AttestationState=attempt.State,CredentialJson=credential.GetRawText()});
            if(!result.Succeeded || !result.Passkey.IsUserVerified)throw new Denied(401);
            poster=new(Guid.ParseExact(result.UserEntity.Id,"N"),result.Passkey);
        }
        else
        {
            var result=await handler.PerformAssertionAsync(new(){HttpContext=c,AssertionState=attempt.State,CredentialJson=credential.GetRawText()});
            if(!result.Succeeded || !result.Passkey.IsUserVerified)throw new Denied(401);
            poster=new(result.User.Id,result.Passkey);
        }
        db.SavePoster(poster,action=="register");
        var session=PublicToken();
        PosterSessions.Remove(cookie);
        PosterSessions.Set(session,new PosterRef(poster.Id),new MemoryCacheEntryOptions{Size=1,AbsoluteExpirationRelativeToNow=PublicLifetime});
        c.Response.Cookies.Append(PosterCookie,session,PosterOptions());
        return db.PostingStatus(project,book,poster.Id);
    }
}
