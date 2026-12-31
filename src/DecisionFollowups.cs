using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record FollowupConsent(bool Allow, string Preview);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record FollowupEnrollment(string Action, [property: JsonRequired] int Revision,
    string? Agent = null, bool Consent = false);
record FollowupBinding(int Revision = 0, IssueAgent? Builder = null, Guid Term = default, string? Digest = null);
record FollowupInput(string Kind, string Subject, string Result);
record FollowupSource(Guid Id, string Number, string Role, FollowupInput Input,
    Guid? Origin = null, int Revision = 0, string? Option = null, string? Commit = null, string? Document = null);
record FollowupRoute(IssueAgent First, IssueAgent Builder, string? Via, int Flow, int Handoff,
    int Triage, int AutoTags, int Routing);
record FollowupGuard(int Binding, Guid Person, Guid Term, PolicyStamp Policy, FollowupRoute Route);
record FollowupOffer(string Action, FollowupInput Input, string First, string Builder, bool AutoTags, string Preview);

static partial class AccessApi
{
    sealed class FollowupRunnerEndpoint {}
    static void MapFollowups(RouteGroupBuilder group)
    {
        var settings = group.MapGroup("/{id:guid}/decision-followups");
        settings.MapGet("/", (HttpContext c, Guid id) => Results.Ok(Db(c).FollowupSettings(id, Actor(c))));
        settings.MapPost("/", (HttpContext c, Guid id, FollowupEnrollment edit) =>
            Results.Ok(Db(c).ConfigureFollowups(id, Actor(c), edit)));
        settings.MapPost("/{request:guid}/cancel", (HttpContext c, Guid id, Guid request) =>
            Results.Ok(Db(c).CancelFollowup(id, Actor(c), request)));
        group.MapPost("/{id:guid}/followup-runner", (HttpContext c, Guid id, FollowupCommand cmd) =>
            Results.Ok(Db(c).RunFollowups(id, cmd))).WithMetadata(new FollowupRunnerEndpoint());
    }
}

sealed partial class Store
{
    static string FollowupRoot(Guid id) => $"decision-followups/{id}";
    FollowupBinding FollowupRegistration(Guid id) => Load<FollowupBinding>(FollowupRoot(id)) ?? new();

    bool CanEnrollFollowups(Project p, Guid owner) =>
        CanOwnAgent(p, owner) && p.Members[owner].Allows("manage") && p.Members[owner].Allows("po");

    bool LiveFollowupBinding(Project p, FollowupBinding binding)
    {
        if (binding.Builder is not {} builder || binding.Digest == null || !CanEnrollFollowups(p, builder.Owner) ||
            TermFor(p.Id, builder.Owner, "access-owner") != binding.Term || builder.Name == "demiglace-pmo" ||
            RoutesFor(p.Id).Pmo == builder) return false;
        var agents = Agents(p.Id);
        // A separate, purpose-bound credential must never turn a judge or a specialist into a builder.
        return agents.Items.Contains(builder) && agents.Policies?.Any(x => x.Agent == builder &&
            x.Permissions.All(s => s is "builder" or "dispatch" or "handoff" or "read")) == true;
    }

    FollowupRoute? FollowupPath(Project p, FollowupBinding binding)
    {
        if (!LiveFollowupBinding(p, binding) || AiControl(p.Id).Stopped ||
            Decision(Policy(p.Id, null), new(0, []), "dispatch") == 2) return null;
        var builder = binding.Builder!;
        var id = p.Id;
        var handoff = Handoffs(id);
        var flow = Flow(id);
        var triage = TagTriageFor(id);
        var routes = RoutesFor(id);
        var auto = Registration(id);
        if (routes.Targets.TryGetValue("task", out var target) && target != builder) return null;
        var via = triage.State == "working" ? null : triage.State;
        bool Direct(string from, string to) => flow.Edges.Any(e => e.From == from && e.To == to &&
            !e.RequireReason && flow.Permission(e) == "write" && flow.Node(from).Approver == null &&
            flow.Node(to).Approver == null && !flow.End(to) && to != "review");
        if (!Direct("open", via ?? "working") || via != null && !Direct(via, "working")) return null;
        var first = builder;
        var key = AssigneeKey(builder.Owner, builder.Name);
        if (handoff.Edges.Any(e => e.Type == "task"))
        {
            var start = HandoffTargets(p, handoff, "task", "open", "");
            if (!start.Contains(key))
            {
                var possible = Agents(id).Items.Where(a => {
                    var k = AssigneeKey(a.Owner, a.Name);
                    return triage.Enabled && triage.Targets.Contains(k) && start.Contains(k) &&
                        HandoffTargets(p, handoff, "task", via ?? "open", k).Contains(key);
                }).ToArray();
                if (possible.Length != 1) return null;
                first = possible[0];
            }
        }
        if (auto.Agent != null && (!AuthorizedTriage(p, auto) || first != builder && auto.Agent != first)) return null;
        return new(first, builder, via, flow.Revision, handoff.Revision, triage.Revision, auto.Revision, routes.Revision);
    }

