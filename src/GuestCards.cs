using System.Text;
using System.Text.RegularExpressions;

record GuestAlias(string Label,Guid Term);
record GuestRole(string? Agent,string? Alias);
record GuestTag(string Label,string Color);
record GuestCard(string Priority,GuestTag[] Tags,GuestRole? Assigned,GuestRole? Implementation);

sealed partial class Store
{
    static bool SafeAlias(Project p,string label) =>
        Regex.IsMatch(label,@"\A[\p{L}\p{N}][\p{L}\p{M}\p{N} _-]{0,39}\z",RegexOptions.CultureInvariant) &&
        !Guid.TryParse(label,out _) && SafeGuestLabel(p,label);

    Dictionary<Guid,GuestAlias> ActiveAliases(Project p,GuestBook? book) =>
        book?.Aliases?.Where(x=>DocumentReviewer(p,x.Key,"write") &&
            x.Value.Term==TermFor(p.Id,x.Key,"write") && SafeAlias(p,x.Value.Label))
            .ToDictionary()??[];

    Dictionary<Guid,GuestAlias>? PlanAliases(Project p,GuestPlan plan,GuestBook? previous)
    {
        if(plan.Aliases==null)return ActiveAliases(p,previous);
        var labels=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var result=new Dictionary<Guid,GuestAlias>();
        foreach(var (person,value) in plan.Aliases)
        {
            if(!DocumentReviewer(p,person,"write"))throw new Denied(403);
            var label=value?.Normalize(NormalizationForm.FormKC).Trim();
            if(label==null || !SafeAlias(p,label) || !labels.Add(label))throw new Denied(422);
            result.Add(person,new(label,TermFor(p.Id,person,"write")));
        }
        return result.Count==0?null:result;
    }

    // A visible issue never grants access to its member directory or the project's full tag catalog.
    Dictionary<Guid,GuestCard> GuestCards(Guid project,GuestBook book)
    {
        if(!book.Items.Values.Any(row=>row.Ticket!=null))return [];
        var p=Load<Project>("project/"+project)??throw new Denied(404);
        var aliases=ActiveAliases(p,book);
        var tags=TagsFor(project).Items.Where(t=>SafeGuestLabel(p,t.Label))
            .ToDictionary(t=>t.Id,t=>new GuestTag(t.Label,t.Color));
        GuestRole? Role(Guid? owner,string? agent)
        {
            if(owner is not Guid person)return null;
            return new(SafeGuestLabel(p,agent)?agent:null,aliases.GetValueOrDefault(person)?.Label);
        }
        return GuestRefs(project).Where(x=>book.Items.GetValueOrDefault(x.Id)?.Ticket!=null)
            .ToDictionary(x=>x.Id,x=>new GuestCard(x.Priority,
                (x.Tags??[]).Where(tags.ContainsKey).Select(id=>tags[id]).ToArray(),
                Role(x.Assignee,x.AgentName),Role(x.ReviewTransfer?.Implementer,x.ReviewTransfer?.ImplementerAgent)));
    }
}
