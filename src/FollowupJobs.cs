using System.Text.Json;
using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record FollowupPlan(string Title, string Body, string Plan, string Verify);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record FollowupCommand(string Action, Guid Request = default, Guid Lease = default,
    FollowupPlan? Work = null, string? Reason = null);
record FollowupIndex(List<Guid> Items);
record FollowupJob(FollowupSource Source, FollowupGuard Guard, DateTimeOffset Created, string State,
    DateTimeOffset Updated, string? Reason = null, Guid? Lease = null, DateTimeOffset? Until = null,
    string? Receipt = null, Guid? Issue = null, int? Number = null, FollowupPlan? Work = null, int? StartedRevision = null, Guid? Report = null);

sealed partial class Store
{
    const int MaxFollowups = 32;
    static string FollowupKey(Guid id, Guid request) => $"{FollowupRoot(id)}/jobs/{request}";
    FollowupIndex FollowupQueue(Guid id) => Load<FollowupIndex>(FollowupRoot(id) + "/active") ?? new([]);
    FollowupJob FollowupAt(Guid id, Guid request) => Load<FollowupJob>(FollowupKey(id, request)) ?? throw new Denied(404);
    static bool ActiveFollowup(FollowupJob job) => job.State is "queued" or "claimed" or "planning" or "tagging";

    void EnqueueFollowup(Project p, Human actor, FollowupSource source, FollowupConsent consent)
    {
        if (!consent.Allow || !Filled(consent.Preview, 64)) throw new Denied(400);
        var id = p.Id;
        var guard = FollowupPermission(p, actor.Id, source, FollowupRegistration(id)) ?? throw new Denied(403);
        if (OfferFollowup(p, actor.Id, source)?.Preview != consent.Preview ||
            Load<FollowupJob>(FollowupKey(id, source.Id)) != null) throw new Denied(409);
        var active = FollowupQueue(id);
        active.Items.Add(source.Id);
        Save(FollowupRoot(id) + "/active", active);
        var history = $"{FollowupRoot(id)}/recent/{actor.Id}";
        var recent = Load<FollowupIndex>(history) ?? new([]);
        recent.Items.Add(source.Id);
        Save(history, new FollowupIndex(recent.Items.TakeLast(20).ToList()));
        var now = DateTimeOffset.UtcNow;
        WriteFollowup(id, new(source, guard, now, "queued", now), actor.Id);
    }

    FollowupJob WriteFollowup(Guid id, FollowupJob job, Guid actor)
    {
        job = job with { Updated = DateTimeOffset.UtcNow };
        Save(FollowupKey(id, job.Source.Id), job);
        Log(id, actor, "followup." + job.State, job.Issue ?? job.Source.Id,
            $"{job.Source.Input.Kind} {job.Source.Id} binding={job.Guard.Binding} agent={job.Guard.Route.Builder.Name} {job.Reason}");
        return job;
    }

    FollowupJob FinishFollowup(Guid id, FollowupJob job, string state, string? reason, Guid actor)
    {
        var active = FollowupQueue(id);
        active.Items.Remove(job.Source.Id);
        Save(FollowupRoot(id) + "/active", active);
        return WriteFollowup(id, job with { State = state, Reason = reason, Work = null }, actor);
    }

    void StopFollowups(Guid id, Guid actor)
    {
        foreach (var request in FollowupQueue(id).Items)
            FinishFollowup(id, FollowupAt(id, request), "held", "stopped", actor);
    }

    object FollowupView(FollowupJob job, Guid viewer)
    {
        var mine = job.Guard.Person == viewer;
        return new {
            request = job.Source.Id, kind = job.Source.Input.Kind, source = job.Source.Number, job.Source.Document,
            job.State, job.Reason, job.Created, job.Updated, job.Issue, job.Number,
            builder = job.Guard.Route.Builder.Name, first = job.Guard.Route.First.Name,
            canCancel = mine && ActiveFollowup(job), canVisit = mine || job.Source.Input.Kind == "documents",
            expires = ActiveFollowup(job) ? job.Until ?? job.Created.AddHours(24) : (DateTimeOffset?)null
        };
    }

    object? FollowupBySource(Guid id, Guid request, Guid person) =>
        Load<FollowupJob>(FollowupKey(id, request)) is {} job ? FollowupView(job, person) : null;

    FollowupJob? FollowupForIssue(Guid id, Guid issue) =>
        Load<GuidRef>($"{FollowupRoot(id)}/issue/{issue}") is {} back ? FollowupAt(id, back.Id) : null;

