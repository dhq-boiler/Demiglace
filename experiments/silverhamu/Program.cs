using System.Diagnostics;
using SilverHamu.Sql;

if (args[0] == "tcp") { Network.Run(args[1]); return; }
var path = Path.GetFullPath(args[1]);
if (args[0] == "wide")
{
    await Adoption.WideRows(path);
    return;
}
if (args[0] is "budget" or "edit" or "recovered") { await Adoption.Run(args[0], path); return; }
if (args[0] == "scan")
{
    using var raw = NewDbms.NewDbmsDatabase.Open(path);
    using var tx = raw.BeginTransaction();
    byte[]? after = null;
    var tables = new Dictionary<string, (int Count, long Bytes)>();
    do
    {
        var page = tx.ScanPage("_catdb_owner/sql/v1/row/"u8.ToArray(), "_catdb_owner/sql/v1/row/~"u8.ToArray(), after);
        foreach (var item in page.Entries)
        {
            var key = System.Text.Encoding.UTF8.GetString(item.Key).Split('/')[4];
            var size = tables.GetValueOrDefault(key);
            tables[key] = (size.Count + 1, size.Bytes + item.Value.Length);
        }
        after = page.NextAfter;
    } while (after != null);
    foreach (var size in tables.Values) Console.WriteLine($"rows={size.Count}, valueBytes={size.Bytes}");
    return;
}
if (args[0] == "restore") await SilverHamuSqlConnection.RestoreAsync(path + ".bak", path + ".restored");
if (args[0] == "restore") path += ".restored";
using var db = await SilverHamuSqlConnection.OpenAsync(path, args[0] is "seed" or "init" or "schema");
if (args[0] == "schema")
{
    await db.ExecuteAsync(await File.ReadAllTextAsync("contract.sql"));
    string[] expected = ["UNIQUE","UNIQUE","CHECK","外部キー","外部キー","外部キー","外部キー","CHECK","外部キー"];
    string[] violations = [
        "INSERT INTO batches VALUES (1,1,1,6,1,1,1)",
        "UPDATE runs SET ordinal=1 WHERE run_id=2",
        "UPDATE runs SET verdict='normal' WHERE run_id=10",
        "INSERT INTO evidence VALUES (2,3,1,NULL)",
        "INSERT INTO evidence VALUES (1,3,2,1)",
        "UPDATE comparisons SET candidate_id=12",
        "UPDATE comparisons SET candidate_id=13",
        "UPDATE comparisons SET candidate_id=1",
        "DELETE FROM comparisons WHERE comparison_id=1"
    ];
    if (expected.Length != violations.Length) throw new Exception("constraint cases");
    foreach (var (invalid, reason) in violations.Zip(expected))
    {
        try { await db.ExecuteAsync(invalid); throw new Exception("accepted: " + invalid); }
        catch (SqlException ex) when (ex.Message.Contains(reason)) { Console.WriteLine($"rejected: {invalid} / {ex.Message}"); }
    }
    return;
}
var watch = Stopwatch.StartNew();
void Log(string msg) => Console.WriteLine($"{watch.Elapsed.TotalSeconds:F2}s {msg}");
async Task<string> Scalar(string sql) => (await db.ExecuteAsync(sql)).Single().Rows.Single().Single().Display;
async Task Load(string table, int count, Func<int, string> row)
{
    for (int start = 1; start <= count; start += 1000)
    {
        var values = string.Join(",", Enumerable.Range(start, 1000).Select(row));
        try { await db.ExecuteAsync($"INSERT INTO {table} VALUES {values}"); }
        catch (SqlException e) { Log($"{table} failed batch {start}-{start + 999}: {e.Message}"); throw; }
        if (start == 1 || start % 10000 == 9001) Log($"{table} {start + 999}");
    }
}
if (args[0] is "seed" or "init")
{
    await db.ExecuteAsync("""
        CREATE TABLE issues (id INT PRIMARY KEY, project_id INT NOT NULL, title TEXT NOT NULL, state INT NOT NULL);
        CREATE TABLE steps (id INT PRIMARY KEY, issue_id INT NOT NULL, step_no INT NOT NULL, actual TEXT NOT NULL);
        CREATE TABLE jobs (id INT PRIMARY KEY, actor INT NOT NULL, state INT NOT NULL);
        """);
    await Load("issues", 10000, i => $"({i},1,'不具合 {i}',{i % 4})");
    if (args[0] == "init") return;
    await Load("steps", 100000, i => $"({i},{(i - 1) / 10 + 1},{(i - 1) % 10 + 1},'test step {i}')");
    return;
}
void Check(bool ok, string name)
{
    if (!ok) throw new Exception(name);
    Log("PASS " + name);
}
if (args[0] == "inspect")
{
    foreach (var sql in new[]{"SELECT COUNT(*) FROM issues","SELECT COUNT(*) FROM steps",
        "SELECT id FROM steps WHERE id=4097","SELECT id FROM steps WHERE id=50000",
        "SELECT id FROM steps ORDER BY id LIMIT 10","INSERT INTO steps VALUES (100001,1,1,'x')"})
    {
        try { Log(sql + " => " + (await db.ExecuteAsync(sql))[0].Rows.FirstOrDefault()?[0].Display); }
        catch (SqlException ex) { Log(sql + " => " + ex.Message); }
    }
    return;
}
if (args[0] == "split")
{
    for (int part = 0; part < 5; part++)
    {
        var table = $"history_{part}";
        await db.ExecuteAsync($"CREATE TABLE {table} (id INT PRIMARY KEY, issue_id INT NOT NULL, step_no INT NOT NULL, actual TEXT NOT NULL)");
        await Load(table, 20000, n =>
        {
            int i = part * 20000 + n;
            return $"({i},{(i - 1) / 10 + 1},{(i - 1) % 10 + 1},'test step {i}')";
        });
    }
    return;
}
if (args[0] == "load")
{
    var list = new System.Collections.Concurrent.ConcurrentBag<double>();
    var accept = new System.Collections.Concurrent.ConcurrentBag<double>();
    int offset = int.Parse(await Scalar("SELECT COUNT(*) FROM jobs"));
    using var start = new Barrier(5);
    await Task.WhenAll(Enumerable.Range(1, 5).Select(actor => Task.Run(async () =>
    {
        start.SignalAndWait();
        for (int i = 0; i < 20; i++)
        {
            var sw = Stopwatch.StartNew();
            var result = (await db.ExecuteAsync($"SELECT id,title FROM issues WHERE project_id=1 ORDER BY id DESC OFFSET {i * 50} ROWS FETCH NEXT 50 ROWS ONLY"))[0];
            list.Add(sw.Elapsed.TotalMilliseconds);
            if (result.Rows.Count != 50 || result.Rows[0][0].Display != (10000 - i * 50).ToString()) throw new Exception("paging");
            sw.Restart();
            await db.ExecuteAsync($"INSERT INTO jobs VALUES ({offset + i * 5 + actor},{actor},0)");
            accept.Add(sw.Elapsed.TotalMilliseconds);
        }
    })));
    Log($"5 callers, n={list.Count} list p95={list.Order().ElementAt(94):F2}ms accept p95={accept.Order().ElementAt(94):F2}ms");
    Check(await Scalar("SELECT COUNT(*) FROM jobs") == (offset + 100).ToString(), "requests");
    return;
}
if (args[0] == "contracts")
{
    await db.ExecuteAsync("""
        CREATE TABLE runs (project_id INT NOT NULL, run_id INT NOT NULL, PRIMARY KEY(project_id,run_id));
        CREATE TABLE evidence (id INT PRIMARY KEY, project_id INT NOT NULL, run_id INT NOT NULL, FOREIGN KEY(project_id,run_id) REFERENCES runs(project_id,run_id));
        INSERT INTO runs VALUES (1,1);
        INSERT INTO evidence VALUES (1,1,1);
        """);
    foreach (var bad in new[] { "INSERT INTO evidence VALUES (2,2,1)", "INSERT INTO runs VALUES (1,1)", "DELETE FROM runs WHERE run_id=1" })
    {
        try { await db.ExecuteAsync(bad); throw new Exception("unexpected success " + bad); }
        catch (SqlException ex) { Log($"rejected {bad}: {ex.Message}"); }
    }
    await db.ExecuteAsync("BEGIN; INSERT INTO runs VALUES (1,2); ROLLBACK;");
    Check(await Scalar("SELECT COUNT(*) FROM runs") == "1", "rollback");
    return;
}
if (args[0] == "crash")
{
    await db.ExecuteAsync("INSERT INTO runs VALUES (1,3); BEGIN; INSERT INTO runs VALUES (1,4);");
    Log("READY committed=3 pending=4");
    await Task.Delay(TimeSpan.FromMinutes(2));
    return;
}
if (args[0] == "check" || args[0] == "restore")
{
    Check(await Scalar("SELECT COUNT(*) FROM runs WHERE run_id=3") == "1" &&
        await Scalar("SELECT COUNT(*) FROM runs WHERE run_id=4") == "0", "crash recovery");
    Check(await Scalar("SELECT COUNT(*) FROM issues") == "10000", "issues");
    if (args.Length > 2 && args[2] == "issuesOnly") { if (args[0] == "check") await db.BackupAsync(path + ".bak"); return; }
    var ids = new HashSet<int>();
    for (int part = 0; part < 5; part++)
    {
        var rows = (await db.ExecuteAsync($"SELECT id,issue_id,step_no,actual FROM history_{part}"))[0].Rows;
        foreach (var row in rows)
        {
            int id = int.Parse(row[0].Display);
            if (!ids.Add(id) || id < 1 || id > 100000 || row[1].Display != ((id - 1) / 10 + 1).ToString() ||
                row[2].Display != ((id - 1) % 10 + 1).ToString() || row[3].Display != $"test step {id}") throw new Exception("history mismatch");
        }
    }
    Check(ids.Count == 100000, "history 5 x 20000");
    if (args[0] == "check") await db.BackupAsync(path + ".bak");
    return;
}
throw new ArgumentException();

