using System.Text.Json.Serialization;

record WorkspaceDisplay(int Revision, int Level, string[] Extras);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record DisplayChange(int? Revision, int? Level, string[]? Extras);

sealed partial class Store
{
    public static readonly string[][] DisplayLevels = [
        [],
        ["verification", "replay"],
        ["documents", "decisions", "records", "pulls", "operations", "tools"],
        ["charter", "chamber", "audit", "cloud"]
    ];

    // Only new projects get a light preset. Absence is the pre-upgrade workspace.
    WorkspaceDisplay DisplayAt(Guid id) =>
        Load<WorkspaceDisplay>($"workspace-display/{id}") ?? new(0, DisplayLevels.Length - 1, []);

    public WorkspaceDisplay ReadDisplay(Guid id, Guid user)
    {
        Find(id, user);
        return DisplayAt(id);
    }

    public WorkspaceDisplay ChangeDisplay(Guid id, Guid actor, DisplayChange change)
    {
        Require(id, actor, "manage");
        if (change.Revision is null or < 0 || change.Level is not int level ||
            level < 0 || level >= DisplayLevels.Length || change.Extras is not { } extras)
            throw new Denied(400);
        var ordered = DisplayLevels.Skip(level + 1).SelectMany(group => group).Where(extras.Contains).ToArray();
        if (ordered.Length != extras.Length) throw new Denied(400);
        var previous = DisplayAt(id);
        if (previous.Revision != change.Revision) throw new Denied(409);
        if (previous.Level == level && previous.Extras.SequenceEqual(ordered)) return previous;

        // Advancing the membership revision here would invalidate invitations and role-dependent work.
        var next = new WorkspaceDisplay(checked(previous.Revision + 1), level, ordered);
        Save($"workspace-display/{id}", next);
        Log(id, actor, "project.display", id, $"v{next.Revision} level={level} extras={string.Join(',', ordered)}");
        return next;
    }
}
