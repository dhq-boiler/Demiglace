using System.Text.Json.Serialization;

record TriageAdvance(int Revision = 0, string? State = null, int FlowRevision = 0, int After = 0);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record TriageAdvanceEdit([property: JsonRequired] int Revision, [property: JsonRequired] int Registration,
    [property: JsonRequired] int Policy, [property: JsonRequired] int FlowRevision,
    [property: JsonRequired] bool Enabled, string? State = null);

sealed partial class Store
{
    // Starting implementation, review, approvals and closing have independent authorization paths.
    static FlowNode? TriageDestination(IssueFlow flow, TagTriagePolicy policy)
    {
        if (!policy.Enabled || policy.State is not {} id || id is "open" or "working" or "review" or "done") return null;
        var target = flow.Nodes.SingleOrDefault(n => n.Id == id);
        if (target == null || target.Terminal || target.Approver != null || flow.Node("open").Approver != null) return null;
        return flow.Edges.Any(e => e.From == "open" && e.To == id && !e.RequireReason &&
            flow.Permission(e) == "write" && flow.Action(e) == "go:" + id) ? target : null;
    }

    object AdvanceStatus(Project p, TriageRegistration binding, Guid viewer)
    {
        var step = binding.Advance ?? new();
        var flow = Flow(p.Id);
        var target = TriageDestination(flow, TagTriageFor(p.Id));
        var active = AuthorizedTriage(p, binding) && target != null;
        return new {
            step.Revision, step.After, configured = step.State != null,
            enabled = active && step.FlowRevision == flow.Revision && step.State == target?.Id,
            target = target?.Id, label = target?.Label, owner = binding.Agent?.Owner == viewer,
            canEnable = active && binding.Agent?.Owner == viewer && !AiControl(p.Id).Stopped
        };
    }

    public object ConfigureTriageAdvance(Guid id, Human actor, TriageAdvanceEdit edit)
    {
        var p = Require(id, actor.Id, "manage");
        var binding = Registration(id);
        var old = binding.Advance ?? new();
        var policy = TagTriageFor(id);
        var flow = Flow(id);
        if (binding.Agent == null || binding.Revision != edit.Registration || policy.Revision != edit.Policy ||
            flow.Revision != edit.FlowRevision || old.Revision != edit.Revision) throw new Denied(409);
        if (edit.Enabled)
        {
            if (actor.Id != binding.Agent.Owner || !AuthorizedTriage(p, binding)) throw new Denied(403);
            if (AiControl(id).Stopped || old.State != null && old.FlowRevision == flow.Revision) throw new Denied(409);
            if (edit.State == null || TriageDestination(flow, policy)?.Id != edit.State) throw new Denied(422);
        }
        else if (edit.State != null || old.State == null) throw new Denied(409);

        var next = new TriageAdvance(checked(old.Revision + 1), edit.State, flow.Revision, Count($"count/{id}"));
        // A workflow change never issues a new credential or extends a runner's authority.
        Save(AutoTagRoot(id), binding with { Advance = next });
        ChangeList(id);
        Log(id, actor.Id, edit.Enabled ? "tags.advance.enable" : "tags.advance.disable", id,
            $"v{next.Revision} registration={binding.Revision} flow={flow.Revision} state={next.State} after={next.After}");
        return TagTriage(id, actor);
    }

    void AdvanceAfterTriage(Project p, TriageRegistration binding, InitialTagJob job, Human owner, Issue current)
    {
        // The worker supplies only tag indices. Resolve the route again inside the transaction saving those tags.
        if (job.AdvanceRevision == 0 || binding.Advance is not { State: {} state } step ||
            step.Revision != job.AdvanceRevision || current.Number <= step.After || current.State != "open" ||
            current.Resolution != null || current.Revision != job.Revision) return;
        // A follow-up already has a single transaction for triage, handoff and start.
        if (FollowupForIssue(p.Id, current.Id) != null) return;
        var flow = Flow(p.Id);
        if (flow.Revision != step.FlowRevision || TriageDestination(flow, TagTriageFor(p.Id))?.Id != state) return;
        var agent = binding.Agent!.Name;
        var next = MoveCore(p.Id, owner, current.Id, new(current.Revision, "go:" + state, FlowRevision: flow.Revision),
            false, null, triageAgent: agent);
        Log(p.Id, owner.Id, "tags.advance.applied", current.Id,
            $"v{next.Revision} agent={agent} open -> {state} rule={step.Revision} flow={flow.Revision} request={job.Request}");
    }
}
