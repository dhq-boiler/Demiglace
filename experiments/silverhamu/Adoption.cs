using System.Collections.Concurrent;
using System.Diagnostics;
using SilverHamu;
using SilverHamu.Sql;

static partial class Network
{
    static void VerifyJobs(SilverHamuClient client)
    {
        var rows = Query(client, "SELECT id,actor FROM jobs WHERE id>0 ORDER BY id");
        if (rows.GetArrayLength() != 200) throw new Exception("unexpected job count");
        for (int i = 0; i < 200; i++)
            if (rows[i][0].GetProperty("Text").GetString() != (i + 1).ToString() ||
                rows[i][1].GetProperty("Text").GetString() != (i % 5 + 1).ToString())
                throw new Exception($"job mismatch {i + 1}");
    }

    static void ConcurrentRequests(SilverHamuClient control)
    {
        var retries = new ConcurrentBag<string>();
        var durations = new ConcurrentBag<double>();
        Race((client, actor) =>
        {
            for (int n = 0; n < 20; n++)
            {
                int key = 100 + n * 5 + actor;
                for (int replay = 0; replay < 2; replay++)
                {
                    var sw = Stopwatch.StartNew();
                    for (int attempt = 0; ; attempt++)
                    {
                        try
                        {
                            Query(client, $"INSERT INTO jobs VALUES ({key},{actor},0) ON CONFLICT(id) DO NOTHING");
                            break;
                        }
                        catch (SilverHamuServerException e) when ((e.Code is "sql_host_busy" or "conflict") && attempt < 50)
                        {
                            retries.Add(e.Code);
                            Thread.Sleep(Random.Shared.Next(20, 80) + Math.Min(750, 25 << Math.Min(5, attempt)));
                        }
                    }
                    if (replay == 0) durations.Add(sw.Elapsed.TotalMilliseconds);
                }
                Thread.Sleep(Random.Shared.Next(20, 80));
            }
        });
        VerifyJobs(control);
        Console.WriteLine($"PASS concurrent unique=100 replay=100 busy={retries.Count(x => x == "sql_host_busy")} conflict={retries.Count(x => x == "conflict")} first-write p95={durations.Order().ElementAt(94):F2}ms max={durations.Max():F2}ms");
        Query(control, "INSERT INTO steps VALUES (100001,1,1,'extra'); UPDATE steps SET actual='updated' WHERE id=99999; DELETE FROM steps WHERE id=100001");
    }
}

static class Adoption
{
    public static async Task WideRows(string path)
    {
        var extra = new string('x', 256);
        foreach (var mib in new[] { 128, 512 })
        {
            var file = $"{path}.{mib}";
            var limits = new NewDbms.NewDbmsResourceLimits(MaxRetainedBytes: (ulong)mib * 1024 * 1024);
            int committed = 0;
            using (var db = await SilverHamuSqlConnection.OpenAsync(file, limits, true))
            {
                await db.ExecuteAsync("""
                    CREATE TABLE issues (id INT PRIMARY KEY, project_id INT NOT NULL, title TEXT NOT NULL, state INT NOT NULL);
                    CREATE TABLE steps (id INT PRIMARY KEY, issue_id INT NOT NULL, step_no INT NOT NULL, actual TEXT NOT NULL);
                    CREATE TABLE jobs (id INT PRIMARY KEY, actor INT NOT NULL, state INT NOT NULL);
                    """);
                for (int start = 1; start <= 10000; start += 1000)
                {
                    var values = string.Join(",", Enumerable.Range(start, 1000).Select(i => $"({i},1,'不具合 {i}',{i % 4})"));
                    await db.ExecuteAsync($"INSERT INTO issues VALUES {values}");
                }
                try
                {
                    for (; committed < 100000; committed += 1000)
                    {
                        var values = string.Join(",", Enumerable.Range(committed + 1, 1000)
                            .Select(i => $"({i},{(i - 1) / 10 + 1},{(i - 1) % 10 + 1},'test step {i}{extra}')"));
                        await db.ExecuteAsync($"INSERT INTO steps VALUES {values}");
                    }
                }
                catch (SilverHamuRequestException e) when (mib == 128 && e.Resource == "max_retained_bytes")
                {
                    Console.WriteLine(e.Message);
                }
                Console.WriteLine($"budget={mib}MiB committed={committed} retained={db.GetResourceUsage().Current.RetainedBytes}");
            }
            using var reopened = await SilverHamuSqlConnection.OpenAsync(file, limits);
            var count = (await reopened.ExecuteAsync("SELECT COUNT(*) FROM steps"))[0].Rows.Single()[0].Display;
            if (count != committed.ToString()) throw new Exception("partial batch");
            Console.WriteLine($"verified reopened count={count}");
        }
    }

