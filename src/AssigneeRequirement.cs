using System.Text.Json.Serialization;

record AssigneeRequirement(int Revision = 0, bool Enabled = false);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record AssigneeRequirementEdit([property: JsonRequired] int Revision, [property: JsonRequired] bool Enabled,
    [property: JsonRequired] int WorkflowRevision, [property: JsonRequired] int FlowRevision,
    [property: JsonRequired] int Directory);

sealed partial class Store
{
    // Updating this rule must not invalidate in-flight reviews bound to a handoff table revision.
    static string AssignmentRuleKey(Guid project) => $"assignee-required/{project}";
    AssigneeRequirement AssignmentRule(Guid project) => Load<AssigneeRequirement>(AssignmentRuleKey(project)) ?? new();

    public object ConfigureAssigneeRequirement(Guid id, Human actor, AssigneeRequirementEdit edit)
    {
        Require(id, actor.Id, "manage");
        var current = AssignmentRule(id);
        var policy = Handoffs(id);
        if (edit.Revision != current.Revision || edit.Enabled == current.Enabled ||
            edit.WorkflowRevision != policy.Revision || edit.FlowRevision != Flow(id).Revision ||
            edit.Directory != Agents(id).Revision) throw new Denied(409);
        if (edit.Enabled && policy.Edges.Length > 0 &&
            (policy.FlowRevision != edit.FlowRevision || policy.Directory != edit.Directory)) throw new Denied(409);
        var next = new AssigneeRequirement(checked(current.Revision + 1), edit.Enabled);
        var key = AssignmentRuleKey(id);
        Save(key, next);
        Save($"{key}/{next.Revision}", next);
        ChangeList(id);
        Log(id, actor.Id, "assignee.requirement", id,
            $"v{next.Revision} enabled={next.Enabled} handoff={policy.Revision} flow={edit.FlowRevision} directory={edit.Directory}");
        return AssigneeWorkflow(id, actor);
    }

    static Denied AssignmentBlocked() => new(422, "assignee-required");

    bool ActiveAssignee(Project p, IssueFields fields)
    {
        if (fields.Assignee is not Guid owner || !p.Members.TryGetValue(owner, out var member) ||
            !member.Allows("read") || Load<Human>("user/" + member.Name) is not { Digest.Length: > 0 } user ||
            user.Id != owner) return false;
        return fields.AgentName == null || member.Allows("write") &&
            Agents(p.Id).Items.Contains(new(owner, fields.AgentName));
    }

    bool MissingAssignee(Project p, Issue item) =>
        item.State != "open" && AssignmentRule(p.Id).Enabled && !ActiveAssignee(p, item.Fields);

    int UnassignedRevision(Guid project, Issue item) =>
        item.Fields.Assignee == null ? AssignmentRule(project).Revision : 0;

    bool ReviewNeedsAssignee(Guid project, Issue item, ReviewRequest? request = null)
    {
        if (item.State != "review") return false;
        var rule = AssignmentRule(project);
        // A runner may have skipped this unassigned request while the rule was enabled.
        if (item.Fields.Assignee == null && request != null && request.UnassignedRevision != rule.Revision) return true;
        return rule.Enabled && (Load<Project>($"project/{project}") is not {} p || !ActiveAssignee(p, item.Fields));
    }

    string UniqueHandoff(Project p, AssigneeFlow table, string type, string state, string from)
    {
        // A revoked candidate must not turn a choice between two people into silent consent for the other.
        var choices = table.Edges.Where(e => e.Type == type && e.State == state && e.From == from && e.To != "").ToArray();
        if (choices.Length != 1 || !HandoffTargets(p, table, type, state, from).Contains(choices[0].To))
            throw AssignmentBlocked();
        return choices[0].To;
    }

