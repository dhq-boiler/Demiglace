using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

record TriageRegistration(int Revision = 0, IssueAgent? Agent = null, int Policy = 0, Guid Term = default,
    string? Digest = null, int After = 0, TriageAdvance? Advance = null);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record TriageRegistrationEdit(string Action, [property:JsonRequired] int Revision, int Policy,
    string? Target = null, bool Consent = false);
record TriageInbox(List<Guid> Issues);
record InitialTagJob(Guid Request, Guid Issue, int Revision, int Registration, int Control,
    int Catalog, bool External, string State, DateTimeOffset Created, DateTimeOffset? Until = null,
    int[]? Answer = null, int AdvanceRevision = 0);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record TriageRunnerRequest(string Action, Guid Request = default, Guid Issue = default,
    int[]? Selection = null, string? Reason = null);
record RetryInitialTags(Guid Request, int Revision, int Registration);
record InitialTagStatus(string State, Guid Request, int Registration, bool CanRetry);

static partial class AccessApi
{
    sealed class TriageRunnerEndpoint {}
    static void MapAutomaticTriage(RouteGroupBuilder group, RouteGroupBuilder issues)
    {
        group.MapPost("/{id:guid}/tags/triage/automatic", (HttpContext c, Guid id, TriageRegistrationEdit input) =>
            Results.Ok(Db(c).ConfigureTriage(id, Actor(c), input)));
        group.MapPut("/{id:guid}/tags/triage/advance", (HttpContext c, Guid id, TriageAdvanceEdit input) =>
            Results.Ok(Db(c).ConfigureTriageAdvance(id, Actor(c), input)));
        group.MapPost("/{id:guid}/triage-runner", (HttpContext c, Guid id, TriageRunnerRequest input) =>
            Results.Ok(Db(c).RunTagTriage(id, input))).WithMetadata(new TriageRunnerEndpoint());
        issues.MapPost("/{issue:guid}/triage/requeue", (HttpContext c, Guid id, Guid issue, RetryInitialTags edit) =>
            Results.Ok(Db(c).RequeueTriage(id, issue, Actor(c), edit)));
    }
}

sealed partial class Store
{
    const int MaxTriageQueue = 256;
    static string AutoTagRoot(Guid project) => $"initial-tags/{project}";
    static string JobPath(Guid project, Guid issue) => $"{AutoTagRoot(project)}/jobs/{issue}";
    TriageRegistration Registration(Guid id) => Load<TriageRegistration>(AutoTagRoot(id)) ?? new();
    TriageInbox TriageQueue(Guid id) => Load<TriageInbox>($"{AutoTagRoot(id)}/queue") ?? new([]);
    InitialTagJob? InitialTags(Guid id, Guid issue) => Load<InitialTagJob>(JobPath(id, issue));

    bool AuthorizedTriage(Project p, TriageRegistration binding)
    {
        if (binding.Agent is not {} agent || binding.Digest == null ||
            !CanOwnAgent(p, agent.Owner) || !p.Members[agent.Owner].Allows("manage") ||
            !p.Members[agent.Owner].Allows("po") || TermFor(p.Id, agent.Owner, "access-owner") != binding.Term)
            return false;
        var policy = TagTriageFor(p.Id);
        var agents = Agents(p.Id);
        return policy.Enabled && binding.Policy == policy.Revision &&
            policy.Targets.Contains(AssigneeKey(agent.Owner, agent.Name)) && agents.Items.Contains(agent) &&
            agents.Policies?.Any(x => x.Agent == agent && x.Permissions.Contains("read")) == true;
    }

    bool AcceptingTriage(Project p) => AuthorizedTriage(p, Registration(p.Id)) && !AiControl(p.Id).Stopped;

    object AutomaticTagStatus(Project p, Guid viewer)
    {
        var binding = Registration(p.Id);
        var heartbeat = Load<RunnerHeartbeat>($"{AutoTagRoot(p.Id)}/pulse");
        return new {
            binding.Revision, registered = binding.Agent != null, agent = binding.Agent?.Name,
            enabled = AuthorizedTriage(p, binding), stopped = AiControl(p.Id).Stopped,
            online = binding.Agent != null && heartbeat?.At >= DateTimeOffset.UtcNow.AddMinutes(-2),
            pending = TriageQueue(p.Id).Issues.Count,
            advance = AdvanceStatus(p, binding, viewer),
            canEnroll = p.Members[viewer].Allows("po") && CanOwnAgent(p, viewer)
        };
    }

