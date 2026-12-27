using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using SilverHamu;

sealed partial class Store : IDisposable
{
    readonly SilverHamuClient db = SilverHamuClient.ConnectToken("127.0.0.1", 7400,
        File.ReadAllText("/keys/token").Trim(), TimeSpan.FromSeconds(4));

    static readonly string[] migrations = [
        "CREATE TABLE storage_checks (id int PRIMARY KEY, digest text NOT NULL)",
        "CREATE TABLE worker_checks (id int PRIMARY KEY, checked_at text NOT NULL)"
    ];

    JsonElement Sql(string sql) => db.Request(new { op = "sql", sql })
        .GetProperty("results")[0].GetProperty("Rows");

    static string Cell(JsonElement row, int index) => row[index].GetProperty("Text").GetString()!;
    static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes));

    int Version()
    {
        var rows = Sql("SELECT seq, digest FROM schema_history ORDER BY seq");
        int count = 0;
        foreach (var row in rows.EnumerateArray())
        {
            if (count >= migrations.Length || Cell(row, 0) != (count+1).ToString() ||
                Cell(row, 1) != Hash(Encoding.UTF8.GetBytes(migrations[count])))
                throw new InvalidDataException("Unsupported or modified migration");
            count++;
        }
        return count;
    }

    public void Migrate(int? target = null)
    {
        Sql("CREATE TABLE IF NOT EXISTS schema_history (seq int PRIMARY KEY, digest text NOT NULL)");
        for (int n = Version(); n < (target ?? migrations.Length); n++)
        {
            var digest = Hash(Encoding.UTF8.GetBytes(migrations[n]));
            Sql($"BEGIN; {migrations[n]}; INSERT INTO schema_history VALUES ({n+1},'{digest}'); COMMIT");
            Console.WriteLine($"Applied migration {n+1}");
        }
    }

    public (long Used, long Limit) Usage()
    {
        if (Version() != migrations.Length) throw new InvalidDataException("Migration pending");
        var usage = db.Request(new { op = "demiglace_usage" });
        return (usage.GetProperty("retained").GetInt64(), usage.GetProperty("limit").GetInt64());
    }

    public void VerifyEvidence()
    {
        const string path = "/evidence/check.bin";
        var rows = Sql("SELECT digest FROM storage_checks WHERE id=1");
        if (rows.GetArrayLength() == 0)
        {
            if (!File.Exists(path))
            {
                File.WriteAllBytes(path+".tmp", RandomNumberGenerator.GetBytes(32));
                File.Move(path+".tmp", path);
            }
            Sql($"INSERT INTO storage_checks VALUES (1,'{Hash(File.ReadAllBytes(path))}')");
        }
        else if (Hash(File.ReadAllBytes(path)) != Cell(rows[0], 0))
            throw new InvalidDataException("Evidence checksum mismatch");
    }

    public void Check()
    {
        var (used, limit) = Usage();
        if (used >= limit * .8) Console.Error.WriteLine($"Retention warning {used}/{limit}");
        VerifyEvidence();
        var now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        Sql($"BEGIN; DELETE FROM worker_checks WHERE id=1; INSERT INTO worker_checks VALUES (1,'{now}'); COMMIT");
    }

    public bool Recent()
    {
        var rows = Sql("SELECT checked_at FROM worker_checks WHERE id=1");
        return rows.GetArrayLength() == 1 &&
            DateTimeOffset.UtcNow.ToUnixTimeSeconds() - long.Parse(Cell(rows[0],0)) is >= 0 and < 75;
    }

    public void Dispose() => db.Dispose();
}

