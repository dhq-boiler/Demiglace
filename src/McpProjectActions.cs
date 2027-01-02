using System.Text.Json;

sealed partial class Store
{
    // Release builds without recovery monitoring expose only the original reservation history.
    static object McpTrialHistory(McpCall c, int? before, Func<Guid, Guid, int?, object> history) =>
        history(c.Id, c.Actor, before);
    static object McpTrialHistory(McpCall c, int? before, Func<Guid, Guid, int?, bool, object> history) =>
        history(c.Id, c.Actor, before, false);

    Audit McpMembershipHistory(McpCall c, int revision)
    {
        if (!c.Auditor) return History(c.Id, c.Actor, revision);
        Require(c.Id, c.Actor, "audit");
        return Load<Audit>($"audit/{c.Id}/{revision}") ?? throw new Denied(404);
    }

    object McpMember(McpCall c, string name, Change edit, bool remove)
    {
        if (string.Equals(c.User.Name, name, StringComparison.OrdinalIgnoreCase)) throw new Denied(403);
        ChangeMember(c.Id, c.Actor, name, edit, remove);
        return new { revision = Find(c.Id, c.Actor).Revision };
    }

    object McpAutomation(McpCall c) =>
        !c.Limited && c.Allows("replays") && c.Allows("devices") ? ReadControl(c.Id, c.User) : Control(c.Id);

    object McpStop(McpCall c, AutomationChange edit)
    {
        ChangeControl(c.Id, c.User, edit);
        return Control(c.Id);
    }

    object McpFixture(McpCall c, string? variant)
    {
        Require(c.Id, c.Actor, "write");
        return variant switch {
            null => SaveFixture.Template,
            "Original" => SaveFixture.Kit,
            _ => throw new Denied(400)
        };
    }

    object McpCancel(McpCall c, Guid issue, int version, Guid batch)
    {
        var row = Batch(batch);
        if (row.Project != c.Id || row.Issue != issue || row.Version != version) throw new Denied(404);
        if (row.ClientId != c.Key.Id) throw new Denied(403);
        return Cancel(c.Id, issue, version, row.Id, c.User);
    }

    object McpUpload(McpCall c, Upload upload)
    {
        if (upload.Data is not { Length: > 0 and <= 1048576 }) throw new Denied(400);
        return new { id = Attach(c.Id, c.Actor, upload.Kind, upload.Data, upload.Category) };
    }

    object McpEvidence(McpCall c, Guid batch, Guid run, Guid requestId, string text)
    {
        if (string.IsNullOrWhiteSpace(text) || text.Length > 16384) throw new Denied(400);
        return IntegrationEvidence(c.User, c.Key, Batch(batch), run, requestId, text);
    }

    object McpGitSettings(McpCall c)
    {
        var grant = Require(c.Id, c.Actor, "write").Members[c.Actor];
        var settings = GitHubSettings.Read(c.Id);
        return new { settings.Repositories, message = GitMessage,
            canPost = McpCommands["post_github_comment"].Allowed(c) &&
                grant.Allows("environment") && settings.AllowPost && !string.IsNullOrWhiteSpace(settings.Token) };
    }

    object McpChange(McpCall c, int number, OpsDeploymentInput input)
    {
        if (number <= 0) throw new Denied(400);
        if (input.Action is "approve" or "authorize" or "confirm" or "defer") c.Need("approvals", "write");
        if (input.Action is "apply" or "rollback" or "authorize") c.Need("operations", "manage");
        return RecordDeployment(c.Id, c.User, number, input);
    }

    object McpConnectWork(McpCall c, int number, WorkConnection input)
    {
        if (input.Audience is "public" or "inherit") c.Need("publication", "write");
        if (input.Issue is Guid issue) c.CheckIssue(issue);
        return UpdateWorkLinks(c.Id, c.User, number, input);
    }

    object McpCreatePull(McpCall c, PrCreate input)
    {
        if (input.Issues == null || input.Issues.Length > 16) throw new Denied(400);
        foreach (var id in input.Issues) c.CheckIssue(id);
        if (input.External.HasValue || PrRepo(c.Id, input.Repository).Mode == "linked") c.Need("github", "write");
        return NewPr(c.Id, c.User, input);
    }

