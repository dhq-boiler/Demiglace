using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text.Json;
using SilverHamu;

static partial class Network
{
    static SilverHamuClient Connect() => SilverHamuClient.ConnectToken("127.0.0.1", 7400, File.ReadAllText("/tmp/token").Trim(), TimeSpan.FromSeconds(60));
    static JsonElement Query(SilverHamuClient c, string sql) => c.Request(new { op = "sql", sql }).GetProperty("results")[0].GetProperty("Rows");
    static string Value(SilverHamuClient c, string sql) => Query(c, sql)[0][0].GetProperty("Text").GetString()!;
    public static void Run(string mode)
    {
        using var control = Connect();
        var issues = Value(control, "SELECT COUNT(*) FROM issues");
        Console.WriteLine("issues=" + issues);
        if (issues != "10000") throw new Exception("issue count");
        if (mode == "concurrent") { ConcurrentRequests(control); return; }
        if (mode == "pending")
        {
            Query(control, "BEGIN; INSERT INTO jobs VALUES (9999,1,0)");
            if (Value(control, "SELECT COUNT(*) FROM jobs WHERE id=9999") != "1")
                throw new Exception("missing uncommitted job");
            Console.WriteLine("PENDING");
            Thread.Sleep(TimeSpan.FromMinutes(1));
            throw new TimeoutException("server not stopped");
        }
        if (mode == "recovered")
        {
            VerifyJobs(control);
            if (Value(control, "SELECT COUNT(*) FROM steps") != "100000" ||
                Value(control, "SELECT actual FROM steps WHERE id=99999") != "updated")
                throw new Exception("recovery");
            Console.WriteLine("PASS server recovery");
            return;
        }
        if (mode == "split")
        {
            for (int part = 0; part < 5; part++)
            {
                string table = $"history_{part}";
                Query(control, $"CREATE TABLE {table} (id INT PRIMARY KEY,issue_id INT NOT NULL,step_no INT NOT NULL,actual TEXT NOT NULL)");
                for (int i = 1; i <= 20000; i += 1000)
                {
                    int start = part * 20000 + i;
                    string values = string.Join(",", Enumerable.Range(start, 1000).Select(j => $"({j},{(j - 1) / 10 + 1},{(j - 1) % 10 + 1},'test step {j}')"));
                    Query(control, $"INSERT INTO {table} VALUES {values}");
                }
                Console.WriteLine($"{table} " + Value(control, $"SELECT COUNT(*) FROM {table}"));
            }
            return;
        }
        if (mode == "verify")
        {
            for (int part = 0; part < 5; part++)
            {
                var count = Value(control, $"SELECT COUNT(*) FROM history_{part}");
                if (count != "20000") throw new Exception(count);
                for (int offset = 0; offset < 20000; offset += 4000)
                {
                    int id = part * 20000 + offset;
                    var rows = Query(control, $"SELECT id,issue_id,step_no,actual FROM history_{part} ORDER BY id OFFSET {offset} ROWS FETCH NEXT 4000 ROWS ONLY");
                    if (rows.GetArrayLength() != 4000) throw new Exception("short page");
                    foreach (var row in rows.EnumerateArray())
                    {
                        id++;
                        string? Field(int index) => row[index].GetProperty("Text").GetString();
                        if (Field(0) != id.ToString() || Field(1) != ((id - 1) / 10 + 1).ToString() ||
                            Field(2) != ((id - 1) % 10 + 1).ToString() || Field(3) != $"test step {id}")
                            throw new Exception($"mismatch at {id}");
                    }
                }
                Console.WriteLine($"verified history_{part}");
            }
            if (Value(control, "SELECT COUNT(*) FROM jobs") != "101") throw new Exception("jobs");
            Console.WriteLine("PASS 100000");
            return;
        }
        if (mode == "queue")
        {
            Query(control, "INSERT INTO jobs VALUES (0,0,0)");
            int winners = 0;
            Race((c, id) =>
            {
                try
                {
                    Query(c, "BEGIN");
                    var rows = Query(c, "SELECT id FROM jobs WHERE id=0 AND state=0 FOR UPDATE");
                    if (rows.GetArrayLength() == 0) { Query(c, "ROLLBACK"); return; }
                    Thread.Sleep(200);
                    Query(c, $"UPDATE jobs SET state=1,actor={id} WHERE id=0");
                    Query(c, "COMMIT");
                    Interlocked.Increment(ref winners);
                }
                catch (SilverHamuServerException e) { Console.WriteLine(e.Code); }
            });
            var owner = Value(control, "SELECT actor FROM jobs WHERE id=0");
            Console.WriteLine($"winners={winners} owner={owner}");
            if (winners != 1 || owner == "0") throw new Exception("claim");
            Query(control, "BEGIN");
            var retry = Query(control, "SELECT id FROM jobs WHERE id=0 AND state=0 FOR UPDATE");
            Query(control, "ROLLBACK");
            if (retry.GetArrayLength() != 0) throw new Exception("claimed twice");
            Console.WriteLine("PASS no second claim");
            return;
        }
        if (mode != "load") throw new ArgumentException();
        using var slots = new SemaphoreSlim(4);
        using var writer = new SemaphoreSlim(1);
        JsonElement Limited(SilverHamuClient client, string sql)
        {
            slots.Wait();
            try { return Query(client, sql); }
            finally { slots.Release(); }
        }
        var reads = new ConcurrentBag<double>();
        var writes = new ConcurrentBag<double>();
        var errors = new ConcurrentBag<string>();
        Race((c, id) =>
        {
            for (int i = 0; i < 20; i++)
            {
                var sw = Stopwatch.StartNew();
                var rows = Limited(c, $"SELECT id,title FROM issues WHERE project_id=1 ORDER BY id DESC OFFSET {50 * i} ROWS FETCH NEXT 50 ROWS ONLY");
                reads.Add(sw.Elapsed.TotalMilliseconds);
                if (rows.GetArrayLength() != 50 || rows[0][0].GetProperty("Text").GetString() != (10000 - i * 50).ToString()) throw new Exception("paging");
                sw.Restart();
                try
                {
                    writer.Wait();
                    try { Limited(c, $"INSERT INTO jobs VALUES ({i * 5 + id},{id},0)"); }
                    finally { writer.Release(); }
                    writes.Add(sw.Elapsed.TotalMilliseconds);
                }
                catch (SilverHamuServerException e) { errors.Add(e.Code); }
            }
        });
        foreach (var sample in new[] { reads, writes })
            Console.WriteLine($"n={sample.Count} p95={sample.Order().ElementAtOrDefault((int)Math.Ceiling(.95 * sample.Count) - 1):F2}ms");
        foreach (var group in errors.GroupBy(e => e)) Console.WriteLine($"{group.Key} {group.Count()}");
        var saved = Value(control, "SELECT COUNT(*) FROM jobs WHERE id>0");
        Console.WriteLine($"saved={saved}");
        if (saved != "100" || !errors.IsEmpty) Environment.ExitCode = 2;
    }
    static void Race(Action<SilverHamuClient, int> run)
    {
        using var gate = new Barrier(5);
        Task.WaitAll(Enumerable.Range(1, 5).Select(id => Task.Run(() =>
        {
            using var c = Connect();
            if (!gate.SignalAndWait(TimeSpan.FromSeconds(30))) throw new TimeoutException();
            run(c, id);
        })).ToArray());
    }
}
