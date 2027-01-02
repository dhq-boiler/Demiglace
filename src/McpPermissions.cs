using System.Text.Json;
using System.Text.Json.Serialization;

record McpFeature(string Id, string Ja, string En, string HelpJa, string HelpEn,
    [property:JsonIgnore] string Read = "read",
    [property:JsonIgnore] string Write = "",
    [property:JsonIgnore] string Manage = "")
{
    public string[] Levels(Grant grant)
    {
        var levels = new List<string>();
        bool Allowed(string roles) => roles.Length > 0 && roles.Split('|').Any(grant.Allows);
        if (Allowed(Read)) levels.Add("read");
        if (Allowed(Write)) levels.Add("write");
        if (Allowed(Manage)) levels.Add("manage");
        return levels.ToArray();
    }

    public static readonly McpFeature[] All = [
        new("issues", "課題", "Issues", "一覧と本文の取得、起票、編集、状態の変更", "List, read, create, edit and transition issues.", Write:"write"),
        new("comments", "コメント", "Comments", "コメントの閲覧と投稿", "Read and add comments.", Write:"write"),
        new("tags", "タグ", "Tags", "課題への付け外しとタグの管理", "List and apply tags, or manage the catalog.", Write:"write", Manage:"manage"),
        new("workflow", "状態と担当の遷移", "Workflows", "状態、担当者、初回分類のルール", "State, assignment and initial triage rules.", Manage:"manage"),
        new("work", "作業と引き継ぎ", "Work and handoffs", "工数、進捗報告、引き継ぎ、作業指示", "Effort, progress, handoffs and work orders.", Write:"write", Manage:"manage"),
        new("documents", "開発文書", "Development documents", "3文書と改訂案、Git文書の設定", "Read documents, propose revisions and configure Git documents.", Write:"write", Manage:"manage"),
        new("charter", "プロジェクト憲章", "Project charter", "現行版と履歴の閲覧、改訂", "Read the current charter and history, or amend it.", Manage:"manage"),
        new("requirements", "要件審議", "Requirements", "要件の閲覧、提案と改訂", "Read, propose and revise requirements.", Write:"write|legislate"),
        new("decisions", "意思決定・ADR", "Decisions and ADRs", "判断待ちと記録の閲覧、未確認の記録と訂正", "Pending decisions, records and unconfirmed corrections.", Write:"write"),
        new("reviews", "レビュー・検査", "Reviews and checks", "審査依頼、検査と改善、PMO設定", "Request reviews, track findings and configure PMO.", Write:"write|approve", Manage:"manage|environment"),
        new("approvals", "承認・議決", "Approvals", "操作対象の権限も必要です。本人確認はWeb限定です。", "Requires access to the affected feature. Identity checks stay on the web.", Write:"approve|pm|po|legislate|manage|environment"),
        new("publication", "公開・取り下げ", "Publication", "公開範囲、プレビュー、公開と取り下げ", "Preview, publish, restrict or withdraw public content.", Write:"write|manage|po", Manage:"manage|po"),
        new("translations", "翻訳", "Translations", "翻訳の依頼と訳案の管理。公開と承認は別権限です。", "Translation requests and drafts. Publication and approvals are separate.", Write:"write|manage", Manage:"manage"),
        new("pulls", "プルリクエスト", "Pull requests", "PRの作成、変更、リポジトリ管理", "Create and update pull requests and manage repositories.", Write:"write", Manage:"manage"),
        new("github", "GitHub連携", "GitHub", "GitHubとの同期と外部への投稿", "Sync GitHub issues and pull requests or post externally.", Read:"write", Write:"write", Manage:"environment"),
        new("recipes", "再現手順", "Reproduction steps", "手順、版と手動試験", "Read and edit steps, versions and manual trials.", Write:"write"),
        new("replays", "再現実行", "Reproduction runs", "再生・取消、比較と回帰", "Run, cancel, compare and manage regression trials.", Write:"run"),
        new("evidence", "添付・証跡", "Attachments and evidence", "保存、取得と保全。機密種別の閲覧権限は維持されます。", "Upload, fetch and protect evidence. Confidential file restrictions apply.", Write:"write", Manage:"manage|environment"),
        new("trace", "追跡・関連付け", "Traceability", "関連の追跡、情報源の登録とリンク", "Follow links and record sources or relationships.", Write:"write"),
        new("operations", "運用・障害", "Operations", "障害、変更、運用手順、サービスと監視", "Incidents, changes, manuals, services and alerts.", Write:"write|environment", Manage:"manage|environment"),
        new("cloud", "クラウド・予算", "Cloud and budget", "見積、請求照合と模擬予約", "Estimates, invoice comparisons and simulated reservations.", Write:"write|run|environment", Manage:"manage|environment"),
        new("devices", "Windows端末", "Windows devices", "端末の確認と登録解除", "List and revoke devices.", Read:"environment|manage", Manage:"environment"),
        new("members", "メンバー", "Members", "参加申請、招待、権限の変更と解除", "Membership requests, invitations, roles and removal.", Read:"manage", Manage:"manage"),
        new("agents", "AI担当者", "AI agents", "AIの登録、割当と委任範囲", "Register agents, assign work and configure delegation.", Write:"write", Manage:"manage"),
        new("moderation", "外部投稿管理", "Moderation", "BANと解除、投稿の制限、権限管理", "Ban or unban posters, restrict posts and manage moderators.", Write:"write|manage", Manage:"manage"),
        new("sharing", "限定共有", "Limited sharing", "限定グループと共有投稿", "Private groups and shared posts.", Write:"write", Manage:"manage"),
        new("settings", "プロジェクト設定", "Project settings", "名称、ロゴと機能の表示レベル", "Name, logo and feature visibility.", Manage:"manage"),
        new("automation", "自動化・連携キー", "Automation and integrations", "稼働状況、停止、この案件のキーの失効。発行はWeb限定です。", "Status, emergency stop and local key revocation. Issue keys on the web.", Manage:"manage"),
        new("notifications", "通知", "Notifications", "自分への通知と既読操作", "List and mark your own notifications as read.", Write:"read"),
        new("audit", "監査", "Audit", "メンバー変更と監査記録。監査専任の制限に従います。", "Membership history and audit logs, subject to audit role restrictions.", Read:"manage|audit")
    ];
    public static readonly Dictionary<string,McpFeature> ById = All.ToDictionary(x => x.Id, StringComparer.Ordinal);

    public static int Rank(string level) => level switch { "read" => 1, "write" => 2, "manage" => 3, _ => 0 };
    public static bool Grants(string[] scopes, string feature, string level) =>
        Rank(level) > 0 && scopes.Any(s => s.StartsWith(feature + ":", StringComparison.Ordinal)
            && Rank(s[(feature.Length + 1)..]) >= Rank(level));

    public static bool Valid(string[] scopes, Grant? grant = null)
    {
        if (scopes.Length < 1 || scopes.Length > All.Length) return false;
        var seen = new HashSet<string>(StringComparer.Ordinal);
        foreach (var s in scopes)
        {
            if (s?.Split(':') is not [var name, var level] || !ById.TryGetValue(name, out var feature)
                || !seen.Add(name) || Rank(level) == 0) return false;
            if (grant != null && !feature.Levels(grant).Contains(level)) return false;
        }
        return true;
    }
}

sealed partial class Store
{
    public object IssueMcpPermissions(Guid current, Human actor, JsonElement value)
    {
        McpProjectRequest input;
        try { input = value.Deserialize<McpProjectRequest>(McpGrantJson) ?? throw new Denied(400); }
        catch (JsonException) { throw new Denied(400); }
        return IssueMcpGroup(current, actor, input, features: true);
    }

    Grant McpOwner(Guid project, Guid actor)
    {
        var grant = Find(project, actor).Members[actor];
        if (!grant.Allows("read") && !grant.Allows("audit")) throw new Denied(403);
        return grant;
    }

    public object McpPermissionOptions(Guid current, Human actor)
    {
        McpOwner(current, actor.Id);
        var projects = new List<object>();
        foreach (var id in Index(actor.Id))
        {
            var p = Load<Project>($"project/{id}");
            if (p == null || !p.Members.TryGetValue(actor.Id, out var grant) || !(grant.Allows("read") || grant.Allows("audit")) || AiControl(id).Stopped)
                continue;
            var permissions = McpFeature.All.ToDictionary(f => f.Id, f => f.Levels(grant));
            projects.Add(new {id, p.Name, permissions});
        }
        return new {features = McpFeature.All, projects};
    }
}
