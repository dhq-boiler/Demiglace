using System.Diagnostics;
using Demiglace.Cloud;

static class DispatchChecks
{
    static string Root(Guid id)=>Path.Combine(Path.GetTempPath(),"dg-crash-"+id.ToString("N"));

    static CreationJournal Open(Guid id,Provider provider)
    {
        var scope=new Scope(provider,TrialPolicy.TrialAlias,"region1","region1-a");
        var key=new Attempt(id,id,id,scope);
        var time=DateTimeOffset.UnixEpoch;
        var plan=new Plan(key,"sku",Purchase.OnDemand,"image","recipe","app","symbols","policy",
            "quote",time.AddMinutes(10),time.AddMinutes(30));
        return new(Root(id),Root(id)+"-receipt",new TrialRequest(plan,Payload.Binary,Payload.SanitizedLog,
            500,provider==Provider.Azure?id.ToString():"dedicated-test"));
    }

    public static void Child(Guid id,Provider provider)
    {
        var journal=Open(id,provider);
        if(!journal.TryMarkDispatch())
        {
            using var recovered=journal.Lock();
            Console.WriteLine(journal.ReadLocked().Operation==null?"existing intent":"existing operation");
            return;
        }
        Console.WriteLine("marked");
        if(Console.ReadLine()!="advance")return;
        journal.RecordOperation(provider==Provider.Azure
            ?$"https://management.azure.com/subscriptions/{id}/providers/Microsoft.Compute/locations/region1/operations/{id}?api-version=2025-04-01"
            :"operation-123");
        using var held=journal.Lock();
        Console.WriteLine("locked");
        Console.ReadLine();
    }

    public static async Task Run(Action<bool,string> check)
    {
        foreach(var provider in new[]{Provider.Azure,Provider.Google})
        foreach(var advance in new[]{false,true})
        {
            var id=Guid.NewGuid();
            var main=Directory.CreateDirectory(Root(id));
            var receipt=Directory.CreateDirectory(Root(id)+"-receipt");
            try
            {
                var exe=Environment.ProcessPath!;
                var start=new ProcessStartInfo(exe){UseShellExecute=false,CreateNoWindow=true,
                    RedirectStandardInput=true,RedirectStandardOutput=true};
                if(Path.GetFileNameWithoutExtension(exe).Equals("dotnet",StringComparison.OrdinalIgnoreCase))
                    start.ArgumentList.Add(typeof(DispatchChecks).Assembly.Location);
                foreach(var arg in new[]{"--dispatch-fixture",id.ToString("N"),provider.ToString()})
                    start.ArgumentList.Add(arg);
                using var child=Process.Start(start)!;
                var timeout=TimeSpan.FromSeconds(15);
                var path=Path.Combine(main.FullName,id.ToString("N")+".json");
                var digest=Path.Combine(receipt.FullName,id.ToString("N")+".sha256");
                byte[] old,oldDigest;
                try
                {
                    check(await child.StandardOutput.ReadLineAsync().WaitAsync(timeout)=="marked","child marked intent");
                    old=File.ReadAllBytes(path);
                    oldDigest=File.ReadAllBytes(digest);
                    if(advance)
                    {
                        child.StandardInput.WriteLine("advance");
                        check(await child.StandardOutput.ReadLineAsync().WaitAsync(timeout)=="locked","child saved operation");
                        try {using var lease=Open(id,provider).Lock();check(false,"shared lock");}
                        catch(IOException){check(true,"cross-process exclusion");}
                    }
                    check(!child.HasExited,"live process before kill");
                }
                finally
                {
                    if(!child.HasExited)child.Kill();
                    await child.WaitForExitAsync().WaitAsync(timeout);
                    // Process exit can precede Windows releasing its exclusive file handles.
                    var elapsed=Stopwatch.StartNew();
                    while(true)
                    {
                        try {using var released=Open(id,provider).Lock();break;}
                        catch(IOException) when(elapsed.Elapsed<timeout){await Task.Delay(25);}
                    }
                }
                using(var restarted=Process.Start(start)!)
                {
                    restarted.StandardInput.Close();
                    try
                    {
                        await restarted.WaitForExitAsync().WaitAsync(timeout);
                        check(restarted.ExitCode==0 && await restarted.StandardOutput.ReadLineAsync()==
                            (advance?"existing operation":"existing intent"),"fresh process refuses duplicate");
                    }
                    finally
                    {
                        if(!restarted.HasExited)restarted.Kill();
                        await restarted.WaitForExitAsync().WaitAsync(timeout);
                    }
                }
                var journal=Open(id,provider);
                check(child.ExitCode!=0&&!journal.TryMarkDispatch(),"no duplicate after process death");
                using(var held=journal.Lock())
                    check((journal.ReadLocked().Operation!=null)==advance,"recover committed operation");
                void Blocked(string name)
                {
                    try {Open(id,provider).TryMarkDispatch();check(false,name);}
                    catch(InvalidDataException){check(true,name);}
                }
                var latest=File.ReadAllBytes(path);
                var latestDigest=File.ReadAllBytes(digest);
                if(advance)
                {
                    File.WriteAllBytes(path,old);
                    Blocked("rollback journal");
                    File.WriteAllBytes(path,latest);
                    File.WriteAllBytes(digest,oldDigest);
                    Blocked("interrupted receipt update");
                    File.WriteAllBytes(digest,latestDigest);
                }
                File.Delete(path);
                Blocked("missing journal");
                File.Delete(digest);
                Blocked("only claim remains");
                File.WriteAllBytes(path,latest);
                Blocked("missing receipt");
                File.WriteAllBytes(digest,latestDigest);
                check(!Open(id,provider).TryMarkDispatch(),"matching restore remains marked");
                Console.WriteLine($"PASS {provider} killed after {(advance?"operation":"intent")}, restore and loss checks");
            }
            finally
            {
                foreach(var folder in new[]{main,receipt})
                {
                    foreach(var file in folder.GetFiles())file.Delete();
                    folder.Delete();
                }
            }
        }
    }
}
