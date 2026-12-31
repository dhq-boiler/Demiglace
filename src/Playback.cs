using System.Text.Json;

sealed partial class Store
{
    static bool OnlyBuildChanged(Recipe original,Recipe candidate)
    {
        var hash=candidate.Environment.BuildHash;
        if(original.Environment.BuildHash==hash) return false;
        var expected=original with {Environment=original.Environment with {BuildHash=hash}};
        return JsonSerializer.Serialize(expected)==JsonSerializer.Serialize(candidate);
    }

    string? WaitingFor(ReplayBatch batch,QueueIndex index)
    {
        if(batch.State!="waiting") return null;
        var target=batch.Runs.FirstOrDefault()?.DeviceId??batch.Request.DeviceId??batch.AgentDevice;
        var devices=Devices(batch.Project).Ids.Where(id=>target==null || id==target)
            .Select(Device).Where(t=>t.Revoked==null).ToArray();
        if(devices.Length==0) return "registration";
        if(devices.Any(t=>t.Probe?.Batch==batch.Id)) return "preflight";
        if(index.Active.Select(Batch).Any(b=>b.State!="waiting")) return "capacity";
        if(devices.All(t=>t.Seen==null || t.Seen<DateTimeOffset.UtcNow.AddMinutes(-2))) return "offline";
        if(target!=null && devices is [{KitSymbolsMissingAt:DateTimeOffset missing}] &&
            missing>=batch.Created && missing>DateTimeOffset.UtcNow.AddMinutes(-2) &&
            SaveFixture.KitVariant(Published(RecipeKey(batch.Project,batch.Issue),batch.Version).Recipe)
                is "OriginalTrace" or "FixedTrace") return "kitSymbols";
        return "runner";
    }

    public object Playback(Guid project,Guid issue,Guid user,int? version,int? baseline)
    {
        var grant=Require(project,user,"read").Members[user];
        var latest=GetRecipes(project,issue,user).Latest;
        if(latest==0) return new {latest};
        if(version==null)
        {
            var active=SweepQueue().Active.Select(Batch).LastOrDefault(b=>
                b.Project==project && b.Issue==issue && b.User==user);
            version=active?.Version??latest;
        }
        var key=RecipeKey(project,issue);
        var target=Published(key,version.Value);
        var kitVariant=SaveFixture.KitVariant(target.Recipe);
        var kit=kitVariant!=null;
        var offscreen=kit && SaveFixture.IsLayout(target.Recipe);
        var fixture=kit || SaveFixture.Matches(target.Recipe);
        var supportsAgent=fixture && SaveFixture.SupportsAgent(target.Recipe);
        var sample=kit?kitVariant switch {
            "OriginalLayout"=>"不具合版（画面外描画）","FixedLayout"=>"修正版（画面外描画）",
            "OriginalTrace"=>"不具合版（発生行を記録）","FixedTrace"=>"修正版（例外を確認）",
            "Fixed"=>"修正版","Exit"=>"異常終了版",_=>"不具合版"
        }:fixture?target.Recipe.Environment.BuildHash switch {
            SaveFixture.Fixed=>"修正版",SaveFixture.Recurrence=>"再発版（例外後に対象アプリを終了）",_=>"不具合版"
        }:null;
        var prior=baseline is >0 && baseline<version ? Published(key,baseline.Value).Recipe : null;
        var devices=grant.Allows("run") ? Devices(project).Ids.Select(Device)
            .Where(t=>t.Revoked==null && (!offscreen || t.LayoutImage==SaveFixture.LayoutImage))
            .Select(t=>new {t.Id,t.Name,t.Seen,agent=supportsAgent?t.Agent:null}).ToArray() : [];
        return new {latest,target,devices,fixture,kit,kitVariant,offscreen,sample,supportsAgent,baselineHash=prior?.Environment.BuildHash,
            compatible=prior!=null && OnlyBuildChanged(prior,target.Recipe)};
    }
}
