using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

sealed record RecoveryEndpoint;
sealed record RecoveryBinding(Guid Project, Guid Issue, Guid Recipient, Guid Attempt, Guid Run,
    string Region, string TokenHash, DateTimeOffset Until,Guid? RehearsalQuote=null,string Provider="aws",
    Guid? Replaces=null);
sealed record RecoveryAlert(Guid Attempt, Guid Run, string Region, string Reason,
    DateTimeOffset At, int ElapsedSeconds, string[] Remaining, DateTimeOffset? Observed,DateTimeOffset? FirstEmpty=null,string Provider="aws",bool CreationSettled=false);
sealed record RecoveryWarning(DateTimeOffset At,string Reason,string Label);

static partial class AccessApi
{
    internal static RecoveryBinding? ConfiguredMonitor()
    {
        const string path="/run/secrets/demiglace-recovery.json";
        try
        {
            return JsonSerializer.Deserialize<RecoveryBinding>(File.ReadAllText(path),JsonSerializerOptions.Web)
                ?? throw new Denied(403);
        }
        catch(FileNotFoundException){return null;}
        catch(DirectoryNotFoundException){return null;}
        catch(Exception ex) when(ex is JsonException or IOException or UnauthorizedAccessException)
        {throw new Denied(503);}
    }

    static RecoveryBinding AuthenticateMonitor(HttpContext c,Guid attempt,Guid run,string region,string provider)
    {
        var target=ConfiguredMonitor()??throw new Denied(404);
        var header=c.Request.Headers.Authorization.ToString();
        if (!header.StartsWith("Bearer ",StringComparison.Ordinal) || header.Length<39 ||
            target.Until<=DateTimeOffset.UtcNow || target.TokenHash is not {Length:64} ||
            !target.TokenHash.All(Uri.IsHexDigit) ||
            !CryptographicOperations.FixedTimeEquals(SHA256.HashData(Encoding.UTF8.GetBytes(header[7..])),
                Convert.FromHexString(target.TokenHash)) ||
            target.Provider is not ("aws" or "azure" or "gcp") || provider!=target.Provider ||
            (target.Provider!="aws" && target.RehearsalQuote==null) ||
            attempt!=target.Attempt || run!=target.Run || region!=target.Region)
            throw new Denied(403);
        return target;
    }

    static IResult ReceiveAlert(HttpContext c, RecoveryAlert input)
    {
        var target=AuthenticateMonitor(c,input.Attempt,input.Run,input.Region,input.Provider);
        Db(c).RecordRecovery(target,input);
        return Results.NoContent();
    }
}

sealed partial class Store
{
    static string RecoveryLabel(string reason,bool rehearsal)=>reason switch
        {
            "deadline"=>"回収期限を超過",
            "deadline-unavailable" when rehearsal=>"送信後の回収期限を確認できません",
            "monitor-unreachable"=>"回収監視からの定期報告が途絶",
            "monitor-stopped"=>"回収監視の停止を検知",
            "inventory-stale"=>"残存資源の照会が60秒以上途絶",
            "heartbeat"=>"管理処理の応答なし",
            "cleanup-failed"=>"回収に失敗",
            "resources-present" when rehearsal=>"残存資源を検出",
            "creation-unknown"=>"VMの起動結果が不明。再送せず監視記録と残存資源を確認してください",
            "vm-held"=>"VM終了の送信を保留。台帳・保管庫・資源を照合してください",
            "vm-unknown"=>"VM終了の受付結果が不明。再送せず操作履歴を確認してください",
            "disk-held"=>"ディスク削除の送信を保留。台帳・保管庫・資源を照合してください",
            "disk-unknown"=>"ディスク削除の受付結果が不明。再送せず操作履歴を確認してください",
            "ownership" or "scope" or "unbound"=>"資源の所有確認が必要",
            "invalid-lease" or "conflicting-rejection" or "contradictory-inventory" or
                "unknown-vm-state" or "invalid-input"=>"監視データの確認が必要",
            "closed"=>"回収完了",
            _=>throw new Denied(400)
        };

