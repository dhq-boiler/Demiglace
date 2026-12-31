using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

record Human(Guid Id, string Name, string Digest);
record Grant(string Name, string[] Roles, string[] Sensitive, DateTimeOffset? Until, bool Pending, string? DisplayName=null)
{
    public string Caption()=>DisplayName is null?Name:$"{DisplayName}（@{Name}）";
    public bool Current => Until is null || Until > DateTimeOffset.UtcNow;
    public bool Allows(string action) => !Pending && Current && action switch
    {
        "read" => Roles.Any(r => r is "read" or "write" or "run" or "approve"),
        "write" or "run" or "approve" or "environment" or "manage" or "audit" or "legislate" or "pm" or "po" => Roles.Contains(action),
        _ => false
    };
    public bool CanRead(string kind) => Allows("read") && (kind == "normal" || Sensitive.Contains(kind));
}
record Project(Guid Id, string Name, int Revision, Dictionary<Guid,Grant> Members,int LogoRevision=0,bool HasLogo=false);
record Change(int Revision, string[] Roles, string[] Sensitive, DateTimeOffset? Until,string? DisplayName=null);
record Audit(DateTimeOffset At, Guid Actor, Guid Target, string Action, Grant? Grant, Grant? Previous=null, string? ActorName=null);
record Attachment(string Kind, string Digest, long Bytes=0, DateTimeOffset? Expires=null,
    DateTimeOffset? ProtectUntil=null, string? DeleteReason=null, Guid? DeletedBy=null,
    DateTimeOffset? DeletedAt=null, string Category="unknown")
{
    public bool Expired => Expires <= DateTimeOffset.UtcNow && !(ProtectUntil > DateTimeOffset.UtcNow);
}
record NewProject(string Name);
sealed class Denied(int status,string? auditReason=null) : Exception
{
    public string? AuditReason => auditReason;
    public int Status => status;
}

sealed partial class Store
{
    static byte[] Key(string key) => Encoding.UTF8.GetBytes("demiglace/v1/" + key);
    T? Load<T>(string key) where T : class =>
        db.Get(Key(key)) is byte[] data ? JsonSerializer.Deserialize<T>(data) : null;
    void Save<T>(string key, T value) => db.Put(Key(key), JsonSerializer.SerializeToUtf8Bytes(value));
    public void BeginAccess() => db.Begin();
    public void AbortAccess() { db.Rollback(); changedLists=null; }
    public void FinishAccess() { db.Commit(); NotifyLists(); }

    static bool ValidName(string name) => Regex.IsMatch(name, @"\A[a-z][a-z0-9_-]{0,31}\z");
    public int AccountCommand(string command, string name)
    {
        if (!ValidName(name) || command is not ("create" or "create-admin" or "promote" or "demote" or "rotate" or "disable")) return 2;
        db.Begin();
        var old = Load<Human>("user/" + name);
        if ((old is null) != (command is "create" or "create-admin")) return 3;
        if(command is "promote" or "demote")
        {
            if(old!.Digest.Length==0)return 3;
            Save("system-admin/"+old.Id,new SystemRole(command=="promote"));
            db.Commit();
            return 0;
        }
        if (command == "disable" && old != null)
        {
            foreach (var id in Index(old.Id))
            {
                var p = Load<Project>($"project/{id}")!;
                if (p.Members[old.Id].Allows("manage") && !HasManager(p, old.Id)) return 4;
            }
        }
        var token = name + "." + Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
        var digest = command == "disable" ? "" : Hash(Encoding.UTF8.GetBytes(token));
        var account=new Human(old?.Id ?? Guid.NewGuid(), name, digest);
        Save("user/" + name,account);
        if(old!=null && (old.Digest.Length==0)!=(account.Digest.Length==0))
            foreach(var project in Index(old.Id))
            {
                ChangeList(project);
                RetireTagTriager(project,null,old.Id);
                RetireAutoTranslator(project,null,old.Id);
                if(FollowupRegistration(project).Builder?.Owner==old.Id)RetireFollowups(project,null);
                ClearDocumentNotifications(project,old.Id);
                Save(DocumentTerm(project,old.Id,"approve"),new GuidRef(Guid.NewGuid()));
                Save(DocumentTerm(project,old.Id,"monitor"),new GuidRef(Guid.NewGuid()));
                if(!IsGuestProject(project))continue;
                ResetLimitedProjectRead(project,old.Id);
                Save(DocumentTerm(project,old.Id,"access-owner"),new GuidRef(Guid.NewGuid()));
                Save(DocumentTerm(project,old.Id,"write"),new GuidRef(Guid.NewGuid()));
            }
        if(command is "create-admin" or "disable")
            Save("system-admin/"+account.Id,new SystemRole(command=="create-admin"));
        if(command=="disable" && old!=null)
            foreach(var project in Index(old.Id)) ResetElector(project,old.Id);
        db.Commit();
        if (command != "disable") Console.WriteLine(token);
        return 0;
    }