    public static async Task Verify(SilverHamuSqlConnection db, bool edited)
    {
        var usage = db.GetResourceUsage();
        Console.WriteLine($"retained={usage.Current.RetainedBytes}/{usage.Limits.MaxRetainedBytes}");
        async Task<string> Value(string sql) => (await db.ExecuteAsync(sql))[0].Rows.Single()[0].Display;
        if (await Value("SELECT COUNT(*) FROM issues") != "10000" ||
            await Value("SELECT COUNT(*) FROM steps") != "100000")
            throw new Exception("count");
        var rows = (await db.ExecuteAsync("SELECT id,issue_id,step_no,actual FROM steps ORDER BY id"))[0].Rows;
        if (rows.Count != 100000) throw new Exception("truncation");
        for (int i = 1; i <= rows.Count; i++)
        {
            var row = rows[i - 1];
            if (row[0].Display != i.ToString() || row[1].Display != ((i - 1) / 10 + 1).ToString() ||
                row[2].Display != ((i - 1) % 10 + 1).ToString() ||
                row[3].Display != (edited && i == 99999 ? "updated" : $"test step {i}"))
                throw new Exception($"step mismatch {i}");
        }
        var tail = (await db.ExecuteAsync("SELECT id FROM steps ORDER BY id OFFSET 99998 ROWS FETCH NEXT 2 ROWS ONLY"))[0].Rows;
        if (tail.Count != 2 || tail[0][0].Display != "99999" || tail[1][0].Display != "100000")
            throw new Exception("tail");
        Console.WriteLine($"PASS 100000 rows all fields and tail, edited={edited}");
    }

    public static async Task Run(string mode, string path)
    {
        if (mode == "budget")
        {
            using (var tiny = await SilverHamuSqlConnection.OpenAsync(path, new NewDbms.NewDbmsResourceLimits(MaxRetainedBytes: 64), true))
            {
                try { await tiny.ExecuteAsync("CREATE TABLE missing(id INT)"); throw new Exception("budget ignored"); }
                catch (SilverHamuRequestException ex) when (ex.Resource == "max_retained_bytes") { Console.WriteLine(ex.Message); }
            }
            using var reopened = await SilverHamuSqlConnection.OpenAsync(path);
            if ((await reopened.GetTablesAsync()).Count != 0) throw new Exception("partial write");
            Console.WriteLine("PASS budget diagnostic and atomicity");
            return;
        }
        if (mode == "edit")
        {
            using var db = await SilverHamuSqlConnection.OpenAsync(path);
            await Verify(db, false);
            await db.ExecuteAsync("INSERT INTO steps VALUES (100001,1,1,'extra'); UPDATE steps SET actual='updated' WHERE id=99999; DELETE FROM steps WHERE id=100001");
        }
        using (var db = await SilverHamuSqlConnection.OpenAsync(path))
        {
            await Verify(db, true);
            await db.BackupAsync(path + ".bak");
        }
        await SilverHamuSqlConnection.RestoreAsync(path + ".bak", path + ".restored");
        using var copy = await SilverHamuSqlConnection.OpenAsync(path + ".restored");
        await Verify(copy, true);
        Console.WriteLine("PASS restore");
    }
}
