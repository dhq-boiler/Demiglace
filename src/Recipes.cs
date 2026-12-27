using System.Text.Json;
using System.Text.RegularExpressions;

record Conditions(string BuildHash, string Configuration, string FixtureHash, string Os,
    string Language, int Dpi, string Devices, string Tools, string Ai, string Machine,
    string Process, string Window, bool? Recording);
record RecipeStep(string Action, string Selector, string Target, string Ready,
    int TimeoutSeconds, string Expected, string? Symptom, bool EvidenceRequired);
record Recipe(Conditions Environment, string Restore, string Capabilities, int TimeoutSeconds,
    int MinTrials, int MaxReproductions, RecipeStep[] Steps, string? SecretRef = null, bool SafeRepeat=false);
record DraftRequest(int Generation, Recipe Recipe);
record Publication(int Generation);
record RecipeVersion(int Version, int IssueRevision, Recipe Recipe, string Digest,
    string Author, DateTimeOffset Created, string? ApprovedBy=null, DateTimeOffset? ApprovedAt=null);
record RecipeBook(int Generation=0, int Latest=0, RecipeVersion? Draft=null);
record Observation(int Step, string? Actual, DateTimeOffset Start, DateTimeOffset End,
    int Matches, bool Ready, Guid? Evidence=null);
record ManualTrial(string Status, Conditions Environment, bool Restored, Observation[] Observations);
record Assessment(string Verdict, string[] Reasons, string[] Differences);
record TrialRecord(Guid Id, int Version, string Digest, string Actor, DateTimeOffset Recorded,
    ManualTrial Input, Assessment Result);

static class RecipeRules
{
    public static void Validate(Recipe r)
    {
        if (r is null || r.Environment is null || r.Steps is not {Length: >=1 and <=32} ||
            r.Steps.Any(s=>s is null) || JsonSerializer.SerializeToUtf8Bytes(r).Length>64000 ||
            r.TimeoutSeconds is <1 or >86400 || r.MinTrials is <1 or >1000 ||
            r.MaxReproductions<0 || r.MaxReproductions>=r.MinTrials ||
            (r.SecretRef!=null && !Regex.IsMatch(r.SecretRef,@"\Aref:[a-zA-Z0-9._/-]{1,100}\z")))
            throw new Denied(400);
        var e=r.Environment;
        if (!Regex.IsMatch(e.BuildHash??"", @"\A(?:[0-9a-f]{40}|[0-9a-f]{64})\z") ||
            !Regex.IsMatch(e.FixtureHash??"", @"\A[0-9a-f]{64}\z") ||
            e.Dpi is <1 or >2000 || e.Recording is null ||
            new[]{e.Configuration,e.Os,e.Language,e.Devices,e.Tools,e.Ai,e.Machine,e.Process,e.Window,
                r.Restore,r.Capabilities}.Any(x=>string.IsNullOrWhiteSpace(x)||x.Length>256) ||
            !r.Steps.Any(s=>!string.IsNullOrWhiteSpace(s.Symptom))) throw new Denied(400);
        foreach (var s in r.Steps)
            if (s.Action is not ("open_fixture" or "invoke" or "reject_preview" or "show_test_proposal" or "observe") ||
                s.Selector is not ("automationId" or "name" or "role") ||
                s.TimeoutSeconds < 1 || s.TimeoutSeconds > r.TimeoutSeconds ||
                new[]{s.Target,s.Ready,s.Expected}.Any(x=>string.IsNullOrWhiteSpace(x)||x.Length>1000) ||
                s.Symptom?.Length>1000 || s.Symptom?.Trim()==s.Expected.Trim()) throw new Denied(400);
    }

    public static Assessment Assess(Recipe recipe, ManualTrial trial, HashSet<Guid> verified)
    {
        if (trial.Status is not ("completed" or "cancelled" or "failed" or "environment") ||
            trial.Environment is null || trial.Observations is not {Length: <=32} ||
            trial.Observations.Any(o=>o is null) || JsonSerializer.SerializeToUtf8Bytes(trial).Length>64000)
            throw new Denied(400);
        var actual=JsonSerializer.SerializeToElement(trial.Environment);
        var differences=JsonSerializer.SerializeToElement(recipe.Environment).EnumerateObject()
            .Where(p=>!JsonElement.DeepEquals(p.Value,actual.GetProperty(p.Name)))
            .Select(p=>p.Name).ToArray();
        var reasons=new List<string>();
        if (trial.Status!="completed") reasons.Add(trial.Status switch {
            "cancelled"=>"中止", "environment"=>"環境不備", _=>"実行失敗" });
        if (!trial.Restored) reasons.Add("初期状態の復元未確認");
        if (differences.Length>0) reasons.Add("固定条件と不一致");
        var observations=trial.Observations;
        if (observations.Length!=recipe.Steps.Length) reasons.Add("手順数の不一致");
        bool matched=false;
        for (int i=0;i<Math.Min(observations.Length,recipe.Steps.Length);i++)
        {
            var s=recipe.Steps[i];
            var o=observations[i];
            string label=$"手順 {i+1}　";
            if (o.Step!=i+1) reasons.Add(label+"順序不一致");
            if (o.Matches!=1) reasons.Add(label+"対象を一意に特定できない");
            if (!o.Ready) reasons.Add(label+"待機条件が未成立");
            if (o.Start==default || o.End<o.Start || (i>0 && o.Start<observations[i-1].End))
                reasons.Add(label+"観測時刻の不整合");
            if ((o.End-o.Start).TotalSeconds>s.TimeoutSeconds) reasons.Add(label+"期限超過");
            if (s.EvidenceRequired && (o.Evidence is not Guid id || !verified.Contains(id)))
                reasons.Add(label+"必須証跡なし");
            if (string.IsNullOrWhiteSpace(o.Actual)) reasons.Add(label+"実測なし");
            else if (o.Actual==s.Symptom) matched=true;
            else if (o.Actual!=s.Expected) reasons.Add(label+"想定外の実測");
        }
        if (observations.Length>0 && (observations[^1].End-observations[0].Start).TotalSeconds>recipe.TimeoutSeconds)
            reasons.Add("全体の期限超過");
        return new(reasons.Count>0 ? "inconclusive" : matched ? "reproduced" : "notReproduced",
            reasons.ToArray(),differences);
    }
}
