using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;

record ReviewCatalogEntry(int Number, string Mode, string Scope, ReviewCriterion[] Checks)
{
    public bool Matches(ReviewCatalogEntry other) =>
        Number==other.Number && Mode==other.Mode && Scope==other.Scope && Checks.SequenceEqual(other.Checks);
}

record ReviewCatalogUpdate(int? Revision, string Sha256, byte[]? Content=null, int? Restore=null);
record ReviewCatalogHead(int Revision, string Sha256);

sealed class ReviewCatalog
{
    record Document(int Schema, ReviewCatalogEntry[] Items);
    static readonly JsonSerializerOptions Options=new()
    {
        PropertyNamingPolicy=JsonNamingPolicy.CamelCase,
        UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow,
        AllowDuplicateProperties=false
    };

    public static readonly ReviewCatalog Bundled=ReadBundled();
    public readonly Dictionary<int,ReviewCatalogEntry> Items=new();
    public readonly byte[] Bytes;
    public readonly string Digest;

    static ReviewCatalog ReadBundled()
    {
        using var stream=typeof(ReviewCatalog).Assembly.GetManifestResourceStream("ReviewCatalog.json")!;
        using var data=new MemoryStream();
        stream.CopyTo(data);
        return new(data.ToArray());
    }

    static bool ValidText(string? value,int limit) =>
        !string.IsNullOrWhiteSpace(value) && value.Length<=limit && value==value.Trim() && !value.Any(char.IsControl);

    public ReviewCatalog(byte[] bytes)
    {
        if(bytes.Length is 0 or >524288)throw new Denied(400);
        Bytes=bytes;
        Digest=Convert.ToHexStringLower(SHA256.HashData(bytes));
        Document? doc;
        try { doc=JsonSerializer.Deserialize<Document>(bytes,Options); }
        catch(JsonException) { throw new Denied(400); }
        if(doc is not {Schema:1,Items.Length:>0 and <=4096})throw new Denied(422);
        foreach(var row in doc.Items)
        {
            if(row==null || row.Number<=0 || !Items.TryAdd(row.Number,row) ||
               row.Mode is not ("offline" or "integration" or "project" or "development") ||
               !ValidText(row.Scope,512) || row.Checks is not {Length:>0 and <=64})throw new Denied(422);
            var keys=new HashSet<string>();
            var labels=new HashSet<string>();
            foreach(var check in row.Checks)
                if(check==null || !ValidText(check.Key,128) || !ValidText(check.Label,500) ||
                   check.Key=="assessment" || check.Key.StartsWith("unmapped",StringComparison.Ordinal) ||
                   !keys.Add(check.Key) || !labels.Add(check.Label) ||
                   row.Mode=="development" && check.Key!=$"#{row.Number} check{keys.Count}")throw new Denied(422);
        }
    }
}

sealed partial class Store
{
    static string CatalogPath(Guid project)=>$"pmo/catalog/{project}";

    // One Store is one transaction. A later request must see the newly committed snapshot.
    ReviewCatalog? activeCatalog;
    ReviewCatalogHead? CatalogHead(Guid project)=>Load<ReviewCatalogHead>(CatalogPath(project));

    void CheckCatalogDigest(Guid project,string? supplied)
    {
        // Older clients are compatible only until the first managed catalog is installed.
        if(ReviewBindings.TryGetValue(project,out var binding) && binding.SelfDevelopment &&
           (supplied!=null || CatalogHead(project)!=null) && supplied!=Catalog(project).Digest)
            throw new Denied(409);
    }

    ReviewCatalog Catalog(Guid project)
    {
        if(activeCatalog!=null)return activeCatalog;
        var root=CatalogPath(project);
        var head=Load<ReviewCatalogHead>(root);
        return activeCatalog=head==null?ReviewCatalog.Bundled:ReadCatalog(root,head.Revision,head.Sha256);
    }

    ReviewCatalog ReadCatalog(string root,int revision,string digest)
    {
        var bytes=Load<byte[]>($"{root}/{revision}")??throw new Denied(409);
        var catalog=new ReviewCatalog(bytes);
        if(catalog.Digest!=digest)throw new Denied(409);
        return catalog;
    }

    void RequireCatalogAdmin(Guid project,Human actor)
    {
        if(!ReviewBindings.TryGetValue(project,out var binding) || !binding.SelfDevelopment ||
           !SystemAdmin(actor.Id))throw new Denied(403);
        Require(project,actor.Id,"manage");
        Require(project,actor.Id,"write");
        Require(project,actor.Id,"approve");
    }

    static object CatalogStatus(int revision,ReviewCatalog catalog)=>
        new { revision,sha256=catalog.Digest,numbers=catalog.Items.Keys.Order().ToArray() };

    public object ReviewCatalogStatus(Guid project,Human actor)
    {
        RequireCatalogAdmin(project,actor);
        return CatalogStatus(CatalogHead(project)?.Revision??0,Catalog(project));
    }

    public object UpdateReviewCatalog(Guid project,Human actor,ReviewCatalogUpdate input)
    {
        RequireCatalogAdmin(project,actor);
        var root=CatalogPath(project);
        int current=Load<ReviewCatalogHead>(root)?.Revision??0;
        if(Control(project).Stopped || current!=input.Revision)throw new Denied(409);
        if(!IsSha256(input.Sha256) || (input.Restore==null)==(input.Content==null))throw new Denied(400);
        var previous=Catalog(project);
        ReviewCatalog next;
        if(input.Restore is int restore)
        {
            if(restore<0 || restore>=current)throw new Denied(409);
            next=ReadCatalog(root,restore,input.Sha256);
        }
        else
        {
            next=new ReviewCatalog(input.Content!);
            if(next.Digest!=input.Sha256)throw new Denied(409);
            if((next.Items.Count<=previous.Items.Count && !(current==0 && next.Digest==previous.Digest)) ||
               previous.Items.Any(p=>!next.Items.TryGetValue(p.Key,out var row) || !p.Value.Matches(row)))
                throw new Denied(409);
            foreach(var row in next.Items.Values.Where(row=>!previous.Items.ContainsKey(row.Number)))
            {
                // Published keys must keep their meaning even after a rollback.
                if(row.Mode!="development")throw new Denied(422);
                var key=$"{root}/published/{row.Number}";
                if(Load<ReviewCatalogEntry>(key) is {} known && !known.Matches(row))throw new Denied(409);
                Save(key,row);
            }
        }
        if(current==0)Save($"{root}/0",previous.Bytes);
        int revision=checked(current+1);
        Save($"{root}/{revision}",next.Bytes);
        Save(root,new ReviewCatalogHead(revision,next.Digest));
        Log(project,actor.Id,input.Restore==null?"pmo.catalog":"pmo.restoreCatalog",project,
            $"v{revision} from={previous.Digest} sha256={next.Digest} count={next.Items.Count} restore={input.Restore}");
        return CatalogStatus(revision,next);
    }
}
