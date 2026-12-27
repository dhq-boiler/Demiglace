using System.Text;

sealed partial class Store
{
    IEnumerable<string> Keys(string prefix)
    {
        var start = Convert.ToHexString(Key(prefix+"/"));
        var end = Convert.ToHexString(Key(prefix+"0"));
        string? after = null;
        do
        {
            var page = db.Request(new { op="scan",start,end,after,rows=64,bytes=524288 });
            foreach (var row in page.GetProperty("rows").EnumerateArray())
                yield return Encoding.UTF8.GetString(Convert.FromHexString(row[0].GetString()!))[Key("").Length..];
            after = page.GetProperty("next_after").GetString();
        } while (after != null);
    }

    public void VerifySnapshot()
    {
        Usage();
        var checks = Sql("SELECT digest FROM storage_checks WHERE id=1");
        if (checks.GetArrayLength()!=1 || Cell(checks[0],0)!=Hash(File.ReadAllBytes("/evidence/check.bin")))
            throw new InvalidDataException("Evidence marker mismatch");
        db.BeginRead();
        if (Load<string>("vault")!=Vault.Fingerprint) throw new InvalidDataException("Vault mismatch");
        foreach(var key in Keys("kit-revoked"))
        {
            var record=Load<KitRevocation>(key);
            if(record?.Fingerprint is not {Length:64} pin || !pin.All(char.IsAsciiHexDigit) ||
                key!=RevokedKitPrefix+pin.ToUpperInvariant() || pin!=pin.ToUpperInvariant() ||
                record.Actor==Guid.Empty || record.RevokedAt==default)
                throw new InvalidDataException("Invalid Windows Kit revocation");
        }
        int projects=0, files=0;
        foreach (var key in Keys("project"))
        {
            var p = Load<Project>(key)!;
            if (key!=$"project/{p.Id}" || !HasManager(p)) throw new InvalidDataException("Invalid project");
            var head=Head(p.Id);
            VerifyInvoiceHistory(p.Id,VerifiedJournal(p.Id,head,head.Sequence));
            foreach (var (user,grant) in p.Members)
                if (Load<Human>("user/"+grant.Name)?.Id!=user || !Index(user).Contains(p.Id))
                    throw new InvalidDataException("Membership mismatch");
            var inventory = $"inventory/{p.Id}";
            long used=0;
            var count=Count(inventory);
            for(int n=1;n<=count;n++)
            {
                var file=Guid.Parse(Load<string>($"{inventory}/{n}")!);
                var meta=Meta(p.Id,file);
                if(meta.DeletedAt!=null) continue;
                used+=meta.Bytes;
                if(meta.DeleteReason!=null || meta.Expired) continue;
                var data=Vault.Open(p.Id,file,meta);
                if(data.Length!=meta.Bytes || Hash(data)!=meta.Digest)
                    throw new InvalidDataException("Evidence hash mismatch");
                files++;
            }
            if(used!=Used(p.Id)) throw new InvalidDataException("Inventory mismatch");
            projects++;
        }
        db.Rollback();
        Console.WriteLine($"Verified {projects} projects and {files} live attachments");
    }
}
