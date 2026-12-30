record Policy(long QuotaBytes=1073741824, int? RetentionSeconds=null,
    string? Destination=null, string[]? Categories=null, int Revision=0);
record Lifecycle(DateTimeOffset? Until=null, string? Reason=null);
record Usage(long Bytes);
record SweepItem(Guid Project, Guid File, DateTimeOffset Due);

sealed partial class Store
{
    static readonly string[] Categories = ["source","image","log","variables","audio","video"];
    Policy Rules(Guid id) => Load<Policy>($"policy/{id}") ?? new Policy();
    long Used(Guid id) => Load<Usage>($"used/{id}")?.Bytes ?? 0;
    Attachment Meta(Guid id,Guid file) => Load<Attachment>($"file/{id}/{file}") ?? throw new Denied(404);
    List<SweepItem> Schedule() => Load<List<SweepItem>>("expiry") ?? [];

    void SetMeta(Guid id, Guid file, Attachment m)
    {
        Save($"file/{id}/{file}",m);
        var queue = Schedule();
        queue.RemoveAll(x=>x.Project==id && x.File==file);
        if (m.DeletedAt == null && (m.Expires != null || m.DeleteReason != null))
        {
            var due = m.DeleteReason != null ? DateTimeOffset.MinValue :
                m.ProtectUntil > m.Expires ? m.ProtectUntil!.Value : m.Expires!.Value;
            queue.Add(new(id,file,due));
        }
        Save("expiry",queue);
    }

    void Register(Guid id, Guid file, Attachment m)
    {
        var key = $"inventory/{id}";
        var n = checked(Count(key)+1);
        Save($"{key}/{n}",file.ToString());
        Save(key,new IssueCount(n));
        Save($"used/{id}",new Usage(Used(id)+m.Bytes));
        SetMeta(id,file,m);
        if(m.Kind is "normal" or "file" or "log" or "video")IndexNode(id,RefOf("evidence",file),m.Digest,file:file);
    }

    public void UpgradeAttachments()
    {
        db.Begin();
        var fingerprint = Load<string>("vault");
        if (fingerprint != null && fingerprint != Vault.Fingerprint)
            throw new InvalidDataException("Restore original vault volume before starting");
        if (fingerprint == null) Save("vault",Vault.Fingerprint);
        db.Commit();
        foreach (var path in Directory.EnumerateFiles("/attachments"))
        {
            var name = Path.GetFileName(path);
            if (name.Length != 73 || name[36]!='-' || !Guid.TryParseExact(name[..36],"D",out var id)
                || !Guid.TryParseExact(name[37..],"D",out var file)) continue;
            db.Begin();
            var m = Load<Attachment>($"file/{id}/{file}");
            if (m is {Bytes:0})
            {
                var bytes = File.ReadAllBytes(path);
                if (Hash(bytes)==m.Digest) Vault.Seal(id,file,m,bytes,true);
                // A restart can occur between the atomic file replacement and the DB commit.
                var plain = Vault.Open(id,file,m);
                if (Hash(plain)!=m.Digest) throw new InvalidDataException("Legacy attachment mismatch");
                Register(id,file,m with { Bytes=plain.Length });
            }
            db.Commit();
        }
    }

    public Guid Attach(Guid id, Guid actor, string kind, byte[] data, string? category=null)
    {
        Require(id, actor, "write");
        if (kind != "normal" && !Kinds.Contains(kind)) throw new Denied(400);
        category ??= kind is "log" or "video" ? kind : "unknown";
        if (category != "unknown" && !Categories.Contains(category) ||
            (kind is "log" or "video" && category != kind)) throw new Denied(400);
        var policy=Rules(id);
        if (Used(id)+data.Length > policy.QuotaBytes) throw new Denied(413);
        var file = Guid.NewGuid();
        var m = new Attachment(kind,Hash(data),data.Length,
            policy.RetentionSeconds is int ttl ? DateTimeOffset.UtcNow.AddSeconds(ttl) : null,
            Category:category);
        Register(id,file,m);
        Vault.Seal(id,file,m,data);
        Log(id,actor,"file.create",file,kind);
        return file;
    }

    public byte[] Download(Guid id, Guid actor, Guid file)
    {
        var p = Require(id,actor,"read");
        var m = Meta(id,file);
        if (!p.Members[actor].CanRead(m.Kind)) throw new Denied(403);
        if (m.DeleteReason != null || m.Expired) throw new Denied(410);
        var data = Vault.Open(id,file,m);
        if (Hash(data)!=m.Digest) throw new Denied(503);
        Log(id,actor,"file.read",file);
        return data;
    }

