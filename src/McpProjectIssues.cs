using System.Text.Json;

sealed partial class Store
{
    object McpIssues(McpCall c, int page)
    {
        var project = Require(c.Id, c.Actor, "read");
        var policy = AiPolicy(c.Id);
        var managed = IsGuestProject(c.Id);
        var book = ActiveGuestBook(c.Id);
        var active = ActivePublicRule(project, policy, book);
        int total = Count($"count/{c.Id}");
        if (page < 0 || page > total / PageSize) throw new Denied(400);
        var rows = c.Limited
            ? GuestRefs(c.Id).Where(x => MayTransfer(GetIssue(c.Id, x.Id),
                book?.Items.GetValueOrDefault(x.Id), policy, active, managed)).Skip(page * PageSize).Take(PageSize + 1).ToList()
            : Load<List<IssueRef>>($"refs/{c.Id}/{page}") ?? [];
        var more = c.Limited ? rows.Count > PageSize : total > (page + 1) * PageSize;
        return new { page, more, items = rows.Take(PageSize).Select(x => new {
            x.Id, x.Number, x.Title, x.Revision, x.State, x.Type, priority = managed ? null : x.Priority
        }).ToArray() };
    }

    Issue McpFields(McpCall c, Issue item)
    {
        var tags = c.Allows("tags") ? TagReference(c.Id, item).Tags : null;
        return item with {
            Fields = item.Fields with { Tags = tags },
            ReviewTransfer = c.Allows("reviews") ? item.ReviewTransfer : null,
            ReviewStage = c.Allows("reviews") ? ActiveReview(c.Id, item)?.Stage : null
        };
    }

    object McpIssue(McpCall c, Guid id)
    {
        var item = GetIssue(c.Id, id);
        return new { item = TransferIssue(c.Id, McpFields(c, item)) };
    }

    static object McpReceipt(Issue item) => new { item.Id, item.Number, item.Revision, item.State };

    object McpLiveSetting(McpCall c, Func<object> save)
    {
        if (ActiveGuestBook(c.Id) != null) c.Need("publication", "write");
        return save();
    }

    void CheckLiveChange(McpCall c, Guid? issue)
    {
        if (issue is Guid id && ActiveGuestBook(c.Id)?.Items.GetValueOrDefault(id)?.Ticket != null)
            c.Need("publication", "write");
    }

    object McpSave(McpCall c, Guid? id, IssueEdit edit)
    {
        var fields = edit.Fields ?? throw new Denied(400);
        if (edit.Audience is "public" or "inherit") c.Need("publication", "write");
        CheckLiveChange(c, id);
        if (fields.Tags != null) c.Need("tags", "write");
        if (edit.Images is { Length: > 0 }) c.Need("evidence", "write");
        if (fields.Parent is Guid parent) c.CheckIssue(parent);
        foreach (var other in fields.Dependencies ?? []) c.CheckIssue(other);
        if (id is Guid existing)
        {
            // Projected reads omit assignees and other private fields. A title edit must not reset them.
            var original = GetIssue(c.Id, existing);
            if (edit.Revision != original.Revision) throw new Denied(409);
            var merged = JsonSerializer.SerializeToNode(original.Fields with { Tags = null }, McpJson)!.AsObject();
            foreach (var field in c.Arguments.GetProperty("body").GetProperty("fields").EnumerateObject())
                merged[field.Name] = JsonSerializer.SerializeToNode(field.Value, McpJson);
            edit = edit with { Fields = merged.Deserialize<IssueFields>(McpJson)! };
        }
        return McpReceipt(SaveIssue(c.Id, c.User, id, edit));
    }

    object McpMove(McpCall c, Guid id, Transition change)
    {
        var flow = Flow(c.Id);
        var current = GetIssue(c.Id, id);
        var edge = flow.Edges.SingleOrDefault(e => e.From == current.State && flow.Action(e) == change.Action);
        if (change.Action is "authorize" or "return" or "complete" or "duplicate" or "unneeded" or "unreproducible" ||
            edge != null && (flow.Permission(edge) == "approve" || flow.End(edge.To)))
            c.Need("approvals", "write");
        if (change.Action == "investigated" || edge != null && flow.Permission(edge) == "run")
            c.Need("replays", "write");
        if (ActiveReview(c.Id, current)?.Stage.State == HumanStage) throw new Denied(403);
        CheckLiveChange(c, id);
        return McpReceipt(Move(c.Id, c.User, id, change));
    }

    object McpProgress(McpCall c, Guid issue, IssueProgress input)
    {
        if (input.RemainingHours == 0) CheckLiveChange(c, issue);
        return McpReceipt(ReportProgress(c.Id, c.User, issue, input));
    }