    public Human Authenticate(string header)
    {
        if (!header.StartsWith("Bearer ", StringComparison.OrdinalIgnoreCase)) throw new Denied(401);
        var token = header[7..];
        var name = token.Split('.')[0];
        if (!ValidName(name)) throw new Denied(401);
        var user = Load<Human>("user/" + name);
        if (user is null || !CryptographicOperations.FixedTimeEquals(
            Convert.FromHexString(user.Digest), SHA256.HashData(Encoding.UTF8.GetBytes(token))))
            throw new Denied(401);
        return user;
    }

    HashSet<Guid> Index(Guid user) => Load<HashSet<Guid>>($"index/{user}") ?? [];
    Project Find(Guid id, Guid user, bool pending = false)
    {
        var project = Load<Project>($"project/{id}");
        if (project is null || !project.Members.TryGetValue(user, out var member) ||
            !member.Current || member.Pending != pending) throw new Denied(404);
        return project;
    }

    public IEnumerable<object> Projects(Guid user)
    {
        foreach (var id in Index(user))
        {
            var p = Load<Project>($"project/{id}");
            if (p != null && p.Members.TryGetValue(user, out var g) && g.Current)
                yield return new { id, p.Name, p.Revision, hasLogo=!g.Pending && p.HasLogo, grant = g,
                    workspaceDisplay=g.Pending ? null : DisplayAt(id),
                    visibility=!g.Pending && IsGuestProject(id) && GuestLive(p,GuestAt(id))?"public":"private" };
        }
    }

    public Project Require(Guid id, Guid user, string action)
    {
        var p = Find(id, user);
        if (!p.Members[user].Allows(action)) throw new Denied(403);
        return p;
    }

    public static readonly string[] Roles = ["read","write","run","approve","environment","manage"];
    public static readonly string[] Kinds = ["log","video","file"];

    public Guid Create(Human actor, NewProject input)
    {
        if(!SystemAdmin(actor.Id))throw new Denied(403);
        if (string.IsNullOrWhiteSpace(input.Name) || input.Name.Length > 80) throw new Denied(400);
        var p = new Project(Guid.NewGuid(), input.Name.Trim(), 0, []);
        Record(p, actor.Id, actor.Id, "create", new Grant(actor.Name, Roles, [], null, false));
        Save($"workspace-display/{p.Id}", new WorkspaceDisplay(0, 0, []));
        return p.Id;
    }

    bool HasManager(Project p, Guid? except = null) =>
        p.Members.Any(m => m.Key != except && m.Value.Allows("manage") && m.Value.Until is null &&
            Load<Human>("user/" + m.Value.Name)?.Digest.Length > 0);

    // PM adds a separate document vote. It does not replace the PO or expand agent scopes.
    static bool AddsOnlyPmToOwner(Grant? before,Grant? after) =>
        before!=null && after!=null && before.Allows("po") && before.Allows("read") &&
        !before.Allows("pm") && after.Allows("pm") && before.Name==after.Name &&
        before.DisplayName==after.DisplayName && before.Until==after.Until &&
        before.Sensitive.ToHashSet().SetEquals(after.Sensitive) &&
        before.Roles.Append("pm").ToHashSet().SetEquals(after.Roles);

    // A manager reading their own project's files does not delegate that access to clients.
    static bool AddsOnlyFileToActingOwner(Grant? before,Grant? after) =>
        before!=null && after!=null && before.Allows("po") && before.Allows("manage") &&
        before.Allows("read") && after.Allows("read") && before.Name==after.Name &&
        before.DisplayName==after.DisplayName && before.Until==after.Until &&
        before.Roles.ToHashSet().SetEquals(after.Roles) && !before.Sensitive.Contains("file") &&
        before.Sensitive.Append("file").ToHashSet().SetEquals(after.Sensitive);