    public object Inventory(Guid id, Guid actor)
    {
        Require(id,actor,"environment");
        var key = $"inventory/{id}";
        var files = new List<object>();
        for (int i=Count(key);i>0;i--)
        {
            var file = Guid.Parse(Load<string>($"{key}/{i}")!);
            var m = Meta(id,file);
            files.Add(new { file, m.Bytes,m.Expires,m.ProtectUntil,m.DeleteReason,m.DeletedAt,m.DeletedBy,
                blocked=m.Expired || m.DeleteReason!=null });
        }
        return new { policy=Rules(id), used=Used(id), files };
    }

    public Policy Configure(Guid id, Guid actor, Policy policy)
    {
        Require(id,actor,"environment");
        if (policy.Revision != Rules(id).Revision) throw new Denied(409);
        if (policy.QuotaBytes < Math.Max(1,Used(id)) || policy.QuotaBytes>1099511627776 ||
            policy.RetentionSeconds is <60 or >315360000 ||
            policy.Categories is {Length:>6} || policy.Categories?.Except(Categories).Any()==true ||
            (policy.Destination!=null && (!Uri.TryCreate(policy.Destination,UriKind.Absolute,out var dest) ||
              dest.Scheme!="https" || dest.UserInfo!="" || dest.Query!="" || dest.Fragment!="" ||
              policy.Destination.Length>256))) throw new Denied(400);
        var next=policy with { Revision=policy.Revision+1 };
        Save($"policy/{id}",next);
        Save($"policyHistory/{id}/{next.Revision}",new {actor,at=DateTimeOffset.UtcNow,next});
        Log(id,actor,"policy.change",id,$"v{next.Revision}");
        return next;
    }

    public void Manage(Guid id, Guid actor, Guid file, Lifecycle input)
    {
        Require(id,actor,"environment");
        var m=Meta(id,file);
        var now=DateTimeOffset.UtcNow;
        if (m.DeleteReason!=null || m.Expired) throw new Denied(410);
        if (input.Until is DateTimeOffset until)
        {
            if (input.Reason!=null || until<=now || until<=m.ProtectUntil ||
                until>now.AddYears(10)) throw new Denied(400);
            Log(id,actor,"file.protect",file,until.ToString("O"));
            SetMeta(id,file,m with {ProtectUntil=until.ToUniversalTime()});
            Save($"protection/{id}/{file}/{until.UtcTicks}",new {actor,now,until});
            return;
        }
        if (string.IsNullOrWhiteSpace(input.Reason) || input.Reason.Length>300) throw new Denied(400);
        if (m.ProtectUntil>now) throw new Denied(409);
        Log(id,actor,"file.deleteRequest",file);
        SetMeta(id,file,m with {DeleteReason=input.Reason.Trim(),DeletedBy=actor});
    }

    public void Sweep()
    {
        db.Begin();
        var due=Schedule().Where(x=>x.Due<=DateTimeOffset.UtcNow).ToArray();
        db.Rollback();
        foreach (var x in due)
        {
            db.Begin();
            var m=Meta(x.Project,x.File);
            if (m.DeletedAt!=null || (!m.Expired && m.DeleteReason==null)) { db.Rollback(); continue; }
            try { File.Delete(Vault.PathFor(x.Project,x.File)); }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException)
            {
                db.Rollback();
                Console.Error.WriteLine("Evidence deletion pending retry");
                continue;
            }
            Log(x.Project,null,"file.delete",x.File);
            SetMeta(x.Project,x.File,m with {DeleteReason=m.DeleteReason??"保存期限満了",DeletedAt=DateTimeOffset.UtcNow});
            Save($"used/{x.Project}",new Usage(Used(x.Project)-m.Bytes));
            db.Commit();
        }
    }
}

sealed class RetentionService : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken token)
    {
        while (!token.IsCancellationRequested)
        {
            await AccessApi.Gate.WaitAsync(token);
            try { using var store=new Store(); store.Sweep(); store.CheckQueue(); }
            catch (Exception error) { Console.Error.WriteLine($"Retention retry: {error.GetType().Name}"); }
            try { using var reviews=new Store(); reviews.CheckReviewStages(); }
            catch (Exception error) { Console.Error.WriteLine($"Review retry: {error.GetType().Name}"); }
            try { using var monitor=new Store(); monitor.CheckMonitorSilence(); }
            catch (Exception error) { Console.Error.WriteLine($"Monitor retry: {error.GetType().Name}"); }
            finally { AccessApi.Gate.Release(); }
            await Task.Delay(5000,token);
        }
    }
}
