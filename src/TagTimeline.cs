record TagPalette(string?[] Added, string?[] Removed, bool Recovered);
record IssueTagDelta(string?[] Added, string?[] Removed,
    [property: System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    TagPalette? Palette=null)
{
    public string MemberText() => string.Join("、", Added.Where(x=>x!=null).Select(x=>$"追加「{x}」")
        .Concat(Removed.Where(x=>x!=null).Select(x=>$"解除「{x}」")));
}

record TagHistoryPosition(int IssueRevision, int? TagRevision);
record TagTimelineChange(TagHistoryPosition Position, DateTimeOffset At, Guid Actor, IssueTagDelta Delta, string? AgentName=null);

sealed partial class Store
{
    IssueTagDelta? TagDelta(Guid[] before, Guid[] after, Guid project) =>
        before.ToHashSet().SetEquals(after) ? null : TagDelta(before, after, TagsFor(project));

    static IssueTagDelta? TagDelta(Guid[] before, Guid[] after, TagCatalog? catalog)
    {
        var added = after.Except(before).ToArray();
        var removed = before.Except(after).ToArray();
        if (added.Length + removed.Length == 0) return null;
        var tags = catalog?.Items.ToDictionary(x=>x.Id);
        string? Label(Guid id) => tags?.GetValueOrDefault(id)?.Label;
        string? Color(Guid id) => tags?.GetValueOrDefault(id)?.Color;
        return new(added.Select(Label).ToArray(), removed.Select(Label).ToArray(),
            tags == null ? null : new(added.Select(Color).ToArray(),removed.Select(Color).ToArray(),false));
    }

    static IssueTagDelta? LegacyTagDelta(Guid[]? before, IssueTagChange change)
    {
        var delta = before == null ? null : TagDelta(before, change.Tags, null);
        if (delta == null || !change.Text.EndsWith('」')) return delta;
        var parts = change.Text[..^1].Split("」、", StringSplitOptions.None);
        if (parts.Length != delta.Added.Length + delta.Removed.Length) return delta;
        var added = parts.Take(delta.Added.Length).ToArray();
        var removed = parts.Skip(added.Length).ToArray();
        // A label can itself contain the old separator. Only use labels when the whole row agrees with the saved sets.
        return added.All(x=>x.StartsWith("追加「", StringComparison.Ordinal) && x.Length>3) &&
               removed.All(x=>x.StartsWith("解除「", StringComparison.Ordinal) && x.Length>3)
            ? new(added.Select(x=>x[3..]).ToArray(), removed.Select(x=>x[3..]).ToArray()) : delta;
    }

    IEnumerable<(int Revision, TimelineVersion? Version, List<TagTimelineChange> Tags)>
        IssueVersionHistory(Guid project, Issue item, int tagRevision)
    {
        TagCatalog? baseline = null;
        IssueTagDelta? Resolve(Guid[]? before, Guid[] after, IssueTagDelta? saved)
        {
            if (before == null || saved?.Palette != null || before.ToHashSet().SetEquals(after)) return saved;
            // A legacy snapshot only stored IDs. Never match by name or replace a recorded label.
            baseline ??= Load<TagCatalog>(LegacyTagCatalog(project)) ?? TagsFor(project);
            var match = TagDelta(before,after,baseline)!;
            if (saved == null || saved.Added.Concat(saved.Removed).All(x=>x==null))
                return match with { Palette = match.Palette! with { Recovered = true } };
            // Old free-form deltas may list IDs in a different order. Only attach matching colors.
            string?[] Colors(string?[] recorded, string?[] labels, string?[] colors) =>
                recorded.Select((label,i)=>i<labels.Length && label==labels[i] ? colors[i] : null).ToArray();
            return saved with { Palette = new(Colors(saved.Added,match.Added,match.Palette!.Added),
                Colors(saved.Removed,match.Removed,match.Palette.Removed),false) };
        }
        int next = 1;
        IssueTagChange? ReadTags() => next > tagRevision ? null :
            Load<IssueTagChange>(TagHistory(project,item.Id,next)) ?? throw new Denied(409);
        var tags = ReadTags();
        Guid[]? prior = [];
        for (int n = 1; n <= item.Revision; n++)
        {
            var version = Load<TimelineVersion>($"versions/{project}/{item.Id}/{n}");
            var changes = new List<TagTimelineChange>();
            if (version == null) prior = null;
            else
            {
                var current = version.item.Fields.Tags ?? [];
                var delta = Resolve(prior,current,version.TagDelta);
                if (delta != null) changes.Add(new(new(n, null), version.At, version.Id, delta));
                prior = current;
            }
            while (tags?.Revision == n)
            {
                var delta = Resolve(prior,tags.Tags,tags.Delta ?? LegacyTagDelta(prior, tags));
                if (delta != null) changes.Add(new(new(n, next), tags.At, tags.Actor, delta, tags.AgentName));
                prior = tags.Tags;
                next++;
                tags = ReadTags();
            }
            yield return (n, version, changes);
        }
    }
}