    public object ConfigureTriage(Guid id, Human actor, TriageRegistrationEdit edit)
    {
        var p = Require(id, actor.Id, "manage");
        var prior = Registration(id);
        var rule = TagTriageFor(id);
        if (prior.Revision != edit.Revision || rule.Revision != edit.Policy) throw new Denied(409);
        if (edit.Action == "disable")
        {
            if (prior.Agent == null) throw new Denied(409);
            RetireAutomaticTriage(id, actor.Id);
            return AutomaticTagStatus(p, actor.Id);
        }
        if (edit.Action != "enroll" || !edit.Consent) throw new Denied(400);
        if (prior.Agent != null || AiControl(id).Stopped) throw new Denied(409);
        var agent = Agents(id).Items.SingleOrDefault(a => a.Owner == actor.Id &&
            AssigneeKey(a.Owner, a.Name) == edit.Target) ?? throw new Denied(403);
        // This credential is never a member key and cannot exercise any other integration scope.
        var token = "dt1." + Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
        var next = new TriageRegistration(checked(prior.Revision + 1), agent, rule.Revision,
            TermFor(id, actor.Id, "access-owner"), Hash(Encoding.ASCII.GetBytes(token)), Count($"count/{id}"));
        if (!AuthorizedTriage(p, next)) throw new Denied(403);
        Save(AutoTagRoot(id), next);
        ChangeList(id);
        Log(id, actor.Id, "tags.auto.enable", id, $"v{next.Revision} {agent.Name} after={next.After} policy={rule.Revision} Codex");
        return new { next.Revision, next.After, token };
    }

    void RetireAutomaticTriage(Guid id, Guid? actor)
    {
        var prior = Registration(id);
        if (prior.Agent == null) return;
        Save(AutoTagRoot(id), new TriageRegistration(checked(prior.Revision + 1)));
        Save($"{AutoTagRoot(id)}/queue", new TriageInbox([]));
        Save($"{AutoTagRoot(id)}/pulse", new RunnerHeartbeat(DateTimeOffset.UnixEpoch));
        ChangeList(id);
        Log(id, actor, "tags.auto.disable", id, $"v{prior.Revision + 1}");
    }

    public void AuthenticateTriageRunner(HttpContext c)
    {
        var value = c.Request.Headers.Authorization.ToString();
        if (c.Request.Headers.ContainsKey("Origin") || !Guid.TryParse(c.Request.RouteValues["id"]?.ToString(), out var id) ||
            value.Length != 75 || !value.StartsWith("Bearer dt1.", StringComparison.Ordinal) ||
            Registration(id).Digest is not {} digest ||
            !CryptographicOperations.FixedTimeEquals(Convert.FromHexString(digest), SHA256.HashData(Encoding.ASCII.GetBytes(value[7..]))))
            throw new Denied(401);
    }

    void TrackTriage(Guid id, InitialTagJob job, Guid? actor)
    {
        Save(JobPath(id, job.Issue), job);
        Log(id, actor, "tags.auto." + job.State, job.Issue, $"v{job.Revision} registration={job.Registration} request={job.Request}");
        ChangeList(id);
    }

    void QueueInitialTags(Project p, Issue item, bool external)
    {
        var registration = Registration(p.Id);
        if (item.Number <= registration.After || !AuthorizedTriage(p, registration)) return;
        var control = AiControl(p.Id, item.Id);
        // A guest posting while automation is paused was never shown the transfer notice.
        if (control.Stopped && external) return;
        var queue = TriageQueue(p.Id);
        var reason = control.Stopped ? "stopped" : queue.Issues.Count >= MaxTriageQueue ? "full" : "queued";
        var job = new InitialTagJob(Guid.NewGuid(), item.Id, item.Revision, registration.Revision, control.Revision,
            TagsFor(p.Id).Revision, external, reason, DateTimeOffset.UtcNow,
            AdvanceRevision: registration.Advance?.Revision ?? 0);
        if (reason == "queued")
        {
            queue.Issues.Add(item.Id);
            Save($"{AutoTagRoot(p.Id)}/queue", queue);
        }
        TrackTriage(p.Id, job, registration.Agent!.Owner);
    }