    object McpComments(McpCall c, Guid issue)
    {
        var comments = Detail(c.Id, c.Actor, issue).Entries.Where(e => e.Kind == null);
        if (!c.Limited)
            return new { items = comments.Select(e => new { e.Id, e.At, e.Name, e.Text, e.Markdown }).ToArray() };
        // Permission to transfer the issue body does not cover an internal discussion.
        var row = ActiveGuestBook(c.Id)?.Items.GetValueOrDefault(issue);
        if (row?.Ticket == null) return new { items = Array.Empty<object>() };
        return new { items = comments.Where(e => row.Comments.Contains(e.Id) && GuestCommentEligible(e) &&
            SafeAutomaticText([e.Text]) && row.Ticket.Events.Any(x => x.Kind == "comment" && x.Text == e.Text))
            .Select(e => new { e.Id, e.Text, e.Markdown }).ToArray() };
    }

    object McpComment(McpCall c, Guid issue, NoteInput input)
    {
        if (input.Audience == "public") c.Need("publication", "write");
        if (input.Images is { Length: > 0 }) c.Need("evidence", "write");
        return new { id = Comment(c.Id, c.User, issue, input) };
    }

    object McpTags(McpCall c, Guid issue)
    {
        var row = TagReference(c.Id, GetIssue(c.Id, issue));
        return new { row.Id, row.Number, row.Revision, row.TagRevision, tags = row.Tags ?? [],
            catalogRevision = TagsFor(c.Id).Revision };
    }

    object McpSetTags(McpCall c, Guid issue, IssueTagEdit body)
    {
        CheckLiveChange(c, issue);
        return SetIssueTags(c.Id, issue, c.User, body);
    }

    object McpExport(McpCall c, Guid issue, string format, int? revision)
    {
        var detail = Detail(c.Id, c.Actor, issue);
        if (revision.HasValue && revision != detail.Item.Revision) throw new Denied(409);
        var scoped = detail with {
            Item = McpFields(c, detail.Item),
            Entries = detail.Entries.Where(e => c.Allows(e.Kind == null ? "comments" : "evidence")).ToList(),
            GitHub = new(c.Allows("github") ? detail.GitHub.Links : []),
            TagRevision = c.Allows("tags") ? detail.TagRevision : 0,
            NeedsInitialTags = c.Allows("tags") && detail.NeedsInitialTags
        };
        return format switch {
            "json" => scoped,
            "md" => new { markdown = AccessApi.Report(scoped) },
            _ => throw new Denied(400)
        };
    }

    object McpMarkRead(McpCall c, Receipt input)
    {
        if (input.DocumentStamp != null)
        {
            c.Need("documents");
            ReadDocumentNotifications(c.Id, c.Actor, input.DocumentStamp);
        }
        ReadThrough(c.Id, c.Actor, input.Through);
        return new { ok = true };
    }

    object McpDecision(McpCall c, Guid issue, DecisionCapture input)
    {
        if (input.Related == null || input.Documents == null) throw new Denied(400);
        foreach (var other in input.Related) c.CheckIssue(other);
        foreach (var doc in input.Documents)
        {
            if (doc == null) throw new Denied(400);
            c.Need(doc.Kind == "charter" ? "charter" : "documents");
        }
        return CaptureDecision(c.Id, issue, c.User, input);
    }

    object McpReviewDetails(McpCall c, Guid issue, int? sequence)
    {
        if (!c.Limited && c.Allows("evidence")) return ReviewHistory(c.Id, issue, c.User, sequence);
        Require(c.Id, c.Actor, "read");
        var item = GetIssue(c.Id, issue);
        var root = ReviewRoot(c.Id, issue);
        int total = Count(root), entries = Count($"entries/{c.Id}/{issue}");
        if (sequence != null && (sequence < 1 || sequence > total)) throw new Denied(404);
        var request = total == 0 ? null : RequestAt(root, sequence ?? total);
        return new {
            item.Revision, total, entries, sequence = request?.Sequence ?? 0,
            state = request == null ? "none" : ReviewState(c.Id, item, entries, request),
            outcome = request?.Response?.Outcome
        };
    }

    object McpHandoff(McpCall c, Guid issue, ReviewHandoffInput input)
    {
        CheckLiveChange(c, issue);
        return McpReceipt(TransferExistingReview(c.Id, c.User, issue, input));
    }

    object McpReview(McpCall c, Guid issue, ReviewCommand input)
    {
        if (input.Action is not ("request" or "cancel")) throw new Denied(403);
        if (input.Action == "cancel")
        {
            var root = ReviewRoot(c.Id, issue);
            var total = Count(root);
            if (total > 0 && RequestAt(root, total).Requester != c.Actor) c.Need("reviews", "manage");
        }
        CheckLiveChange(c, issue);
        ChangeReview(c.Id, issue, c.User, input);
        return new { issue, input.Action, sequence = Count(ReviewRoot(c.Id, issue)) };
    }
}
