using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record LimitedGroupInput(int ProjectRevision, int AccountRevision, int Revision, string? Name, Guid[]? Members);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record LimitedPostInput(int GroupRevision, string? Title, string? Text);

sealed partial class Store
{
    const int LimitedGroupCap = 32;
    const int LimitedMemberCap = 128;
    const int LimitedPageSize = 20;

    sealed record LimitedVersion(int Value);
    sealed record LimitedReference(Guid Id);
    sealed record LimitedSeat(Guid Id, Guid ReadTerm, int FromRevision, string Name);
    sealed record LimitedGroup(Guid Id, string Name, int Revision, Dictionary<Guid, LimitedSeat> Seats);
    sealed record LimitedChange(int Revision, DateTimeOffset At, string By, string[] Added, string[] Removed);
    sealed record LimitedPost(Guid Id, Guid Group, int GroupRevision, Guid? Issue, Guid? Parent, int Sequence,
        Guid[] Audience, string Author, DateTimeOffset At, string? Title, string Text);

    static string LimitedKey(Guid project) => $"limited/{project}";
    static string LimitedReadKey(Guid project, Guid person) => $"{LimitedKey(project)}/project-read/{person}";
    static string LimitedGroupKey(Guid project, Guid group) => $"{LimitedKey(project)}/groups/{group}";
    static string LimitedStream(Guid project, Guid group, Guid? issue, Guid? parent) =>
        $"{LimitedGroupKey(project, group)}/streams/{issue:D}/{parent:D}";

    int LimitedAccountRevision(Guid project) =>
        Load<LimitedVersion>($"{LimitedKey(project)}/accounts")?.Value ?? 0;

    void UpdateLimitedProjectRead(Guid project, Guid person, Grant? before, Grant? after)
    {
        if (project != DogfoodingProject || project == Guid.Empty) return;
        if (before?.Allows("read") == true && after?.Allows("read") == true) return;
        var key = LimitedReadKey(project, person);
        if (Load<LimitedReference>(key) is not null) Save(key, new LimitedReference(Guid.NewGuid()));
    }

    void ResetLimitedProjectRead(Guid project, Guid person)
    {
        if (project != DogfoodingProject || project == Guid.Empty) return;
        Save(LimitedReadKey(project, person), new LimitedReference(Guid.NewGuid()));
        Save($"{LimitedKey(project)}/accounts", new LimitedVersion(checked(LimitedAccountRevision(project) + 1)));
    }

    Project LimitedProject(Guid project, Human actor)
    {
        if (project != DogfoodingProject || project == Guid.Empty) throw new Denied(404);
        CurrentAccount(actor);
        return Require(project, actor.Id, "read");
    }

    LimitedGroup ReadLimitedGroup(Guid project, Guid group) =>
        Load<LimitedGroup>(LimitedGroupKey(project, group)) ?? throw new Denied(404);

    Guid[] LimitedGroups(Guid project) =>
        Load<Guid[]>($"{LimitedKey(project)}/groups") ?? [];

    LimitedSeat? ActiveLimitedSeat(Project project, LimitedGroup group, Guid person)
    {
        if (!group.Seats.TryGetValue(person, out var seat) || seat.ReadTerm == Guid.Empty ||
            !DocumentReviewer(project, person, "read") ||
            Load<LimitedReference>(LimitedReadKey(project.Id, person))?.Id != seat.ReadTerm) return null;
        return seat;
    }

    public object LimitedDirectory(Guid project, Human actor)
    {
        var p = LimitedProject(project, actor);
        var groups = LimitedGroups(project).Select(id => ReadLimitedGroup(project, id)).ToArray();
        var mine = groups.Where(group => ActiveLimitedSeat(p, group, actor.Id) != null)
            .Select(group => new { group.Id, group.Name, group.Revision }).ToArray();
        var management = p.Members[actor.Id].Allows("po") ? new
        {
            projectRevision = p.Revision,
            accountRevision = LimitedAccountRevision(project),
            candidates = p.Members.Where(m => DocumentReviewer(p, m.Key, "read"))
                .Select(m => new { id = m.Key, name = m.Value.Caption(), self = m.Key == actor.Id }).ToArray(),
            groups = groups.Select(group => new
            {
                group.Id, group.Name, group.Revision,
                members = group.Seats.Keys.Where(person => ActiveLimitedSeat(p, group, person) != null).ToArray()
            }).ToArray()
        } : null;
        if (!p.Members[actor.Id].Allows("read") ||
            (management is not null && !p.Members[actor.Id].Allows("po"))) throw new Denied(403);
        return new { groups = mine, canWrite = p.Members[actor.Id].Allows("write"), management };
    }