    // Reject contact details, internal addresses and long opaque values even in ordinary prose.
    static readonly Regex TriagePrivate = new(
        @"(?:[a-z]:[\\/]|\\\\|(?:^|[\s(])/(?:home|users|var|etc|opt|root|mnt|tmp)/|(?:\d{1,3}\.){3}\d{1,3}|localhost|(?:\+?\d[ -]?){10,}|[a-z0-9_-]{32,}|[a-z][a-z0-9_-]{1,16}\.[a-f0-9]{16,}|(?:token|secret|pwd|認証情報|パスワード|秘密鍵)\s*[:=：]|[\w.+-]+@[\w.-]+|[a-z]+://)",
        RegexOptions.NonBacktracking | RegexOptions.CultureInvariant | RegexOptions.IgnoreCase);

    static bool SafeTagInput(IssueFields fields, TagCatalog catalog)
    {
        if (fields.Type is not ("feature" or "improvement" or "bug" or "task") ||
            catalog.Items.Length is < 1 or > 128) return false;
        string[] parts = [fields.Title, fields.Body ?? "", ..catalog.Items.Select(t => t.Label)];
        try
        {
            foreach (var part in parts)
            {
                CheckGuestText(part);
                if (TriagePrivate.IsMatch(part.Normalize(NormalizationForm.FormKC))) return false;
            }
            return !TranslationBlocked(parts) && !UntrustedText.Unsafe(string.Join("\n", parts));
        }
        catch (Denied e) when (e.Status == 422) { return false; }
        catch (ArgumentException) { return false; }
    }

    bool TriageVisible(Guid id, InitialTagJob job, Issue item) =>
        !job.External || Blocked(id, item.Reporter) == null &&
        ActiveGuestBook(id)?.Items.GetValueOrDefault(item.Id)?.Ticket is { Body: not null } ticket &&
        ticket.Title == item.Fields.Title && ticket.Body == item.Fields.Body && ticket.Type == item.Fields.Type;

    string? TriageBlock(Project p, TriageRegistration registration, InitialTagJob job, Issue item, TagCatalog catalog)
    {
        var id = p.Id;
        var control = AiControl(id, item.Id);
        if (control.Stopped || job.Control != control.Revision) return "stopped";
        if (registration.Revision != job.Registration || !AuthorizedTriage(p, registration)) return "revoked";
        if (item.Number <= registration.After || item.State != "open" || item.Resolution != null ||
            item.Revision != job.Revision || job.Catalog != catalog.Revision ||
            Governance(id, item.Id) != null || LockedForApproval(id, item) ||
            !NeedsFirstTag(id, item, TagReference(id, item))) return "changed";
        if (!TriageVisible(id, job, item)) return "hidden";
        if (DateTimeOffset.UtcNow - job.Created > TimeSpan.FromHours(24) ||
            job.Until <= DateTimeOffset.UtcNow) return "expired";
        if (!SafeTagInput(item.Fields, catalog)) return "unsafe";
        return null;
    }

    InitialTagStatus? InitialStatus(Project p, Issue item, Guid viewer)
    {
        var job = InitialTags(p.Id, item.Id);
        if (job == null) return null;
        var registration = Registration(p.Id);
        var state = job.State;
        if (state is "queued" or "claimed")
            state = TriageBlock(p, registration, job, item, TagsFor(p.Id)) ?? state;
        return new(state, job.Request, registration.Revision,
            job.Until == null && state is not ("queued" or "revoked" or "hidden") &&
            SafeTagInput(item.Fields, TagsFor(p.Id)) && NeedsFirstTag(p.Id, item, TagReference(p.Id, item)) &&
            Governance(p.Id, item.Id) == null && !LockedForApproval(p.Id, item) &&
            item.State == "open" && registration.Revision == job.Registration && TriageVisible(p.Id, job, item) &&
            registration.Agent?.Owner == viewer && AcceptingTriage(p) && !DeniesAi(p.Id, item.Id));
    }

    public object RequeueTriage(Guid id, Guid issue, Human actor, RetryInitialTags edit)
    {
        var p = Require(id, actor.Id, "manage");
        var item = GetIssue(id, issue);
        var previous = InitialTags(id, issue);
        if (previous == null || previous.Request != edit.Request || edit.Revision != item.Revision ||
            edit.Registration != previous.Registration || InitialStatus(p, item, actor.Id)?.CanRetry != true ||
            !NeedsFirstTag(id, item, TagReference(id, item))) throw new Denied(409);
        var queue = TriageQueue(id);
        queue.Issues.Remove(issue);
        if (queue.Issues.Count >= MaxTriageQueue) throw new Denied(409);
        if (!SafeTagInput(item.Fields, TagsFor(id))) throw new Denied(422);
        Save($"{AutoTagRoot(id)}/queue", queue);
        QueueInitialTags(p, item, previous.External);
        return InitialStatus(p, item, actor.Id)!;
    }

