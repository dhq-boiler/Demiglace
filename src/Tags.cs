using System.Text.Json.Serialization;

record ProjectTag(Guid Id, string Label, string Color);
record TagCatalog(int Revision, ProjectTag[] Items,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] bool? CanTriage = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? TriageState = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] bool AutomaticTriage = false);
record TagEdit(int Revision, Guid? Id = null, string? Label = null, string? Color = null, bool Remove = false);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record IssueTagEdit([property: JsonRequired] int Revision, [property: JsonRequired] int TagRevision,
    [property: JsonRequired] int CatalogRevision, Guid[] Tags);
record IssueTagChange(int Revision, DateTimeOffset At, Guid Actor, Guid[] Tags, string Text, IssueTagDelta? Delta=null, string? AgentName=null);

sealed partial class Store
{
    static string LegacyTagCatalog(Guid project) => $"legacy-tag-catalog/{project}";

    TagCatalog TagsFor(Guid project) => Load<TagCatalog>($"tags/{project}") ?? new(0, []);

    static void ValidateTags(TagCatalog catalog, Guid[] tags)
    {
        if (tags == null || tags.Distinct().Count() != tags.Length) throw new Denied(400);
        if (tags.Except(catalog.Items.Select(t => t.Id)).Any()) throw new Denied(422);
    }

    static string TagHistory(Guid project, Guid issue, int n) => $"issue-tags/{project}/{issue}/{n}";

    IssueRef TagReference(Guid project, Issue item) => TagReference(item,
        Load<List<IssueRef>>($"refs/{project}/{(item.Number-1)/PageSize}") ?? throw new Denied(409));

    IssueRef TagReference(Issue item, List<IssueRef> refs)
    {
        var row = refs.ElementAtOrDefault((item.Number-1)%PageSize);
        if (row == null || row.Id != item.Id) throw new Denied(409);
        if (row.Revision == 0) return Summary(item);
        return row.Revision == item.Revision ? row : throw new Denied(409);
    }

    TagCatalog VisibleTags(Project project, Guid actor)
    {
        var catalog = TagsFor(project.Id);
        var rule = TagTriageFor(project.Id);
        return rule.Enabled ? catalog with { TriageState = rule.State, AutomaticTriage = AcceptingTriage(project),
            CanTriage = project.Members[actor].Allows("write") &&
            rule.Targets.Contains(AssigneeKey(actor, null)) } : catalog;
    }

    public object SetIssueTags(Guid project, Guid issue, Human actor, IssueTagEdit edit, string? agent = null)
    {
        Require(project, actor.Id, "write");
        var item = GetIssue(project, issue);
        if (Governance(project, issue) != null || LockedForApproval(project, item)) throw new Denied(403);
        var key = $"refs/{project}/{(item.Number-1)/PageSize}";
        var refs = Load<List<IssueRef>>(key) ?? throw new Denied(409);
        var row = TagReference(item, refs);
        var catalog = TagsFor(project);
        if (edit.Revision != item.Revision || edit.TagRevision != row.TagRevision ||
            edit.CatalogRevision != catalog.Revision) throw new Denied(409);
        ValidateTags(catalog, edit.Tags);
        if (edit.Tags.Length > 0) ClaimFirstTags(project, actor.Id, item, row, agent);
        var previous = row.Tags ?? [];
        if (!previous.ToHashSet().SetEquals(edit.Tags))
        {
            // Keep the issue and review snapshots immutable. Only the list carries the live classification.
            var next = checked(row.TagRevision + 1);
            var tags = catalog.Items.Where(t => edit.Tags.Contains(t.Id)).Select(t => t.Id).ToArray();
            var delta = TagDelta(previous, tags, catalog)!;
            var at = DateTimeOffset.UtcNow;
            row = row with { Tags = tags, TagRevision = next, Classified = true };
            refs[(item.Number-1)%PageSize] = row;
            Save(key, refs);
            ChangeList(project);
            Save(TagHistory(project, issue, next), new IssueTagChange(item.Revision, at,
                actor.Id, tags, delta.MemberText(), delta, agent));
            PublishTagChange(project, issue, new(item.Revision, next), at, delta);
            Log(project, actor.Id, "issue.tags", issue,
                $"v{item.Revision} tags={next} catalog={catalog.Revision} [{string.Join(',', tags)}]" +
                (agent == null ? "" : $" agent={agent}"));
        }
        return new { item.Id, item.Number, item.Revision, row.TagRevision, row.Tags };
    }

    public TagCatalog ManagedTags(Guid project, Human actor)
    {
        return VisibleTags(Require(project, actor.Id, "manage"), actor.Id);
    }

    public TagCatalog EditTag(Guid project, Human actor, TagEdit input)
    {
        Require(project, actor.Id, "manage");
        var catalog = TagsFor(project);
        if (input.Revision != catalog.Revision) throw new Denied(409);
        var items = catalog.Items.ToList();
        var id = input.Id ?? Guid.NewGuid();
        var index = items.FindIndex(t => t.Id == id);
        if (input.Id != null && index < 0) throw new Denied(404);
        if (input.Remove)
        {
            if (index < 0) throw new Denied(400);
            int count = Count($"count/{project}");
            for (int page = 0; page * PageSize < count; page++)
            {
                var refs = Load<List<IssueRef>>($"refs/{project}/{page}") ?? throw new Denied(409);
                if (refs.Any(r => r.Tags?.Contains(id) == true)) throw new Denied(422);
            }
            items.RemoveAt(index);
        }
        else
        {
            var label = input.Label?.Trim().Normalize();
            if (string.IsNullOrEmpty(label) || label.Length > 40 || label.Any(char.IsControl) ||
                input.Color is not { Length: 7 } color || color[0] != '#' || !color.Skip(1).All(char.IsAsciiHexDigit))
                throw new Denied(400);
            if (items.Any(t => t.Id != id && StringComparer.OrdinalIgnoreCase.Equals(t.Label, label)))
                throw new Denied(422);
            var tag = new ProjectTag(id, label, color.ToLowerInvariant());
            if (index < 0) items.Add(tag);
            else items[index] = tag;
        }
        var next = new TagCatalog(checked(catalog.Revision + 1), items.ToArray());
        // Freeze one pre-edit catalog so renaming or deleting a tag cannot rewrite legacy timelines.
        if (index >= 0 && Load<TagCatalog>(LegacyTagCatalog(project)) == null)
            Save(LegacyTagCatalog(project),catalog);
        Save($"tags/{project}", next);
        ChangeList(project);
        Log(project, actor.Id, input.Remove ? "tag.delete" : index < 0 ? "tag.create" : "tag.edit", id, $"v{next.Revision}");
        return ManagedTags(project, actor);
    }
}
