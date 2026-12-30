using System.Text.Json;
using System.Text.Json.Serialization;

record TagTriagePolicy(int Revision, bool Enabled, string[] Targets, string? State = null);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record TagTriageEdit([property: JsonRequired] int Revision, int ProjectRevision, int Directory,
    [property: JsonRequired] bool Enabled, string[] Targets, string? State = null, int? FlowRevision = null);
record TagTriager(string Key, string Name, bool Agent);

sealed partial class Store
{
    static string TagTriageKey(Guid id) => $"tag-triage/{id}";
    TagTriagePolicy TagTriageFor(Guid id) => Load<TagTriagePolicy>(TagTriageKey(id)) ?? new(0, false, []);

    IEnumerable<TagTriager> TagTriagers(Project p, IssueAgents agents)
    {
        foreach (var (owner, grant) in p.Members)
        {
            if (!CanOwnAgent(p, owner)) continue;
            yield return new(AssigneeKey(owner, null), grant.Caption(), false);
            foreach (var rule in agents.Policies ?? [])
                if (rule.Agent.Owner == owner && rule.Permissions.Contains("read") && agents.Items.Contains(rule.Agent))
                    yield return new(AssigneeKey(owner, rule.Agent.Name), $"{rule.Agent.Name} ({grant.Caption()})", true);
        }
    }

    public object TagTriage(Guid project, Human actor, TagTriageEdit? edit = null)
    {
        var p = Require(project, actor.Id, "manage");
        var agents = Agents(project);
        var current = TagTriageFor(project);
        var flow = Flow(project);
        var states = flow.Nodes.Where(n => n.Id != "open" && !flow.End(n.Id)).Select(n => new { n.Id, n.Label }).ToArray();
        var candidates = TagTriagers(p, agents).ToArray();
        if (edit != null)
        {
            if (edit.Revision != current.Revision || edit.ProjectRevision != p.Revision || edit.Directory != agents.Revision ||
                (edit.State != null || current.State != null) && edit.FlowRevision != flow.Revision)
                throw new Denied(409);
            if (edit.Targets == null || edit.Enabled != (edit.Targets.Length > 0) ||
                edit.Targets.Distinct().Count() != edit.Targets.Length) throw new Denied(400);
            if (edit.Targets.Except(candidates.Select(x => x.Key)).Any() ||
                edit.State != null && (!edit.Enabled || !states.Any(n => n.Id == edit.State))) throw new Denied(422);
            if (edit.Enabled != current.Enabled || edit.State != current.State || !current.Targets.ToHashSet().SetEquals(edit.Targets))
                current = SaveTriage(project, actor.Id, current, edit.Enabled, edit.Targets, edit.State);
        }
        return new { current, projectRevision = p.Revision, directory = agents.Revision, candidates, flowRevision = flow.Revision,
            states, automatic = AutomaticTagStatus(p, actor.Id) };
    }

    TagTriagePolicy SaveTriage(Guid project, Guid? actor, TagTriagePolicy prior, bool enabled, string[] targets, string? state)
    {
        var next = new TagTriagePolicy(checked(prior.Revision + 1), enabled, targets, state);
        EndTriageKeys(project, actor, prior);
        RetireAutomaticTriage(project, actor);
        Save(TagTriageKey(project), next);
        ChangeList(project);
        Log(project, actor, "tags.triage", project, $"v{next.Revision} enabled={enabled} state={state} targets={string.Join(',', targets)}");
        return next;
    }

    void EndTriageKeys(Guid project, Guid? actor, TagTriagePolicy rule, Guid? issue = null)
    {
        var owners = rule.Targets.Where(k => k.StartsWith("ai:", StringComparison.Ordinal))
            .Select(k => Guid.Parse(k.Split(':')[1])).Distinct();
        foreach (var owner in owners)
            foreach (var id in ClientList(project, owner).Items)
            {
                var key = Client(id);
                if (key.TriageRevision != null && (issue == null || key.Issue == issue)) Invalidate(key, actor);
            }
    }