    public object SaveLimitedGroup(Guid project, Human actor, Guid? id, LimitedGroupInput input)
    {
        var p = LimitedProject(project, actor);
        if (!p.Members[actor.Id].Allows("po")) throw new Denied(403);
        if (p.Revision != input.ProjectRevision || LimitedAccountRevision(project) != input.AccountRevision)
            throw new Denied(409);
        var old = id is Guid existing ? ReadLimitedGroup(project, existing) : null;
        if (input.Revision != (old?.Revision ?? 0)) throw new Denied(409);
        if ((old is null && string.IsNullOrWhiteSpace(input.Name)) || (old is not null && input.Name != null) ||
            input.Name is { Length: >80 } || input.Name?.Any(char.IsControl) == true ||
            input.Members is not { Length: <= LimitedMemberCap } ||
            input.Members.Distinct().Count() != input.Members.Length) throw new Denied(400);
        var groupId = old?.Id ?? Guid.NewGuid();
        var groups = LimitedGroups(project);
        var name = old?.Name ?? input.Name!.Trim();
        if (old is null) CheckPostText(name);
        if (old is null && (groups.Length >= LimitedGroupCap ||
            groups.Any(other => string.Equals(ReadLimitedGroup(project, other).Name, name, StringComparison.OrdinalIgnoreCase))))
            throw new Denied(409);
        if (input.Members.Any(person => !DocumentReviewer(p, person, "read"))) throw new Denied(409);

        var revision = checked((old?.Revision ?? 0) + 1);
        var seats = new Dictionary<Guid, LimitedSeat>();
        var added = new List<string>();
        foreach (var person in input.Members)
        {
            var active = old is null ? null : ActiveLimitedSeat(p, old, person);
            if (active is not null)
            {
                seats.Add(person, active);
                continue;
            }
            if (person == actor.Id) throw new Denied(403);
            var key = LimitedReadKey(project, person);
            var term = Load<LimitedReference>(key);
            if (term is null)
            {
                term = new LimitedReference(Guid.NewGuid());
                Save(key, term);
            }
            var account = p.Members[person].Name;
            seats.Add(person, new LimitedSeat(Guid.NewGuid(), term.Id, revision, account));
            added.Add(account);
        }
        var removed = old?.Seats.Where(s => seats.GetValueOrDefault(s.Key)?.Id != s.Value.Id)
            .Select(s => s.Value.Name).ToArray() ?? [];
        if (!p.Members[actor.Id].Allows("po") || !p.Members[actor.Id].Allows("read")) throw new Denied(403);
        if (input.Members.Any(person => !p.Members[person].Allows("read"))) throw new Denied(409);
        if (old is not null && added.Count == 0 && removed.Length == 0) return new { id = groupId, old.Revision };

        var groupKey = LimitedGroupKey(project, groupId);
        Save(groupKey, new LimitedGroup(groupId, name, revision, seats));
        Save($"{groupKey}/audit/{revision}", new LimitedChange(revision, DateTimeOffset.UtcNow, actor.Name,
            added.ToArray(), removed));
        if (old is null) Save<Guid[]>($"{LimitedKey(project)}/groups", [.. groups, groupId]);
        return new { id = groupId, revision };
    }

    public object LimitedGroupAudit(Guid project, Human actor, Guid group, int? before)
    {
        var p = LimitedProject(project, actor);
        if (!p.Members[actor.Id].Allows("po")) throw new Denied(403);
        var current = ReadLimitedGroup(project, group);
        if (before is <= 1 || before > current.Revision) throw new Denied(400);
        int start = before.HasValue ? before.Value - 1 : current.Revision;
        int end = Math.Max(1, start - LimitedPageSize + 1);
        var items = new List<LimitedChange>();
        for (int revision = start; revision >= end; revision--)
            items.Add(Load<LimitedChange>($"{LimitedGroupKey(project, group)}/audit/{revision}") ?? throw new Denied(503));
        if (!p.Members[actor.Id].Allows("read") || !p.Members[actor.Id].Allows("po")) throw new Denied(403);
        return new { items, next = end > 1 ? (int?)end : null };
    }

    LimitedPost ReadLimitedPost(Guid project, Guid group, Guid? issue, Guid id, LimitedSeat seat)
    {
        var post = Load<LimitedPost>($"{LimitedKey(project)}/posts/{id}");
        if (post is null || post.Group != group || post.Issue != issue ||
            post.GroupRevision < seat.FromRevision || !post.Audience.Contains(seat.Id)) throw new Denied(404);
        return post;
    }

    static object LimitedView(LimitedPost post) =>
        new { post.Id, post.Author, post.At, post.Title, post.Text };

