sealed partial class Store
{
    // Reflection reports an optional non-nullable Guid's default as null, which
    // cannot be represented by the schema for a required ID.
    sealed record McpConfirmation(int Revision, Guid? Preview = null)
    {
        public GuestConfirm ToGuest() => new(Revision, Preview ?? Guid.Empty);
    }

    sealed record McpPolicyEdit(int Revision, string Mode, Guid[] Excluded, Guid? Preview = null, bool Confirmed = false)
    {
        public AiTransferEdit ToEdit() => new(Revision, Mode, Excluded, Preview ?? Guid.Empty, Confirmed);
    }

    // Web previews are indexed by the human account. A second key belonging to the
    // same account must not be able to finalize another client's approval.
    void McpPreview(McpCall c, string kind, Guid token, bool confirm = false)
    {
        var path = $"mcp-preview/{c.Key.Id}/{kind}";
        if (!confirm) Save(path, new GuidRef(token));
        else if (token == Guid.Empty || Load<GuidRef>(path)?.Id != token) throw new Denied(409);
        else db.Delete(Key(path));
    }

    GuestDocument[] McpPublished(McpCall c) =>
        ActiveGuestBook(c.Id) is { } book ? PublishedDocuments(c.Id, book) ?? [] : [];

    object McpDocuments(McpCall c, int? number)
    {
        if (!c.Limited) return Documents(c.Id, c.User, number);
        if (number != null) throw new Denied(403);
        return new {
            publishedOnly = true, DocumentIndex(c.Id).Latest,
            current = McpPublished(c).Where(x => x.Kind != "charter" && !TranslationBlocked(x.Chapters)).ToArray()
        };
    }

    object McpCharter(McpCall c, int? revision)
    {
        if (!c.Limited) return ReadCharter(c.Id, c.User, revision);
        var doc = McpPublished(c).SingleOrDefault(x => x.Kind == "charter" &&
            (revision == null || revision == x.Revision) && !TranslationBlocked(x.Chapters)) ?? throw new Denied(403);
        return new { publishedOnly = true, current = doc };
    }

    object McpAmendCharter(McpCall c, CharterInput input)
    {
        // Acknowledging an input warning requires the human's own browser review.
        if (input.Confirmation != null) throw new Denied(403);
        var previous = Charter(c.Id);
        if (input.Mandatory == null) throw new Denied(400);
        if (!PolicyFor(c.Id).Mandatory.SequenceEqual(input.Mandatory) ||
            (input.AutoComplete ?? previous.AutoComplete) != previous.AutoComplete ||
            (input.PmoAcceptance ?? previous.PmoAcceptance) != previous.PmoAcceptance)
        {
            c.Need("reviews", "manage");
            c.Need("approvals", "write");
        }
        if (input.Quorum != previous.Quorum || input.RequiredYes != previous.RequiredYes ||
            input.SeparateAuthor != previous.SeparateAuthor) c.Need("approvals", "write");
        return AmendCharter(c.Id, c.User, input);
    }

    object McpProposal(McpCall c, DocumentProposal input)
    {
        ProposeDocuments(c.Id, c.User, input);
        var proposal = ChangeAt(c.Id, DocumentIndex(c.Id).Latest);
        return new { proposal.Id, proposal.Number, proposal.Status };
    }

    object McpApprovals(McpCall c)
    {
        var project = Require(c.Id, c.Actor, "read");
        var grant = project.Members[c.Actor];
        var latest = c.Allows("documents") ? DocumentIndex(c.Id).Latest : 0;
        var proposal = latest == 0 ? null : ChangeAt(c.Id, latest);
        return new {
            roles = grant.Roles.Where(x => x is "pm" or "po" or "approve" or "legislate" or "manage" or "environment").ToArray(),
            canDecide = c.Allows("approvals", "write"),
            documents = proposal == null ? null : new {
                proposal.Id, proposal.Number, proposal.Status, analyzed = proposal.Analysis != null,
                approvals = proposal.Approvals.Select(a => new { a.Role,
                    valid = proposal.Status != "pending" || LiveApproval(project, a) }).ToArray()
            }
        };
    }

    object McpDocumentDecision(McpCall c, DocumentDecision input)
    {
        if (input.Followup != null) throw new Denied(403);
        if (input.Action is "withdraw" or "publish") c.Need("documents", "write");
        DecideDocuments(c.Id, c.User, input);
        var proposal = ChangeAt(c.Id, DocumentIndex(c.Id).Latest);
        return new { proposal.Id, proposal.Number, proposal.Status };
    }

    object McpPagePreview(McpCall c, PublicDraft input)
    {
        var result = PreviewPublication(c.Id, c.User, input);
        var copy = Load<GalleryPreview>(PreviewPath(c.Id, c.Actor)) ?? throw new Denied(409);
        McpPreview(c, "page", copy.Id);
        return result;
    }

    object McpPagePublish(McpCall c, PublicConfirmation input)
    {
        McpPreview(c, "page", input.Preview, true);
        return ChangePublication(c.Id, c.User, input.Revision, input.Preview);
    }

    object McpPublicSettings(McpCall c)
    {
        var project = Require(c.Id, c.Actor, "read");
        if (!IsGuestProject(c.Id)) throw new Denied(404);
        var book = GuestAt(c.Id);
        bool live = GuestLive(project, book);
        var manage = IsGuestOwner(project, c.Actor);
        var authorized = manage && c.Allows("issues") ? McpPublicChoices(c, true) : [];
        return new {
            revision = book?.Revision ?? 0, live, canManage = manage,
            canPost = live && GuestWriter(project, c.Actor, book),
            publishers = manage && live ? book!.Publishers.Keys.ToArray() : [], items = authorized
        };
    }