    public object FollowupSettings(Guid id, Human actor)
    {
        var p = Require(id, actor.Id, "manage");
        var binding = FollowupRegistration(id);
        var root = FollowupRoot(id);
        var route = FollowupPath(p, binding);
        return new {
            binding.Revision, registered = binding.Builder != null, agent = binding.Builder?.Name,
            enabled = route != null, first = route?.First.Name, stopped = AiControl(id).Stopped,
            canEnroll = CanEnrollFollowups(p, actor.Id), pending = FollowupQueue(id).Items.Count,
            online = binding.Builder != null && Load<RunnerHeartbeat>(root + "/pulse")?.At >= DateTimeOffset.UtcNow.AddMinutes(-2)
        };
    }

    public object ConfigureFollowups(Guid id, Human actor, FollowupEnrollment edit)
    {
        var p = Require(id, actor.Id, "manage");
        var old = FollowupRegistration(id);
        if (old.Revision != edit.Revision) throw new Denied(409);
        if (edit.Action == "disable")
        {
            if (old.Builder == null) throw new Denied(409);
            RetireFollowups(id, actor.Id);
            return FollowupSettings(id, actor);
        }
        if (edit.Action != "enroll" || !edit.Consent || string.IsNullOrWhiteSpace(edit.Agent)) throw new Denied(400);
        if (old.Builder != null || AiControl(id).Stopped) throw new Denied(409);
        var token = "df1." + Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
        var next = new FollowupBinding(checked(old.Revision + 1), new(actor.Id, edit.Agent),
            TermFor(id, actor.Id, "access-owner"), Hash(Encoding.ASCII.GetBytes(token)));
        if (!LiveFollowupBinding(p, next)) throw new Denied(403);
        if (FollowupPath(p, next) == null) throw new Denied(409);
        Save(FollowupRoot(id), next);
        Log(id, actor.Id, "followup.enable", id, $"v{next.Revision} {next.Builder!.Name} opt-in Codex");
        return new { next.Revision, token };
    }

    void RetireFollowups(Guid id, Guid? actor)
    {
        var root = FollowupRoot(id);
        var old = FollowupRegistration(id);
        if (old.Builder == null) return;
        foreach (var request in FollowupQueue(id).Items.ToArray())
            FinishFollowup(id, FollowupAt(id, request), "held", "revoked", actor ?? old.Builder.Owner);
        Save(root, new FollowupBinding(checked(old.Revision + 1)));
        Save(root + "/pulse", new RunnerHeartbeat(DateTimeOffset.UnixEpoch));
        Log(id, actor, "followup.disable", id, $"v{old.Revision + 1}");
    }

    public void AuthenticateFollowupRunner(HttpContext c)
    {
        var value = c.Request.Headers.Authorization.ToString();
        if (c.Request.Headers.ContainsKey("Origin") || !Guid.TryParse(c.Request.RouteValues["id"]?.ToString(), out var id) ||
            value.Length != 75 || !value.StartsWith("Bearer df1.", StringComparison.Ordinal) ||
            FollowupRegistration(id).Digest is not {} digest ||
            !CryptographicOperations.FixedTimeEquals(Convert.FromHexString(digest), SHA256.HashData(Encoding.ASCII.GetBytes(value[7..]))))
            throw new Denied(401);
    }