    object? FollowupIssueView(FollowupJob? job, Guid person)
    {
        if (job == null) return null;
        return job.Source.Origin != null && job.Guard.Person != person
            ? new { job.State, builder = job.Guard.Route.Builder.Name } : FollowupView(job, person);
    }

    object[] MyFollowups(Guid id, Guid actor)
    {
        var recent = Load<FollowupIndex>($"{FollowupRoot(id)}/recent/{actor}");
        if (recent == null) return [];
        return recent.Items.Concat(FollowupQueue(id).Items).Distinct().Select(request => FollowupAt(id, request))
            .Where(job => job.Guard.Person == actor).OrderBy(job => job.Created)
            .Select(job => FollowupView(job, actor)).ToArray();
    }

    public object CancelFollowup(Guid id, Human actor, Guid request)
    {
        Require(id, actor.Id, "manage");
        var job = FollowupAt(id, request);
        if (job.Guard.Person != actor.Id) throw new Denied(404);
        if (!ActiveFollowup(job)) throw new Denied(409);
        return FollowupView(FinishFollowup(id, job, "cancelled", null, actor.Id), actor.Id);
    }

    string? FollowupBlock(Project p, FollowupBinding binding, FollowupJob job)
    {
        var id = p.Id;
        var src = job.Source;
        var now = DateTimeOffset.UtcNow;
        if (AiControl(id).Stopped || job.Guard.Policy.Control != Control(id).Revision ||
            job.Issue is Guid target && DeniesAi(id, target)) return "stopped";
        if (now >= job.Created.AddHours(24) || now >= job.Until) return "expired";
        if (job.Guard != FollowupPermission(p, job.Guard.Person, src, binding)) return "revoked";
        if (src.Origin is Guid origin)
        {
            var item = GetIssue(id, origin);
            if (item.Revision != src.Revision || item.Resolution != null) return "changed";
        }
        else
        {
            var change = ChangeAt(id, int.Parse(src.Number));
            var head = DocumentIndex(id);
            if (change.Id != src.Id || change.Status != "approved" ||
                !change.Changed.All(k => head.Current.Any(v => v.Kind == k && v.Source == change.Number)) ||
                !DocumentRoles.All(r => change.Approvals.Any(a => a.Role == r && LiveApproval(p, a)))) return "changed";
        }
        if (job.Issue is Guid issue)
        {
            var item = GetIssue(id, issue);
            if (item.Revision != 1 || item.Resolution != null || item.State != "open" ||
                item.Fields.AgentName != job.Guard.Route.First.Name || item.Fields.Assignee != job.Guard.Route.First.Owner ||
                Governance(id, issue) != null || LockedForApproval(id, item) || LatestOrder(id, issue)?.Running == true ||
                JobFor(id, issue) != null || RequirementIndex(ImpactKey(id, issue)).Items.Count != 0 ||
                Count($"entries/{id}/{issue}") != 0 || Policy(id, issue).Revision != 0 ||
                ActiveGuestBook(id)?.Items.GetValueOrDefault(issue)?.Ticket != null) return "changed";
        }
        return null;
    }

    static bool ValidFollowup(FollowupPlan work) =>
        Filled(work.Title, 160) && !work.Title.Any(char.IsControl) && Filled(work.Body, 3000) &&
        Filled(work.Plan, 1200) && Filled(work.Verify, 1200) &&
        SafeFollowup(work.Title, work.Body, work.Plan, work.Verify);

    FollowupJob CreateFollowup(Project p, FollowupJob job, FollowupPlan work)
    {
        var route = job.Guard.Route;
        var actor = new Human(route.Builder.Owner, route.Builder.Name, "");
        var edit = new IssueEdit(new IssueFields(work.Title, "task", Body: work.Body,
            Assignee: route.First.Owner, AgentName: route.First.Name), HandoffRevision: route.Handoff, Audience: "project");
        var issue = SaveIssue(p.Id, actor, null, edit, followup: true);
        Save($"{FollowupRoot(p.Id)}/issue/{issue.Id}", new GuidRef(job.Source.Id));
        return WriteFollowup(p.Id, job with { State = "tagging", Issue = issue.Id, Number = issue.Number,
            Work = work, Until = null }, actor.Id);
    }

