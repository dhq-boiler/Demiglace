using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

record IssueDetail(Issue Item, List<Entry> Entries, string? AssigneeName, GitHubData GitHub, int TagRevision,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    LinkedMinutes? Minutes = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] bool NeedsInitialTags = false,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] InitialTagStatus? InitialTriage = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] bool HasIncidents = false);

static partial class AccessApi
{
    static IResult Export(HttpContext c, Guid project, Guid issue, string format, int? revision)
    {
        var detail = Db(c).Detail(project, Actor(c).Id, issue);
        if (revision.HasValue && revision != detail.Item.Revision) throw new Denied(409);
        Db(c).Log(project,Actor(c).Id,"issue.export",issue,$"v{detail.Item.Revision} {format}");
        var name = $"issue-{detail.Item.Number}-v{detail.Item.Revision}";
        return format switch
        {
            "json" => Results.File(JsonSerializer.SerializeToUtf8Bytes(new {
                schema = "demiglace.issue.v1", project, detail.Item, detail.TagRevision, detail.AssigneeName, detail.Entries, github=detail.GitHub.Links,
                publishedRecipes=Enumerable.Range(1,Db(c).GetRecipes(project,issue,Actor(c).Id).Latest)
                    .Select(v=>Db(c).RecipeAt(project,issue,Actor(c).Id,v)).ToArray()
            }, JsonSerializerOptions.Web), "application/json", name+".json"),
            "md" => Results.File(Encoding.UTF8.GetBytes(Report(detail)),
                "text/markdown; charset=utf-8", name+".md"),
            _ => throw new Denied(404)
        };
    }

    internal static string Report(IssueDetail detail)
    {
        var issue = detail.Item;
        var f = issue.Fields;
        var report = new StringBuilder($"# 課題 #{issue.Number} ・ 更新版 {issue.Revision}\n");
        void Section(string heading, string? value)
        {
            if (string.IsNullOrWhiteSpace(value)) return;
            report.AppendLine().Append("## ").AppendLine(heading).AppendLine();
            // Indentation keeps untrusted links, HTML and code fences inert in Markdown readers.
            foreach (var line in value.ReplaceLineEndings("\n").Split('\n'))
                report.Append("    ").AppendLine(line);
        }
        Section("件名",f.Title);
        Section("GitHub",string.Join("\n",detail.GitHub.Links.Select(l=>l.Url)));
        var assigned=f.AgentName is string agent ? $"AI　{agent}（責任者 {detail.AssigneeName??"元メンバー"}）" :
            f.Assignee==null ? "未割り当て" : $"人間　{detail.AssigneeName??"元メンバー"}";
        Section("概要",$"種別 {f.Type} ／ 優先度 {f.Priority} ／ 状態 {issue.State}\n報告者 {issue.ReporterName} ／ {issue.Created:O}\n担当 {assigned}");
        Section("詳細",f.Body);
        Section("期限",f.Due?.ToString("yyyy-MM-dd"));
        Section("マイルストーン",f.Milestone);
        Section("発生版",f.FoundVersion);
        Section("対象版",f.TargetVersion);
        Section("環境",f.Environment);
        Section("発生頻度",f.Frequency);
        Section("再現手順",f.Steps);
        Section("期待値",f.Expected);
        Section("実測",f.Actual);
        Section("終了区分",issue.Resolution);
        Section("終了・差し戻し理由",issue.Reason);
        foreach (var entry in detail.Entries)
            Section(entry.Kind == null ? "コメント" : "添付",
                $"{entry.Name} ／ {entry.At:O}\n{entry.Text}" +
                (entry.Kind == null ? "" : $"\n{entry.Id} ／ {entry.Kind} {entry.Unavailable}"));
        return report.ToString();
    }
}
