record ProjectTag(Guid Id, string Label, string Color);
record TagCatalog(int Revision, ProjectTag[] Items);
record TagEdit(int Revision, Guid? Id = null, string? Label = null, string? Color = null, bool Remove = false);

sealed partial class Store
{
    TagCatalog TagsFor(Guid project) => Load<TagCatalog>($"tags/{project}") ?? new(0, []);

    public TagCatalog ManagedTags(Guid project, Human actor)
    {
        Require(project, actor.Id, "manage");
        return TagsFor(project);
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
        Save($"tags/{project}", next);
        Log(project, actor.Id, input.Remove ? "tag.delete" : index < 0 ? "tag.create" : "tag.edit", id, $"v{next.Revision}");
        return next;
    }
}