    FollowupJob StartFollowup(Project p, FollowupJob job)
    {
        var route = job.Guard.Route;
        var actor = new Human(route.Builder.Owner, route.Builder.Name, "");
        var item = GetIssue(p.Id, job.Issue!.Value);
        var reference = TagReference(p.Id, item);
        if (reference.Tags is not { Length: > 0 } tags || NeedsFirstTag(p.Id, item, reference)) return job;
        if (tags.Except(TagsFor(p.Id).Items.Select(x => x.Id)).Any()) return job;
        var flow = Flow(p.Id);
        Issue Advance(string to)
        {
            var edge = flow.Edges.Single(e => e.From == item.State && e.To == to);
            return Move(p.Id, actor, item.Id, new(item.Revision, flow.Action(edge), FlowRevision: route.Flow));
        }
        if (route.Via != null) item = Advance(route.Via);
        if (route.First != route.Builder)
        {
            var fields = item.Fields with { Assignee = actor.Id, AgentName = actor.Name, Tags = null };
            item = SaveIssue(p.Id, actor, item.Id, new(fields, item.Revision, HandoffRevision: route.Handoff,
                Audience: "project"), followup: true);
        }
        item = Advance("working");
        // Starting and attaching the plan are one commit. A failed report must leave the task open.
        var work = job.Work!;
        var message = $"【担当AIの着手報告】{actor.Name} ／ v{item.Revision}\n\n初動計画\n{work.Plan}\n\n検証方法\n{work.Verify}";
        var report = Comment(p.Id, actor, item.Id, new(message, Audience: "project"));
        return FinishFollowup(p.Id, job with { StartedRevision = item.Revision, Report = report }, "reported", null, actor.Id);
    }

    public object RunFollowups(Guid id, FollowupCommand command)
    {
        var p = Load<Project>($"project/{id}") ?? throw new Denied(404);
        var binding = FollowupRegistration(id);
        if (!LiveFollowupBinding(p, binding)) throw new Denied(403);
        var builder = binding.Builder!.Owner;
        var now = DateTimeOffset.UtcNow;
        if (command.Action == "claim")
        {
            if (command != new FollowupCommand("claim")) throw new Denied(400);
            var pulseKey = FollowupRoot(id) + "/pulse";
            if (Load<RunnerHeartbeat>(pulseKey) is not {} pulse || now - pulse.At > TimeSpan.FromSeconds(45))
                Save(pulseKey, new RunnerHeartbeat(now));
            if (AiControl(id).Stopped) return new { available = false };
            foreach (var request in FollowupQueue(id).Items)
            {
                var row = FollowupAt(id, request);
                if (FollowupBlock(p, binding, row) is {} reason)
                {
                    FinishFollowup(id, row, "held", reason, builder);
                    continue;
                }
                if (row.State == "tagging") StartFollowup(p, row);
                if (row.State != "queued") continue;
                var claimed = WriteFollowup(id, row with { State = "claimed", Lease = Guid.NewGuid(),
                    Until = now.AddMinutes(5) }, builder);
                return new { available = true, request, claimed.Lease, claimed.Until };
            }
            return new { available = false };
        }
        var job = FollowupAt(id, command.Request);
        if (job.Lease == null || job.Lease != command.Lease || binding.Revision != job.Guard.Binding) throw new Denied(409);
        if (command.Action == "input" && command.Work == null && command.Reason == null)
        {
            if (job.State != "claimed") throw new Denied(409);
            if (FollowupBlock(p, binding, job) is {} reason)
            {
                FinishFollowup(id, job, "held", reason, builder);
                return new { available = false };
            }
            WriteFollowup(id, job with { State = "planning" }, builder);
            return new { available = true, command.Request, job.Source.Input };
        }
        if (command.Action != "answer" || (command.Work == null) == (command.Reason == null) ||
            command.Reason is not (null or "failed" or "uncertain" or "unnecessary" or "interrupted")) throw new Denied(400);
        var receipt = Hash(JsonSerializer.SerializeToUtf8Bytes(command));
        if (job.State != "planning")
        {
            if (job.Receipt != receipt) throw new Denied(409);
            return new { command.Request, job.State };
        }
        var block = FollowupBlock(p, binding, job);
        job = job with { Receipt = receipt };
        if (block != null) job = FinishFollowup(id, job, "held", block, builder);
        else if (command.Work is not {} work)
            job = FinishFollowup(id, job, command.Reason == "unnecessary" ? "unnecessary" : "held", command.Reason, builder);
        else if (!ValidFollowup(work)) job = FinishFollowup(id, job, "held", "unsafe", builder);
        else job = CreateFollowup(p, job, work);
        return new { command.Request, job.State };
    }
}
