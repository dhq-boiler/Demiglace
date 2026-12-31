using System.Text.Json;
using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record AiTransferEdit([property:JsonRequired] int Revision, string Mode, Guid[] Excluded,
    Guid Preview = default, bool Confirmed = false);
record AiTransferPolicy(int Revision, string Mode, Guid[] Excluded, Guid Owner, Guid Term, DateTimeOffset? At, int Epoch);
record AiTransferPreview(Guid Id, string Stamp, DateTimeOffset Until);
record AiTransferRow(Guid Id, int Number, int Revision, string Title, bool Visible, bool Individual,
    bool Excluded, string Reason, bool Allowed, string Eligibility);
record AiTransferAudit(AiTransferPolicy Policy, int Allowed, int Public, string Reason);

static partial class AccessApi
{
    static void MapAiTransfer(RouteGroupBuilder group)
    {
        var route = group.MapGroup("/{id:guid}/ai-transfer");
        route.MapGet("/", (HttpContext c, Guid id) => Results.Ok(Db(c).AiTransfers(id, Actor(c))));
        route.MapGet("/history/{revision:int}", (HttpContext c, Guid id, int revision) =>
            Results.Ok(Db(c).AiTransferHistory(id, Actor(c), revision)));
        route.MapPost("/preview", (HttpContext c, Guid id, AiTransferEdit input) =>
            Results.Ok(Db(c).AiTransfers(id, Actor(c), input)));
        route.MapPost("/", (HttpContext c, Guid id, AiTransferEdit input) =>
            Results.Ok(Db(c).AiTransfers(id, Actor(c), input, true)));
    }
}

sealed partial class Store
{
    static string AiPolicyPath(Guid id) => $"ai-transfer/{id}";
    AiTransferPolicy AiPolicy(Guid id) => Load<AiTransferPolicy>(AiPolicyPath(id))
        ?? new(0, "current", [], Guid.Empty, Guid.Empty, null, 0);
    static bool DeniesAi(AiTransferPolicy rule, Guid issue) =>
        rule.Mode == "blocked" || Array.BinarySearch(rule.Excluded, issue) >= 0;
    bool DeniesAi(Guid id, Guid issue) => DeniesAi(AiPolicy(id), issue);

    // Resuming transfers must never revive an old lease. Keep Git, human work and emergency stops independent.
    AutomationControl AiControl(Guid id, Guid? issue = null)
    {
        var control = Control(id);
        var rule = AiPolicy(id);
        var local = issue.HasValue && rule.Revision != 0 ? Count($"{AiPolicyPath(id)}/epoch/{issue}") : 0;
        return control with {
            Stopped = control.Stopped || rule.Mode == "blocked" || issue.HasValue && DeniesAi(rule, issue.Value),
            Revision = checked(control.Revision + rule.Epoch + local)
        };
    }

    bool ActivePublicRule(Project p, AiTransferPolicy rule, GuestBook? live) =>
        rule.Mode == "public" && live != null && IsGuestOwner(p, rule.Owner) &&
        rule.Term == TermFor(p.Id, rule.Owner, "access-owner");

    // A public title is not consent for a private description or reproduction steps.
    static string PublicEligibility(Issue item, GuestRecord? row)
    {
        if (row?.Ticket is not {} ticket) return "private";
        var f = item.Fields;
        if (ticket.Title != f.Title || ticket.Type != f.Type ||
            ticket.Body != (f.Body ?? "") || !string.IsNullOrEmpty(f.Expected) ||
            !string.IsNullOrEmpty(f.Actual) || !string.IsNullOrEmpty(f.Steps)) return "partial";
        return SafeAutomaticText(PublicTicketParts(ticket)) ? "eligible" : "unsafe";
    }

    static bool MayTransfer(Issue item, GuestRecord? row, AiTransferPolicy rule, bool active, bool managed)
    {
        if (DeniesAi(rule, item.Id)) return false;
        if (!managed && rule.Mode == "current") return true;
        return row?.Ai is {} grant && grant == GuestInput(item) ||
            active && PublicEligibility(item, row) == "eligible";
    }