    void Record(Project p, Guid actor, Guid target, string action, Grant? next)
    {
        var actorName=p.Members.GetValueOrDefault(actor)?.Name??next?.Name;
        var previous=p.Members.GetValueOrDefault(target);
        UpdateLimitedProjectRead(p.Id,target,previous,next);
        if((previous?.Allows("legislate")==true)!=(next?.Allows("legislate")==true))
            ResetElector(p.Id,target);
        UpdateDocumentTerms(p.Id,target,previous,next);
        if(CanIssueMonitor(previous)!=CanIssueMonitor(next))
            Save(DocumentTerm(p.Id,target,"monitor"),new GuidRef(Guid.NewGuid()));
        var index = Index(target);
        if (next is null)
        {
            p.Members.Remove(target);
            index.Remove(p.Id);
        }
        else
        {
            p.Members[target] = next;
            index.Add(p.Id);
        }
        if (!HasManager(p)) throw new Denied(409);
        if(p.Revision>0 && action!="display-name")
        {
            if(action=="invite")SupersedeParticipation(p.Id,target);
            var fileOnly=action=="change" && actor==target && AddsOnlyFileToActingOwner(previous,next);
            var keepOwner=fileOnly || action=="change" && AddsOnlyPmToOwner(previous,next);
            if(!keepOwner && (previous?.Allows("po")==true || next?.Allows("po")==true))
                Save(DocumentTerm(p.Id,target,"access-owner"),new GuidRef(Guid.NewGuid()));
            if(Load<GuidRef>(JoinStamp(p.Id,target))!=null)Save(JoinStamp(p.Id,target),new GuidRef(Guid.Empty));
            if(!fileOnly)InvalidateClients(p.Id,target,actor);
            if(!keepOwner)
            {
                RetireTagTriager(p.Id,actor,target,keepHuman:previous?.Allows("write")==true && next?.Allows("write")==true);
                ResetAgentPermissions(p.Id,target,actor);
            }
        }
        var revision = checked(p.Revision + 1);
        Save($"index/{target}", index);
        Save($"project/{p.Id}", p with { Revision = revision });
        ChangeList(p.Id);
        Log(p.Id,actor,"member."+action,target,$"v{revision}");
        Save($"audit/{p.Id}/{revision}", new Audit(DateTimeOffset.UtcNow, actor, target, action, next,previous,actorName));
    }

    public void Accept(Guid id, Guid actor, int revision)
    {
        var p = Find(id, actor, true);
        if (p.Revision != revision) throw new Denied(409);
        Record(p, actor, actor, "accept", p.Members[actor] with { Pending = false });
    }

    public void ChangeMember(Guid id, Guid actor, string name, Change change, bool remove)
    {
        var p = Require(id, actor, "manage");
        if (p.Revision != change.Revision) throw new Denied(409);
        if (!ValidName(name)) throw new Denied(400);
        var target = Load<Human>("user/" + name) ?? throw new Denied(404);
        var old = p.Members.GetValueOrDefault(target.Id);
        if (remove)
        {
            if (old is null) throw new Denied(404);
            Record(p, actor, target.Id, "revoke", null);
            return;
        }
        if (target.Digest.Length == 0 || change.Roles is not {Length: >0 and <=9} ||
            change.Sensitive is not {Length: <=3} || change.Roles.Except([..Roles,"audit","legislate","pm","po"]).Any() ||
            (change.Roles.Contains("audit") && (change.Roles.Length!=1 || change.Sensitive.Length!=0)) ||
            change.Sensitive.Except(Kinds).Any() || change.Until <= DateTimeOffset.UtcNow)
            throw new Denied(400);
        var display=old?.DisplayName;
        if(change.DisplayName is string raw)
        {
            if(raw.Length>64||raw.Any(c=>char.IsControl(c)||c is >= '\u202a' and <= '\u202e' or >= '\u2066' and <= '\u2069'))
                throw new Denied(400);
            display=string.IsNullOrWhiteSpace(raw)?null:raw.Trim();
        }
        var pending = old is null || old.Pending || !old.Current;
        var grant = new Grant(name, change.Roles.Distinct().ToArray(), change.Sensitive.Distinct().ToArray(),
            change.Until?.ToUniversalTime(), pending,display);
        if(old!=null && change.DisplayName!=null && old.Pending==pending && old.Until==grant.Until &&
            old.Roles.ToHashSet().SetEquals(grant.Roles) && old.Sensitive.ToHashSet().SetEquals(grant.Sensitive))
        {
            if(old.DisplayName==display)return;
            Record(p,actor,target.Id,"display-name",old with {DisplayName=display});
            return;
        }
        Record(p, actor, target.Id, pending ? "invite" : "change", grant);
    }

    public Audit History(Guid id, Guid actor, int revision)
    {
        Require(id, actor, "manage");
        return Load<Audit>($"audit/{id}/{revision}") ?? throw new Denied(404);
    }

}