    object McpPull(McpCall c, int number, PrCommand cmd)
    {
        if (cmd.Action is "approve" or "changes" or "merge" or "pass" or "fail" or "acknowledge")
            c.Need("approvals", "write");
        if (cmd.Action is "pass" or "fail") c.Need("evidence", "write");
        if (cmd.Action is "publish" or "merge" || cmd.PublishReady) c.Need("publication", "write");
        if (cmd.Action is "bind" or "link" || cmd.Issue != null) c.Need("issues", "write");
        if (cmd.Issue is Guid id) c.CheckIssue(id);
        if (cmd.Action is "comment" or "inline" or "reply" or "resolve" or "unresolve") c.Need("comments", "write");
        if (cmd.Action is "sync" or "merge" or "publish" || PrRead(c.Id, number).Linked)
        {
            c.Need("github", "write");
            if (cmd.Action is not ("sync" or "cancel")) c.Need("publication", "write");
        }
        return ChangePr(c.Id, number, c.User, cmd);
    }

    object McpModeration(McpCall c, ModerationEdit? edit)
    {
        if (edit?.Action is "grant" or "revoke") c.Need("moderation", "manage");
        if (edit?.Action == "hide") c.Need("publication", "write");
        Moderate(c.Id, c.User, edit);
        var visible = ExternalPosts(c.Id).Where(x => !DeniesAi(c.Id, x.Issue)).Select(x => {
            var ban = Blocked(c.Id, x.Author);
            return new { x.Number, poster = PostingName(x.Author), blocked = ban != null, until = ban?.Until };
        }).ToArray();
        if (c.Allows("moderation", "manage") && c.Allows("members"))
            return new { revision = ModerationVersion(c.Id), posts = visible,
                candidates = ModeratorCandidates(Find(c.Id, c.Actor)).ToArray() };
        return new { revision = ModerationVersion(c.Id), posts = visible };
    }

    object McpLocale(McpCall c, string language, string? key, LocaleCommand? edit)
    {
        var project = DocumentPublisher(c.Id, c.User);
        var book = ActiveGuestBook(c.Id) ?? throw new Denied(409);
        var sources = LocaleSources(c.Id, book, key);
        bool Visible(string name)
        {
            if (!sources.TryGetValue(name, out var source) || source.Restricted || source.LocalOnly) return false;
            if (name.StartsWith("doc-", StringComparison.Ordinal))
                return c.Allows(name == "doc-charter" ? "charter" : "documents");
            if (name.StartsWith("issue-", StringComparison.Ordinal)) return c.Allows("issues") && source.Allowed;
            if (name.StartsWith("comment-", StringComparison.Ordinal)) return c.Allows("comments") && source.Allowed;
            return true;
        }
        if (key != null && !Visible(key)) throw new Denied(403);
        if (edit != null)
        {
            if (edit.Keys == null || edit.Keys.Any(x => x == null || !Visible(x)) ||
                edit.TranslationOnlyKeys is { Length: > 0 }) throw new Denied(403);
            if (edit.Action == "hide") c.Need("publication", "write");
            if (edit.Action == "publish" || edit.Action is "request" or "draft" &&
                ReviewEnabled(project, book, ReviewRule(c.Id, language)))
            {
                c.Need("publication", "write");
                c.Need("approvals", "write");
            }
            LocaleSettings(c.Id, c.User, language, key, edit);
            return new { edit.Action, count = edit.Keys.Length };
        }
        var result = LocaleSettings(c.Id, c.User, language, key);
        if (key != null) return result;
        var json = JsonSerializer.SerializeToElement(result, JsonSerializerOptions.Web);
        return new {
            version = json.GetProperty("version"), book.Revision, stopped = json.GetProperty("stopped"),
            items = json.GetProperty("items").EnumerateArray()
                .Where(x => Visible(x.GetProperty("key").GetString()!)).ToArray()
        };
    }
}