    GuestChoice[] McpPublicChoices(McpCall c, bool allowedOnly)
    {
        var project = Find(c.Id, c.Actor);
        var book = ActiveGuestBook(c.Id);
        var policy = AiPolicy(c.Id);
        bool active = ActivePublicRule(project, policy, book);
        var result = new List<GuestChoice>();
        foreach (var reference in GuestRefs(c.Id))
        {
            var item = GetIssue(c.Id, reference.Id);
            var row = book?.Items.GetValueOrDefault(item.Id);
            if (allowedOnly && !MayTransfer(item, row, policy, active, true)) continue;
            result.Add(new(item.Id, item.Revision, row?.Ticket != null, row?.Ticket?.Body != null,
                row?.History == true, allowedOnly && !c.Allows("comments") ? [] : row?.Comments ?? [],
                row?.Ai != null && row.Ai == GuestInput(item)));
        }
        return result.ToArray();
    }

    object McpPublicPreview(McpCall c, GuestPlan body)
    {
        // A project key cannot give itself consent to transfer a previously private source.
        if (body.GrantAi != null) throw new Denied(403);
        if (body.Items == null || body.Items.Any(i => i == null || i.Comments == null) ||
            body.Items.DistinctBy(i => i.Id).Count() != body.Items.Length) throw new Denied(400);
        var book = ActiveGuestBook(c.Id);
        if (body.Publishers == null) throw new Denied(400);
        if (body.Aliases != null || !body.Publishers.ToHashSet().SetEquals(book?.Publishers.Keys.AsEnumerable() ?? []))
            c.Need("members", "manage");
        if (body.UpdateName) c.Need("settings");
        var choices = McpPublicChoices(c, false).ToDictionary(x => x.Id);
        foreach (var item in body.Items)
        {
            c.CheckIssue(item.Id);
            if (!choices.TryGetValue(item.Id, out var old)) throw new Denied(404);
            if (item.Ai != old.Ai) throw new Denied(403);
            if (!c.Allows("comments") && item.Comments.Length == 0 && item.Listed)
            {
                choices[item.Id] = item with { Comments = old.Comments };
                if (item.History != old.History) c.Need("tags");
                continue;
            }
            if (!old.Comments.SequenceEqual(item.Comments))
            {
                c.Need("comments");
                // Publishing an unseen private conversation must start in the browser.
                if (item.Comments.Except(old.Comments).Any()) throw new Denied(403);
            }
            if (item.History != old.History) c.Need("tags");
            choices[item.Id] = item;
        }
        var plan = body with { Items = choices.Values.ToArray() };
        var (preview, json) = PreviewGuest(c.Id, c.User, plan);
        McpPreview(c, "guest", preview);
        return new { preview, body.Revision, body.Publishers, body.Items, body.UpdateName,
            digest = AccessApi.PublicStamp(json) };
    }

    object McpPublish(McpCall c, GuestConfirm input, bool stop)
    {
        if (!stop) McpPreview(c, "guest", input.Preview, true);
        return ConfirmGuest(c.Id, c.User, input, stop);
    }

    object McpDocumentPreview(McpCall c, string kind, GuestDocumentEdit input)
    {
        c.Need(kind == "charter" ? "charter" : "documents");
        var (preview, _) = PreviewGuestDocument(c.Id, c.User, kind, input);
        var pin = Load<GuestDocumentPreview>(DocumentPreviewKey(c.Id, c.Actor))?.Pin ?? throw new Denied(409);
        McpPreview(c, "document", preview);
        return new { preview, pin.Kind, pin.Revision, pin.Digest };
    }

    object McpPublishDocument(McpCall c, string kind, GuestDocumentEdit input, bool publish)
    {
        c.Need(kind == "charter" ? "charter" : "documents");
        if (publish) McpPreview(c, "document", input.Preview ?? Guid.Empty, true);
        return ChangeGuestDocument(c.Id, c.User, kind, input, publish);
    }

    object McpTransfer(McpCall c, AiTransferEdit? input = null, bool save = false)
    {
        var policy = AiPolicy(c.Id);
        var p = Require(c.Id, c.Actor, "read");
        if (input == null)
            return new { policy.Revision, policy.Mode, excluded = policy.Excluded.Length,
                active = ActivePublicRule(p, policy, ActiveGuestBook(c.Id)), canManage = IsGuestOwner(p, c.Actor) };
        // A delegated key may tighten PO restrictions. It cannot change its own transfer perimeter.
        if (input.Excluded == null || policy.Excluded.Except(input.Excluded).Any() ||
            input.Mode != "blocked" && (policy.Mode != input.Mode ||
                input.Mode == "public" && !ActivePublicRule(p, policy, ActiveGuestBook(c.Id)))) throw new Denied(403);
        if (save) McpPreview(c, "policy", input.Preview, true);
        AiTransfers(c.Id, c.User, input, save);
        Guid? preview = null;
        if (!save)
        {
            var copy = Load<AiTransferPreview>($"{AiPolicyPath(c.Id)}/preview/{c.Actor}") ?? throw new Denied(409);
            McpPreview(c, "policy", copy.Id);
            preview = copy.Id;
        }
        return new { preview, revision = AiPolicy(c.Id).Revision, input.Mode, excluded = input.Excluded.Length };
    }
}