    public object LimitedPosts(Guid project, Human actor, Guid group, Guid? issue, Guid? parent, Guid? before)
    {
        var p = LimitedProject(project, actor);
        var band = ReadLimitedGroup(project, group);
        var seat = ActiveLimitedSeat(p, band, actor.Id) ?? throw new Denied(404);
        if (issue is Guid anchor) GetIssue(project, anchor);
        var source = parent is Guid target ? ReadLimitedPost(project, group, issue, target, seat) : null;
        var key = LimitedStream(project, group, issue, parent);
        var end = Load<LimitedVersion>(key)?.Value ?? 0;
        if (before is Guid cursor)
        {
            var boundary = ReadLimitedPost(project, group, issue, cursor, seat);
            if (boundary.Parent != parent) throw new Denied(404);
            end = boundary.Sequence - 1;
        }
        var items = new List<LimitedPost>();
        bool more = false;
        for (int n = end; n > 0; n--)
        {
            var reference = Load<LimitedReference>($"{key}/{n}") ?? throw new Denied(503);
            var post = Load<LimitedPost>($"{LimitedKey(project)}/posts/{reference.Id}") ?? throw new Denied(503);
            if (post.Group != group || post.Issue != issue || post.Parent != parent || post.Sequence != n)
                throw new Denied(503);
            if (post.GroupRevision < seat.FromRevision) break;
            if (!post.Audience.Contains(seat.Id)) continue;
            if (items.Count == LimitedPageSize)
            {
                more = true;
                break;
            }
            items.Add(post);
        }
        if (!p.Members[actor.Id].Allows("read")) throw new Denied(404);
        return new
        {
            revision = band.Revision,
            canWrite = p.Members[actor.Id].Allows("write"),
            parent = source is null ? null : LimitedView(source),
            items = items.Select(LimitedView).ToArray(),
            next = more ? (Guid?)items[^1].Id : null
        };
    }

    public object SaveLimitedPost(Guid project, Human actor, Guid group, Guid? issue, Guid? parent, LimitedPostInput input)
    {
        var p = LimitedProject(project, actor);
        var band = ReadLimitedGroup(project, group);
        var seat = ActiveLimitedSeat(p, band, actor.Id) ?? throw new Denied(404);
        if (!p.Members[actor.Id].Allows("write")) throw new Denied(403);
        if (issue is Guid anchor) GetIssue(project, anchor);
        var source = parent is Guid target ? ReadLimitedPost(project, group, issue, target, seat) : null;
        if (band.Revision != input.GroupRevision) throw new Denied(409);
        var needsTitle = issue is null && parent is null;
        if ((needsTitle && string.IsNullOrWhiteSpace(input.Title)) || (!needsTitle && input.Title != null) ||
            input.Title is { Length: >160 } || string.IsNullOrWhiteSpace(input.Text) ||
            input.Text.Length > 8000) throw new Denied(400);
        CheckPostText(input.Title);
        CheckPostText(input.Text);
        var audience = band.Seats.Keys.Select(person => ActiveLimitedSeat(p, band, person)?.Id)
            .OfType<Guid>().Where(member => source is null || source.Audience.Contains(member)).ToArray();
        if (!audience.Contains(seat.Id) || !p.Members[actor.Id].Allows("write")) throw new Denied(403);
        var key = LimitedStream(project, group, issue, parent);
        var sequence = checked((Load<LimitedVersion>(key)?.Value ?? 0) + 1);
        var post = new LimitedPost(Guid.NewGuid(), group, band.Revision, issue, parent, sequence, audience,
            actor.Name, DateTimeOffset.UtcNow, input.Title?.Trim(), input.Text.Trim());
        Save($"{LimitedKey(project)}/posts/{post.Id}", post);
        Save($"{key}/{sequence}", new LimitedReference(post.Id));
        Save(key, new LimitedVersion(sequence));
        return LimitedView(post);
    }
}

static partial class AccessApi
{
    static void MapLimited(RouteGroupBuilder group)
    {
        // The general denial journal dispatches on the route value named "id".
        var limited = group.MapGroup("/{project:guid}/limited");
        limited.MapGet("/groups", (HttpContext c, Guid project) =>
            Results.Ok(Db(c).LimitedDirectory(project, Actor(c))));
        limited.MapPost("/groups", (HttpContext c, Guid project, LimitedGroupInput input) =>
            Results.Ok(Db(c).SaveLimitedGroup(project, Actor(c), null, input)));
        limited.MapPut("/groups/{band:guid}", (HttpContext c, Guid project, Guid band, LimitedGroupInput input) =>
            Results.Ok(Db(c).SaveLimitedGroup(project, Actor(c), band, input)));
        limited.MapGet("/groups/{band:guid}/audit", (HttpContext c, Guid project, Guid band, int? before) =>
            Results.Ok(Db(c).LimitedGroupAudit(project, Actor(c), band, before)));
        limited.MapGet("/groups/{band:guid}/posts",
            (HttpContext c, Guid project, Guid band, Guid? issue, Guid? parent, Guid? before) =>
                Results.Ok(Db(c).LimitedPosts(project, Actor(c), band, issue, parent, before)));
        limited.MapPost("/groups/{band:guid}/posts",
            (HttpContext c, Guid project, Guid band, Guid? issue, Guid? parent, LimitedPostInput input) =>
                Results.Ok(Db(c).SaveLimitedPost(project, Actor(c), band, issue, parent, input)));
    }
}
