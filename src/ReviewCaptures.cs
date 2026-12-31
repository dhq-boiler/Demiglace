using System.Text.Json;
using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record CheckImage(int Width, int Height, byte[] Pixels, bool Masked);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record CheckRows(string Table, string Where, string EqualsValue, int Expected, int Actual,
    string[] Columns, string[][] Rows);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record CheckCapture(string Key, CheckImage? Image, CheckRows? Table);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record CheckPacket(int Revision, int Sequence, bool Synthetic, CheckCapture[] Items);
record CheckArchive(Guid Project, Guid Issue, Guid Request, string Report, CheckPacket Packet);
record CheckFile(Guid Id, string Digest, Guid Request, string[] Keys);

sealed partial class Store
{
    const string CheckFileKind = "review-proof";
    static string CaptureKey(Guid project, Guid issue, int sequence) => $"{ReviewRoot(project,issue)}/{sequence}/proof";

    static bool CheckValue(string column, string? value) => column switch
    {
        "number" or "revision" or "attempt" or "count" or "position" => value is { Length: >0 and <=6 } &&
            value.All(char.IsAsciiDigit) && (value.Length==1 || value[0]!='0'),
        "active" or "stored" => value is "true" or "false",
        "state" => value is "open" or "working" or "review" or "done" or "queued" or "synced" or "cancelled",
        "type" => value is "task" or "bug" or "feature" or "request",
        "result" => value is "pass" or "fail" or "inconclusive",
        _ => false
    };

    static void ValidateCapture(CheckCapture item, ReviewFinding finding)
    {
        if(item.Image==null && item.Table==null) throw new Denied(400);
        if(item.Image is {} image && (!image.Masked || image.Width is <1 or >1024 || image.Height is <1 or >720 ||
            image.Pixels==null || image.Pixels.Length!=image.Width*image.Height)) throw new Denied(400);
        if(item.Table is not {} table)return;
        if(table.Table is not ("issues" or "attempts" or "records" or "checks") ||
            !CheckValue(table.Where,table.EqualsValue) ||
            table.Actual is <0 or >999999 || table.Expected is <0 or >999999 ||
            table.Columns is not {Length:>0 and <=6} || table.Columns.Distinct().Count()!=table.Columns.Length ||
            table.Columns.Any(c=>c is not ("number" or "revision" or "attempt" or "count" or "position" or
                "active" or "stored" or "state" or "type" or "result")) ||
            table.Rows==null || table.Rows.Length!=Math.Min(10,table.Actual)) throw new Denied(400);
        int predicate=Array.IndexOf(table.Columns,table.Where);
        foreach(var row in table.Rows)
            if(row==null || row.Length!=table.Columns.Length || row.Where((v,i)=>!CheckValue(table.Columns[i],v)).Any() ||
                predicate>=0 && row[predicate]!=table.EqualsValue) throw new Denied(400);
        if(table.Actual!=table.Expected && finding.Status=="pass") throw new Denied(400);
    }

    void RecordCaptures(Guid project, Guid issue, ReviewRequest request, Guid actor, CheckPacket packet)
    {
        if(request.Revision!=packet.Revision || request.Sequence!=packet.Sequence)throw new Denied(409);
        if(request.Response is not {Findings:{} findings} response || !packet.Synthetic ||
            packet.Items is not {Length:>0 and <=12}) throw new Denied(400);
        var keys=new HashSet<string>();
        foreach(var capture in packet.Items)
        {
            if(capture==null || !keys.Add(capture.Key) || capture.Key=="assessment" ||
                findings.FirstOrDefault(f=>f.Key==capture.Key) is not {} found) throw new Denied(400);
            ValidateCapture(capture,found);
        }
        var key=CaptureKey(project,issue,request.Sequence);
        if(Load<CheckFile>(key)!=null) throw new Denied(409);
        var bytes=JsonSerializer.SerializeToUtf8Bytes(new CheckArchive(project,issue,request.Id,response.Digest,packet));
        var rules=Rules(project);
        if(bytes.Length>640*1024 || Used(project)+bytes.Length>rules.QuotaBytes) throw new Denied(413);
        var file=Guid.NewGuid();
        var meta=new Attachment(CheckFileKind,Hash(bytes),bytes.Length,
            rules.RetentionSeconds is int ttl?response.At.AddSeconds(ttl):null,Category:"unknown");
        Register(project,file,meta);
        Vault.Seal(project,file,meta,bytes);
        Save(key,new CheckFile(file,meta.Digest,request.Id,keys.ToArray()));
        Log(project,actor,"recheck.proof",issue,$"{request.Id} {request.Sequence} {meta.Digest}");
    }

    public object ReadCapture(Guid project, Guid issue, Guid actor, int sequence, int index, Guid requestId)
    {
        var grant=Require(project,actor,"read").Members[actor];
        if(!grant.CanRead("file"))throw new Denied(403);
        var current=GetIssue(project,issue);
        var root=ReviewRoot(project,issue);
        if(sequence<1 || sequence>Count(root))throw new Denied(404);
        var request=RequestAt(root,sequence);
        if(request.Id!=requestId || request.Response is not {Findings:{} findings} response ||
            index<0 || index>=findings.Length)throw new Denied(404);
        var key=findings[index].Key;
        var info=new {current.Number,request.Revision,request.Sequence,key,request.Id,response.At};
        var file=Load<CheckFile>(CaptureKey(project,issue,sequence));
        if(file==null || !file.Keys.Contains(key))return new {info,status="missing"};
        var meta=Meta(project,file.Id);
        if(file.Request!=request.Id || meta.Digest!=file.Digest || meta.Kind!=CheckFileKind)throw new Denied(503);
        if(meta.Expired) return new {info,status="expired",meta.Expires};
        if(meta.DeletedAt!=null || meta.DeleteReason!=null)return new {info,status="removed"};
        var bytes=Vault.Open(project,file.Id,meta);
        if(Hash(bytes)!=file.Digest)throw new Denied(503);
        var data=JsonSerializer.Deserialize<CheckArchive>(bytes);
        if(data==null || data.Request!=request.Id || data.Issue!=issue || data.Project!=project ||
            data.Report!=response.Digest || data.Packet.Revision!=request.Revision ||
            data.Packet.Sequence!=sequence)throw new Denied(503);
        var capture=data.Packet.Items.SingleOrDefault(c=>c.Key==key);
        if(capture==null)return new {info,status="missing"};
        Log(project,actor,"recheck.proof.read",issue,$"{request.Id} {index}");
        return new {info,status="available",capture.Image,capture.Table,meta.Expires,meta.ProtectUntil};
    }
}
