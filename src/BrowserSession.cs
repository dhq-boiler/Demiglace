using Microsoft.Extensions.Caching.Memory;
using System.Security.Cryptography;

sealed partial class Store
{
    public Human CurrentAccount(Human original)
    {
        var current=Load<Human>("user/"+original.Name);
        if(current!=original || current.Digest.Length==0) throw new Denied(401);
        return current;
    }
}

static class BrowserSession
{
    const string Cookie="__Host-demiglace";
    const string Scheme="Session ";
    static readonly MemoryCache Sessions=new(new MemoryCacheOptions { SizeLimit=4096 });
    sealed record Grant(string Browser, Human Account);
    static string RandomId()=>Convert.ToHexString(RandomNumberGenerator.GetBytes(32));

    public static IResult Create(HttpContext c,Human account)
    {
        if(!c.Request.Headers.Authorization.ToString().StartsWith("Bearer ",StringComparison.OrdinalIgnoreCase))
            throw new Denied(401);
        // A shared cookie alone must never select another tab's account.
        var browser=c.Request.Cookies[Cookie];
        if(browser is not {Length:64} || !browser.All(char.IsAsciiHexDigit))
        {
            browser=RandomId();
            c.Response.Cookies.Append(Cookie,browser,new CookieOptions {
                HttpOnly=true,Secure=true,SameSite=SameSiteMode.Strict,Path="/"
            });
        }
        var id=RandomId();
        Sessions.Set(id,new Grant(browser,account),new MemoryCacheEntryOptions()
            .SetSize(1).SetAbsoluteExpiration(TimeSpan.FromHours(8)));
        return Results.Ok(new {id});
    }

    public static Human Authenticate(HttpContext c,Store db)
    {
        var header=c.Request.Headers.Authorization.ToString();
        if(!header.StartsWith(Scheme,StringComparison.Ordinal)) return db.Authenticate(header);
        var id=header[Scheme.Length..];
        if(id.Length!=64 || !Sessions.TryGetValue<Grant>(id,out var grant) ||
            grant is null || grant.Browser!=c.Request.Cookies[Cookie]) throw new Denied(401);
        return db.CurrentAccount(grant.Account);
    }

    public static IResult End(HttpContext c)
    {
        var header=c.Request.Headers.Authorization.ToString();
        if(!header.StartsWith(Scheme,StringComparison.Ordinal)) throw new Denied(401);
        Sessions.Remove(header[Scheme.Length..]);
        return Results.NoContent();
    }
}