    void RetireTagTriager(Guid project, Guid? actor, Guid owner, string? agent = null, bool keepHuman = false)
    {
        var rule = TagTriageFor(project);
        if (!rule.Enabled) return;
        var keep = rule.Targets.Where(k => agent != null ? k != AssigneeKey(owner, agent) :
            (keepHuman || k != AssigneeKey(owner, null)) && !k.StartsWith($"ai:{owner:D}:", StringComparison.Ordinal)).ToArray();
        // Losing the last delegate must not silently grant the first edit to every writer.
        if (keep.Length != rule.Targets.Length) SaveTriage(project, actor, rule, true, keep, rule.State);
    }

    bool NeedsFirstTag(Guid project, Issue issue, IssueRef row)
    {
        if (row.TagRevision > 0 || row.Tags is { Length: > 0 }) return false;
        if (row.Classified is bool known) return !known;
        // Legacy combined edits have no independent tag revision, even after the last tag was removed.
        for (int n = issue.Revision; n > 0; n--)
            if (Load<TimelineVersion>($"versions/{project}/{issue.Id}/{n}")?.item.Fields.Tags is { Length: > 0 })
                return false;
        return true;
    }

    bool WaitingForInitialTags(Guid project, Issue item, string destination, IssueRef? row = null) =>
        item.State != destination && TagTriageFor(project).State == destination &&
        NeedsFirstTag(project, item, row ?? TagReference(project, item));

    void ClaimFirstTags(Guid project, Guid actor, Issue? issue, IssueRef? row, string? agent = null)
    {
        var rule = TagTriageFor(project);
        if (!rule.Enabled && agent == null) return;
        if (issue == null || row == null) throw new Denied(403);
        if (!NeedsFirstTag(project, issue, row))
        {
            if (agent != null) throw new Denied(409);
            return;
        }
        if (!rule.Enabled || !rule.Targets.Contains(AssigneeKey(actor, agent))) throw new Denied(403);
        // Another designated person or agent can finish before an issued key is used.
        EndTriageKeys(project, actor, rule, issue.Id);
    }

    int RequireTriageIssue(Guid project, Guid owner, string agent, Guid issue, out Issue item, out IssueRef row)
    {
        var p = Require(project, owner, "write");
        var rule = TagTriageFor(project);
        if (!rule.Enabled || !rule.Targets.Contains(AssigneeKey(owner, agent)) ||
            !CanOwnAgent(p, owner) || Agents(project).Policies?.Any(r => r.Agent == new IssueAgent(owner, agent)
                && r.Permissions.Contains("read")) != true) throw new Denied(403);
        item = GetIssue(project, issue);
        if (IsGuestProject(project)) RequireTransfer(project, item);
        if (Governance(project, issue) != null || LockedForApproval(project, item)) throw new Denied(403);
        row = TagReference(project, item);
        if (!NeedsFirstTag(project, item, row)) throw new Denied(409);
        return rule.Revision;
    }

    object AgentTriage(Principal principal, Guid issue, bool save, JsonElement input)
    {
        var (user, key) = principal;
        if (key.Issue != issue || key.AgentName == null ||
            RequireTriageIssue(key.Project, user.Id, key.AgentName, issue, out var item, out var row) != key.TriageRevision)
            throw new Denied(403);
        var catalog = TagsFor(key.Project);
        if (!save)
        {
            foreach (var tag in catalog.Items) UntrustedText.RequireSafe(tag.Label);
            return new { issue, item.Revision, row.TagRevision, catalogRevision = catalog.Revision, tags = catalog.Items };
        }
        if (!input.TryGetProperty("tags", out var tags) || tags.ValueKind != JsonValueKind.Array ||
            tags.GetArrayLength() == 0) throw new Denied(400);
        var ids = tags.EnumerateArray().Select(t => t.ValueKind == JsonValueKind.String && t.TryGetGuid(out var id)
            ? id : throw new Denied(400)).ToArray();
        int Version(string name) => input.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number &&
            v.TryGetInt32(out var n) && n >= 0 ? n : throw new Denied(400);
        return SetIssueTags(key.Project, issue, user, new(Version("revision"), Version("tagRevision"),
            Version("catalogRevision"), ids), key.AgentName);
    }
}