    public object RunTagTriage(Guid id, TriageRunnerRequest cmd)
    {
        var p = Load<Project>($"project/{id}") ?? throw new Denied(404);
        var binding = Registration(id);
        if (!AuthorizedTriage(p, binding)) throw new Denied(403);
        var agent = binding.Agent!;
        var now = DateTimeOffset.UtcNow;
        var root = AutoTagRoot(id);
        if (cmd.Action == "claim")
        {
            if (cmd.Request != Guid.Empty || cmd.Issue != Guid.Empty || cmd.Selection != null || cmd.Reason != null)
                throw new Denied(400);
            if (Load<RunnerHeartbeat>(root + "/pulse") is not {} pulse || now - pulse.At > TimeSpan.FromSeconds(45))
                Save(root + "/pulse", new RunnerHeartbeat(now));
            if (AiControl(id).Stopped) return new { available = false };
            var queue = TriageQueue(id);
            var catalog = TagsFor(id);
            int removed = 0;
            while (queue.Issues.Count > 0 && removed++ < 16)
            {
                var issue = queue.Issues[0];
                queue.Issues.RemoveAt(0);
                var queued = InitialTags(id, issue);
                if (queued is not { State: "queued", Until: null }) continue;
                var item = GetIssue(id, issue);
                if (TriageBlock(p, binding, queued, item, catalog) is {} reason)
                {
                    TrackTriage(id, queued with { State = reason }, agent.Owner);
                    continue;
                }
                // Consume before returning any text. Neither a lost reply nor a restarted runner may claim it again.
                var claimed = queued with { State = "claimed", Until = now.AddMinutes(5) };
                TrackTriage(id, claimed, agent.Owner);
                Save(root + "/queue", queue);
                return new { available = true, claimed.Request, claimed.Issue, claimed.Until,
                    input = new { item.Fields.Title, item.Fields.Body, item.Fields.Type, tags = catalog.Items.Select(t => t.Label).ToArray() } };
            }
            if (removed > 0) Save(root + "/queue", queue);
            return new { available = false };
        }
        var job = InitialTags(id, cmd.Issue);
        if (job == null || job.Registration != binding.Revision || job.Request != cmd.Request ||
            cmd.Action is not ("check" or "answer")) throw new Denied(409);
        if (job.State == "applied" && cmd.Action == "answer" && cmd.Reason == null &&
            cmd.Selection != null && job.Answer!.SequenceEqual(cmd.Selection))
            return new { job.Request, state = job.State };
        if (job.State != "claimed" || job.Until == null) throw new Denied(409);
        var tags = TagsFor(id);
        var current = GetIssue(id, job.Issue);
        if (TriageBlock(p, binding, job, current, tags) is {} block)
        {
            TrackTriage(id, job with { State = block }, agent.Owner);
            return new { job.Request, state = block };
        }
        if (cmd.Action == "check") return new { job.Request, state = "claimed" };
        if (cmd.Reason is "failed" or "uncertain" or "interrupted" && cmd.Selection == null)
        {
            TrackTriage(id, job with { State = cmd.Reason }, agent.Owner);
            return new { job.Request, state = cmd.Reason };
        }
        var selected = cmd.Selection;
        if (cmd.Reason != null || selected == null || selected.Length is < 1 or > 8 ||
            selected.Distinct().Count() != selected.Length ||
            selected.Any(i => i < 0 || i >= tags.Items.Length)) throw new Denied(400);
        var owner = Load<Human>("user/" + p.Members[agent.Owner].Name) ?? throw new Denied(403);
        SetIssueTags(id, job.Issue, owner, new IssueTagEdit(current.Revision, 0, tags.Revision,
            selected.Select(i => tags.Items[i].Id).ToArray()), agent.Name);
        AdvanceAfterTriage(p, binding, job, owner, current);
        TrackTriage(id, job with { State = "applied", Answer = selected }, agent.Owner);
        return new { job.Request, state = "applied" };
    }
}
