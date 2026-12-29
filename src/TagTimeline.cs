record IssueTagDelta(string?[] Added, string?[] Removed)
{
    public string MemberText() => string.Join("、", Added.Where(x=>x!=null).Select(x=>$"追加「{x}」")
        .Concat(Removed.Where(x=>x!=null).Select(x=>$"解除「{x}」")));
}

record TagHistoryPosition(int IssueRevision, int? TagRevision);
record TagTimelineChange(TagHistoryPosition Position, DateTimeOffset At, Guid Actor, IssueTagDelta Delta);

sealed partial class Store
{
    IssueTagDelta? TagDelta(Guid[] before, Guid[] after, Guid project) =>
        before.ToHashSet().SetEquals(after) ? null : TagDelta(before, after, TagsFor(project));

    static IssueTagDelta? TagDelta(Guid[] before, Guid[] after, TagCatalog? catalog)
    {
        var labels = catalog?.Items.ToDictionary(x=>x.Id,x=>x.Label);
        string? Label(Guid id) => labels?.GetValueOrDefault(id);
        var added = after.Except(before).Select(Label).ToArray();
        var removed = before.Except(after).Select(Label).ToArray();
        return added.Length + removed.Length == 0 ? null : new(added, removed);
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
                // The catalog may have changed since this version. It cannot supply missing historical names.
                var delta = version.TagDelta ?? (prior == null ? null : TagDelta(prior, current, null));
                if (delta != null) changes.Add(new(new(n, null), version.At, version.Id, delta));
                prior = current;
            }
            while (tags?.Revision == n)
            {
                var delta = tags.Delta ?? LegacyTagDelta(prior, tags);
                if (delta != null) changes.Add(new(new(n, next), tags.At, tags.Actor, delta));
                prior = tags.Tags;
                next++;
                tags = ReadTags();
            }
            yield return (n, version, changes);
        }
    }
}