    FollowupGuard? FollowupPermission(Project p, Guid person, FollowupSource src, FollowupBinding binding)
    {
        if (!CanOwnAgent(p, person) || !p.Members[person].Allows("manage") ||
            src.Role != "choice" && !DocumentRoles.Any(p.Members[person].Allows) ||
            src.Origin is Guid issue && (DeniesAi(p.Id, issue) || Decision(Policy(p.Id, null), Policy(p.Id, issue), "dispatch") == 2) ||
            FollowupPath(p, binding) is not {} path) return null;
        return new(binding.Revision, person, TermFor(p.Id, person, "write"), CurrentStamp(p, src.Origin ?? Guid.Empty), path);
    }

    static bool SafeFollowup(params string[] parts)
    {
        try
        {
            foreach (var part in parts)
            {
                CheckGuestText(part);
                if (TriagePrivate.IsMatch(part.Normalize(NormalizationForm.FormKC)) ||
                    part.Any(c => char.IsControl(c) && c is not ('\n' or '\r' or '\t'))) return false;
            }
            return !TranslationBlocked(parts) && !UntrustedText.Unsafe(string.Join("\n", parts));
        }
        catch (Denied e) when (e.Status == 422) { return false; }
        catch (ArgumentException) { return false; }
    }

    FollowupOffer? OfferFollowup(Project p, Guid person, FollowupSource src)
    {
        var binding = FollowupRegistration(p.Id);
        if (binding.Builder == null || FollowupPermission(p, person, src, binding) is not {} guard ||
            !SafeFollowup(src.Input.Subject, src.Input.Result) || FollowupQueue(p.Id).Items.Count >= MaxFollowups) return null;
        var preview = Hash(JsonSerializer.SerializeToUtf8Bytes(new { p.Id, src, guard, binding.Digest }));
        return new(src.Option ?? src.Role, src.Input, guard.Route.First.Name, guard.Route.Builder.Name,
            Registration(p.Id).Agent != null, preview);
    }

    FollowupSource ChoiceSource(Guid id, WordmarkChoice choice, string option)
    {
        var picked = choice.Prompt?.Resolve(option);
        var result = picked == null ? option : $"{picked.Label} — {picked.Description}";
        return new(choice.Id, DecisionNumber(id, choice.Id), "choice",
            new("choice", choice.Prompt?.Title ?? "Demiglace のロゴ書体", result),
            choice.Issue, choice.Revision, option);
    }

    object? ChoiceFollowup(Guid id, WordmarkChoice choice, bool stale)
    {
        if (choice.Option != null) return FollowupBySource(id, choice.Id, choice.Owner);
        if (stale || FollowupRegistration(id).Builder == null) return null;
        var p = Find(id, choice.Owner);
        string[] options = choice.Prompt is {} prompt
            ? prompt.Options.Select((_, i) => $"choice{i+1}").ToArray()
            : ["playfairdisplay", "cormorantgaramond", "bodonimoda", "parisienne"];
        return new { offers = options.Select(o => OfferFollowup(p, choice.Owner, ChoiceSource(id, choice, o)))
            .Where(x => x != null).ToArray() };
    }

    static FollowupSource DocumentSource(DocumentChange change, string role, string? commit)
    {
        var scope = string.Join(", ", change.Changed.Select(k =>
            $"{k} v{change.Before.Single(v => v.Kind == k).Revision + 1}"));
        return new(change.Id, change.Number.ToString(), role, new("documents", scope, change.Reason), Commit: commit, Document: change.Origin);
    }

    object? DocumentFollowup(Project p, Guid person, DocumentChange change)
    {
        if (!p.Members[person].Allows("read")) return null;
        if (change.Status == "approved") return FollowupBySource(p.Id, change.Id, person);
        if (change.Status != "pending" || FollowupRegistration(p.Id).Builder == null ||
            change.Analysis == null || change.Analysis.Items.Any(x => x.Impact == "uncertain")) return null;
        var match = change.Git == null ? null : GitComparison(ReadGit(p.Id), change.Git);
        if (match is { Integrated: false }) return null;
        var missing = DocumentRoles.Where(r => !change.Approvals.Any(a => a.Role == r && LiveApproval(p, a))).ToArray();
        var role = missing.Length == 1 && p.Members[person].Allows(missing[0]) ? missing[0]
            : missing.Length == 0 && match != null ? "publish" : null;
        if (role == null) return null;
        var offer = OfferFollowup(p, person, DocumentSource(change, role, match?.Commit));
        return new { offers = offer == null ? Array.Empty<FollowupOffer>() : new[] {offer} };
    }
}