    bool IssueTransferAllowed(Guid project, Issue item)
    {
        var rule = AiPolicy(project);
        if (DeniesAi(rule, item.Id)) return false;
        var book = ActiveGuestBook(project);
        var active = rule.Mode == "public" && Load<Project>($"project/{project}") is {} p &&
            ActivePublicRule(p, rule, book);
        return MayTransfer(item, book?.Items.GetValueOrDefault(item.Id), rule, active, IsGuestProject(project));
    }

    string? AiRestriction(Guid id, Guid issue)
    {
        var rule = AiPolicy(id);
        return rule.Mode == "blocked" ? "blocked" : DeniesAi(rule, issue) ? "excluded" : null;
    }

    AiTransferRow[] TransferRows(Project p, AiTransferPolicy rule, GuestBook? book, bool active)
    {
        var managed = IsGuestProject(p.Id);
        return GuestRefs(p.Id).Select(reference => {
            var item = GetIssue(p.Id, reference.Id);
            var row = book?.Items.GetValueOrDefault(item.Id);
            bool excluded = Array.BinarySearch(rule.Excluded, item.Id) >= 0;
            bool individual = row?.Ai is {} stamp && stamp == GuestInput(item);
            var eligibility = PublicEligibility(item, row);
            var reason = rule.Mode == "blocked" ? "blocked" : excluded ? "excluded" :
                individual ? "individual" : !managed && rule.Mode == "current" ? "legacy" :
                active && eligibility == "eligible" ? "public" :
                eligibility == "eligible" ? "unapproved" : eligibility;
            return new AiTransferRow(item.Id, item.Number, item.Revision, item.Fields.Title, row?.Ticket != null,
                individual, excluded, reason, reason is "individual" or "public" or "legacy", eligibility);
        }).ToArray();
    }

    public AiTransferAudit AiTransferHistory(Guid id, Human actor, int revision)
    {
        var p = Require(id, actor.Id, "read");
        if (!IsGuestOwner(p, actor.Id)) throw new Denied(403);
        return Load<AiTransferAudit>($"{AiPolicyPath(id)}/history/{revision}") ?? throw new Denied(404);
    }

    public object AiTransfers(Guid id, Human actor, AiTransferEdit? input = null, bool save = false)
    {
        var p = Require(id, actor.Id, "read");
        var old = AiPolicy(id);
        bool canManage = IsGuestOwner(p, actor.Id);
        var current = GuestAt(id);
        var book = GuestLive(p, current) ? current : null;
        bool managed = IsGuestProject(id);
        var active = ActivePublicRule(p, old, book);
        if (!canManage)
        {
            if (input != null) throw new Denied(403);
            return new {old.Revision, old.Mode, canManage, active, managed};
        }
        var term = TermFor(id, actor.Id, "access-owner");
        var next = old;
        if (input != null)
        {
            if (input.Mode is not ("current" or "public" or "blocked") ||
                input.Excluded is not {Length: <= 4096} ||
                input.Excluded.Distinct().Count() != input.Excluded.Length ||
                save != input.Confirmed || save != (input.Preview != Guid.Empty)) throw new Denied(400);
            if (input.Revision != old.Revision || input.Mode == "public" && book == null) throw new Denied(409);
            var exclusions = input.Excluded.Order().ToArray();
            if (input.Mode == old.Mode && (input.Mode != "public" || active) &&
                exclusions.SequenceEqual(old.Excluded)) throw new Denied(409);
            next = new(checked(old.Revision + 1), input.Mode, exclusions, actor.Id, term, DateTimeOffset.UtcNow,
                checked(old.Epoch + (input.Mode == "blocked" && old.Mode != "blocked" ? 1 : 0)));
            active = next.Mode == "public";
        }
        var items = TransferRows(p, next, book, active);
        if (next.Excluded.Except(items.Select(x => x.Id)).Any()) throw new Denied(400);
        int allowed = items.Count(x => x.Allowed), bulk = items.Count(x => x.Reason == "public");
        Guid? preview = null;
        if (input != null)
        {
            var path = $"{AiPolicyPath(id)}/preview/{actor.Id}";
            var stamp = Hash(JsonSerializer.SerializeToUtf8Bytes(new {
                project = id, owner = actor.Id, term, p.Revision, policy = old.Revision, next.Mode, next.Excluded, managed,
                publication = current?.Revision, live = book != null, items
            }));
            if (!save)
            {
                preview = Guid.NewGuid();
                Save(path, new AiTransferPreview(preview.Value, stamp, DateTimeOffset.UtcNow.AddMinutes(15)));
            }
            else
            {
                var check = Load<AiTransferPreview>(path);
                if (check == null || check.Id != input.Preview || check.Stamp != stamp ||
                    check.Until <= DateTimeOffset.UtcNow) throw new Denied(409);
                SaveAiPolicy(p, old, next, allowed, bulk, "po");
                db.Delete(Key(path));
                CancelDeniedTransfers(p, actor.Id, old, next, book);
            }
        }
        return new {revision = save ? next.Revision : old.Revision, next.Mode, next.At, canManage, active,
            managed, live = book != null, items, allowed, bulk, preview, emergency = Control(id).Stopped};
    }