    static string RecoveryPrefix(Guid project,Guid issue,Guid attempt,Guid run,Guid quote)=>
        $"recovery/{project}/{issue}/{attempt}/{run}/{quote}";

    RecoveryWarning[]? RecoveryWarnings(TrialReservation trial)
    {
        // Historical data must stay readable after the current monitor binding changes.
        if(trial.MonitorRun is not Guid run)return [];
        if(Load<MonitorIdentity>(AttemptKey(trial.Attempt)+"/monitor") is not {} monitor)return null;
        var prefix=RecoveryPrefix(trial.Project,monitor.Issue,trial.Attempt,run,trial.Quote);
        var warnings=new List<RecoveryWarning>();
        foreach(var key in Keys(prefix))
        {
            var alert=Load<RecoveryAlert>(key)??throw new Denied(503);
            if(alert.Attempt!=trial.Attempt || alert.Run!=run || alert.Region!=trial.Scope.Region ||
               alert.Provider!=trial.Scope.Provider || key!=prefix+"/"+alert.Reason)throw new Denied(503);
            if(alert.Reason!="closed")
                warnings.Add(new(alert.At,alert.Reason,RecoveryLabel(alert.Reason,true)));
        }
        return warnings.OrderBy(w=>w.At).ThenBy(w=>w.Reason,StringComparer.Ordinal).ToArray();
    }

    public void RecordRecovery(RecoveryBinding target,RecoveryAlert alert)
    {
        var project=target.Project;
        Require(project,target.Recipient,"manage");
        Require(project,target.Recipient,"read");
        var item=GetIssue(project,target.Issue);
        var label=RecoveryLabel(alert.Reason,target.RehearsalQuote!=null);
        if(alert.Reason=="creation-unknown" && (target.Provider!="aws" || alert.Remaining is not ["Unknown"] ||
            alert.Observed!=null || alert.FirstEmpty!=null || alert.CreationSettled))throw new Denied(400);
        if(alert.ElapsedSeconds<0 || alert.At==default || alert.Remaining is not {Length:<=6} ||
           alert.Remaining.Any(x=>x is not ("Vm" or "Disk" or "NetworkInterface" or "Address" or "Snapshot" or "Unknown")))
            throw new Denied(400);
        if(alert.Reason=="resources-present" &&
            (target.Provider is not ("azure" or "gcp") || !alert.Remaining.Any(kind=>kind!="Unknown")))
            throw new Denied(400);
        var key=target.RehearsalQuote is Guid quote
            ? RecoveryPrefix(project,target.Issue,alert.Attempt,target.Run,quote)+"/"+alert.Reason
            : $"recovery/{project}/{target.Issue}/{alert.Attempt}/{alert.Reason}";
        if(Load<RecoveryAlert>(key)!=null)
        {
            // Repeated warnings share one notice but can invalidate a newer empty scan.
            if(target.RehearsalQuote!=null && alert.Reason!="closed" && BreaksEmptySequence(alert))
                ApplyMonitor(target,alert);
            return;
        }
        if(target.RehearsalQuote!=null)
        {
            // A late closure can reach Web before the first timer sweep after a restart.
            if(alert.Reason=="closed" && Load<TrialReservation>(AttemptKey(target.Attempt)) is
                {SubmittedAt:{} start,State:"submitted" or "unknown" or "blocked"} trial)
            {
                var now=DateTimeOffset.UtcNow;
                if(trial.Deadline<=now)RecordMonitorWarning(target,"deadline",start,now);
            }
            ApplyMonitor(target,alert);
        }
        Save(key,alert);
        var location=target.Provider=="aws"?target.Region:$"{target.Provider} ／ {target.Region}";
        PushNotice(project,target.Recipient,new Notice(item.Id,item.Number,item.Revision,"recovery",
            $"{label} ／ {location} ／ 試行 {target.Run:N}",alert.At,Run:target.Run));
        Log(project,null,"recovery."+alert.Reason,target.Run,alert.Attempt.ToString("N"));
    }
}
