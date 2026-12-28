using System.Buffers.Binary;
using System.Security.Cryptography;
using System.Text;

record MovieInput(byte[]? Data=null,string? Reason=null,int DurationMs=0,int? StepMs=null);
record Movie(Guid? File,string? Reason,int DurationMs,int? StepMs);

sealed partial class Store
{
    static string MovieKey(Guid run)=>$"movie/{run}";

    record KitMovieReceipt(Guid Run,string Sha256,long Bytes,int DurationMs,int StepMs,
        [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
        string? Reason);

    static bool StorageError(Exception error) =>
        error is IOException or InvalidDataException or UnauthorizedAccessException or CryptographicException;

    static bool ReadBack(Guid project,Guid file,Attachment meta)
    {
        try
        {
            var data=Vault.Open(project,file,meta);
            return data.Length==meta.Bytes && Hash(data)==meta.Digest;
        }
        catch(Exception error) when(StorageError(error)) { return false; }
    }

    KitMovieReceipt? ReadKitMovie(Guid project,Guid run,Movie? movie,string variant)
    {
        if(movie is not {File:Guid file,StepMs:int step} || movie.Reason!=(variant=="Exit"?"interrupted":null)) return null;
        var meta=Load<Attachment>($"file/{project}/{file}");
        if(meta is not {Kind:"video",DeleteReason:null,DeletedAt:null,Expired:false,Bytes:>0 and <=1048576})
            return null;
        if(!ReadBack(project,file,meta) || meta.Expired) return null;
        return new(run,meta.Digest.ToLowerInvariant(),meta.Bytes,movie.DurationMs,step,movie.Reason);
    }

    static bool SilentMp4(byte[] bytes)
    {
        ReadOnlySpan<byte> data=bytes;
        bool header=false,media=false,track=false;
        while(data.Length>=8)
        {
            var size=BinaryPrimitives.ReadUInt32BigEndian(data);
            if(size<8 || size>data.Length) return false;
            var type=Encoding.ASCII.GetString(data[4..8]);
            if(!header && type!="ftyp") return false;
            if(type=="ftyp") header=true;
            if(type=="moov")
            {
                var info=data[8..(int)size];
                var first=info.IndexOf("trak"u8);
                if(track || first<0 || info[(first+4)..].IndexOf("trak"u8)>=0 ||
                    info.IndexOf("vide"u8)<0 || info.IndexOf("avc1"u8)<0 || info.IndexOf("soun"u8)>=0)
                    return false;
                track=true;
            }
            if(type=="mdat" && size>8) media=true;
            data=data[(int)size..];
        }
        return header && track && media && data.IsEmpty;
    }

    void SaveMovie(ReplayBatch b,ReplayRun run,MovieInput input)
    {
        var key=MovieKey(run.Id);
        if(Load<Movie>(key)!=null || Published(RecipeKey(b.Project,b.Issue),b.Version)
            .Recipe.Environment.Recording!=true) throw new Denied(409);
        if(input.Data==null)
        {
            if(input.Reason is not ("capture" or "unavailable" or "size" or "encode" or "upload"))
                throw new Denied(400);
            Save(key,new Movie(null,input.Reason,0,null));
            return;
        }
        if(input.Data.Length>1048576 || input.DurationMs is <1 or >30000 ||
            input.StepMs is <0 || input.StepMs>=input.DurationMs ||
            input.Reason is not (null or "interrupted" or "gap" or "limit") ||
            (input.Reason==null && (input.StepMs==null || run.Execution!="completed")) ||
            !SilentMp4(input.Data)) throw new Denied(400);
        var policy=Rules(b.Project);
        if(Used(b.Project)+input.Data.Length>policy.QuotaBytes)
        {
            Save(key,new Movie(null,"quota",0,null));
            return;
        }
        var file=Guid.NewGuid();
        var meta=new Attachment("video",Hash(input.Data),input.Data.Length,
            policy.RetentionSeconds is int ttl?DateTimeOffset.UtcNow.AddSeconds(ttl):null,Category:"video");
        Vault.Seal(b.Project,file,meta,input.Data);
        Register(b.Project,file,meta);
        Connect(b.Project,RefOf("replay_run",run.Id),IndexNode(b.Project,RefOf("video",file),meta.Digest,file:file),"captures");
        Save(key,new Movie(file,input.Reason,input.DurationMs,input.StepMs));
        Log(b.Project,null,"video.seal",run.Id,$"{file} {input.Reason??"complete"}");
    }

    object MovieInfo(Guid project,Grant grant,ReplayRun run,Recipe recipe)
    {
        var offscreen=SaveFixture.IsLayout(recipe);
        var movie=Load<Movie>(MovieKey(run.Id));
        if(movie?.File is not Guid file)
            return new {run.Id,reason=movie?.Reason??(recipe.Environment.Recording!=true?"disabled":
                run.Phase=="finished" || run.Cleanup=="unknown"?"absent":"pending"),available=false};
        var meta=Meta(project,file);
        bool permitted=grant.CanRead("video");
        bool blocked=meta.Expired || meta.DeleteReason!=null;
        // Avoid decrypting every completed recording when the queue is polled.
        bool unreadable=permitted && !blocked && (!File.Exists(Vault.PathFor(project,file)) ||
            (run.Collection=="missing" && !ReadBack(project,file,meta)));
        return new {run.Id,offscreen,movie.DurationMs,movie.StepMs,movie.Reason,meta.Expires,meta.ProtectUntil,
            meta.DeletedAt,meta.Expired,deleted=meta.DeleteReason!=null,
            deletionReason=permitted?meta.DeleteReason:null,unreadable,available=permitted && !blocked && !unreadable,
            file=permitted || grant.Allows("environment")?(Guid?)file:null};
    }

    public byte[] PlayMovie(Guid project,Guid issue,int version,Guid batch,Guid run,Guid actor)
    {
        Require(project,actor,"read");
        var b=Batch(batch);
        if(b.Project!=project || b.Issue!=issue || b.Version!=version || b.Runs.All(r=>r.Id!=run) ||
            Load<Movie>(MovieKey(run))?.File is not Guid file) throw new Denied(404);
        try { return Download(project,actor,file); }
        catch(Exception error) when(StorageError(error)) { throw new Denied(503); }
    }
}