    void SaveAiPolicy(Project p, AiTransferPolicy old, AiTransferPolicy next, int allowed, int bulk, string reason)
    {
        var root = AiPolicyPath(p.Id);
        Save(root, next);
        ChangeList(p.Id);
        foreach (var issue in next.Excluded.Except(old.Excluded))
        {
            var path = $"{root}/epoch/{issue}";
            Save(path, new IssueCount(checked(Count(path) + 1)));
        }
        Save($"{root}/history/{next.Revision}", new AiTransferAudit(next, allowed, bulk, reason));
        Log(p.Id, next.Owner, "ai-transfer." + next.Mode, p.Id,
            $"v{next.Revision} {reason} allowed={allowed} public={bulk} excluded={next.Excluded.Length}");
    }

    void RetirePublicRule(Project p, Guid actor)
    {
        var old = AiPolicy(p.Id);
        if (old.Mode != "public") return;
        var next = old with { Revision = checked(old.Revision + 1), Mode = "current", Owner = actor,
            Term = Guid.Empty, At = DateTimeOffset.UtcNow, Epoch = checked(old.Epoch + 1) };
        SaveAiPolicy(p, old, next, 0, 0, "private");
    }

    void CancelDeniedTransfers(Project p, Guid actor, AiTransferPolicy old, AiTransferPolicy next, GuestBook? book)
    {
        if (next.Mode == "blocked" && old.Mode != "blocked")
        {
            StopFollowups(p.Id, actor);
            var root = RunnerRoot(p.Id);
            Save(root + "/cursor", new IssueCount(Count(root)));
        }
        var denied = next.Excluded.Except(old.Excluded).ToHashSet();
        if (denied.Count > 0)
        {
            foreach (var request in FollowupQueue(p.Id).Items)
            {
                var job = FollowupAt(p.Id, request);
                if (job.Issue is Guid target && denied.Contains(target) ||
                    job.Source.Origin is Guid origin && denied.Contains(origin))
                    FinishFollowup(p.Id, job, "held", "stopped", actor);
            }
            var queue = Schedule(p.Id);
            bool changed = false;
            for (var i = 0; i < queue.Jobs.Length; i++)
            {
                var job = queue.Jobs[i];
                if (!job.Pending || !denied.Contains(job.Issue)) continue;
                queue.Jobs[i] = job with { State = "stopped", Updated = DateTimeOffset.UtcNow };
                TranslationEvent(p.Id, queue.Jobs[i], actor);
                changed = true;
            }
            if (changed) SaveSchedule(p.Id, queue);
        }
        if (book != null && (next.Mode == "blocked" || old.Mode == "public" || denied.Count > 0))
            StopLocaleTransfers(p.Id, book, next.Mode == "blocked");
        if (next.Mode == "blocked" || denied.Count > 0) SweepQueue(onlyProject: p.Id);
        if (next.Mode == "blocked" || old.Mode == "public" || denied.Count > 0)
            ReconcileReviews(p);
    }
}