    Issue AssignOnMove(Project p, Human actor, Issue old, Issue next, Transition change)
    {
        var rule = AssignmentRule(p.Id);
        if (change.RequirementRevision is int expected && expected != rule.Revision) throw new Denied(409);
        if (next.State == "open" || next.State == old.State || old.ReviewTransfer != null) return next;
        var type = old.Fields.Type;
        var original = AssigneeKey(old.Fields);
        var table = Handoffs(p.Id);
        if (change.HandoffRevision is int revision && revision != table.Revision) throw new Denied(409);
        var route = table.Moves?.SingleOrDefault(x => x.Type == type && x.State == old.State &&
            x.From == original && x.NextState == next.State);
        if (route != null) return ApplyMoveAssignment(p, actor, old, next, table, route);
        if (!rule.Enabled) return next;
        if (old.Fields.Assignee != null && !ActiveAssignee(p, old.Fields)) throw AssignmentBlocked();
        if (original != "" && next.State != "working") return next;
        var triage = TagTriageFor(p.Id);
        if (!table.Edges.Any(e => e.Type == type))
        {
            if (original == "" || next.State == "working" &&
                (triage.Enabled && triage.Targets.Contains(original) || old.Fields.AgentName == PmoAgent ||
                 !CanOwnAgent(p, old.Fields.Assignee!.Value))) throw AssignmentBlocked();
            return next;
        }
        if (table.FlowRevision != Flow(p.Id).Revision || table.Directory != Agents(p.Id).Revision)
            throw AssignmentBlocked();

        var target = original;
        var state = old.State;
        if (target == "")
        {
            // Old unassigned tickets have no historical implementer to credit. Resolve only the next task.
            if (state != "open" && next.State != "working") throw AssignmentBlocked();
            if (state != "open" && table.Edges.Any(e => e.Type == type && e.State == state && e.From == "" && e.To != ""))
                target = UniqueHandoff(p, table, type, state, "");
            else
            {
                if (Flow(p.Id).End(state)) state = triage.State ?? "open";
                if (state != "open" && state != triage.State) throw AssignmentBlocked();
                target = UniqueHandoff(p, table, type, "open", "");
                if (triage.State != "working" && (state == triage.State || next.State == triage.State) &&
                    !triage.Targets.Contains(target))
                    throw AssignmentBlocked();
            }
        }

        var fromTriage = triage.Enabled && triage.Targets.Contains(target);
        if (fromTriage && !TagTriagers(p, Agents(p.Id)).Any(t => t.Key == target)) throw AssignmentBlocked();
        if (next.State == "working")
        {
            var forward = state != "open" && state != "review" &&
                table.Edges.Any(e => e.Type == type && e.State == state && e.From == target && e.To != "");
            if (fromTriage || forward)
                target = UniqueHandoff(p, table, type, state, target);
            if (target.EndsWith(":" + PmoAgent, StringComparison.Ordinal) ||
                triage.Enabled && triage.Targets.Contains(target)) throw AssignmentBlocked();
        }
        if (target == original)
        {
            if (!CanOwnAgent(p, old.Fields.Assignee!.Value)) throw AssignmentBlocked();
            return next;
        }
        if (Control(p.Id).Stopped || Governance(p.Id, old.Id) != null || LockedForApproval(p.Id, old) ||
            LatestOrder(p.Id, old.Id)?.Running == true || JobFor(p.Id, old.Id)?.State == "started")
            throw AssignmentBlocked();
        var parts = target.Split(':');
        var fields = next.Fields with {
            Assignee = Guid.Parse(parts.Length == 1 ? target : parts[1]), AgentName = parts.Length == 1 ? null : parts[2]
        };
        if (!ActiveAssignee(p, fields) || next.State == "working" && !CanOwnAgent(p, fields.Assignee!.Value))
            throw AssignmentBlocked();
        Log(p.Id, actor.Id, "issue.auto-assign", next.Id,
            $"v{next.Revision} {old.State} -> {next.State} rule={rule.Revision} handoff={table.Revision} from={original} to={target}");
        return next with { Fields = fields };
    }
}
