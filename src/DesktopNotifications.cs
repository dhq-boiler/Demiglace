using System.Text;

sealed partial class Store
{
    // Browser profiles can be shared. Never key an opt-in by the browser permission or a display name.
    public static string DesktopScope(Guid user) => Hash(Encoding.UTF8.GetBytes($"desktop/{user}"));

    sealed record DesktopTarget(string Key, string Kind, int Number, string? Origin = null);

    public object DesktopNotifications(Guid project, Guid user)
    {
        var p = Find(project, user);
        var scope = DesktopScope(user);
        string KeyFor(string part) => Hash(Encoding.UTF8.GetBytes($"{scope}/{project}/{part}"));
        var targets = new List<DesktopTarget>();
        if (p.Members[user].Allows("read"))
        {
            var path = $"inbox/{project}/{user}";
            var total = Count(path);
            var seen = Count(path + "/seen");
            // The desktop alert only needs a destination. Fetch the full inbox after navigation.
            for (int n = total; n > Math.Max(seen, total - 20); n--)
            {
                var row = Load<Notice>($"{path}/{n}") ?? throw new Denied(409);
                var key = KeyFor($"issue/{n}");
                targets.Add(row.Action == "prReview" && row.Version is int pr
                    ? new(key, "pull", pr)
                    : new(key, "issue", row.Number));
            }
        }
        var docs = DocumentNotifications(p, user, out var receipt);
        if (docs.Task is { Unread: true } task)
            targets.Add(new(KeyFor($"pending/{receipt.Pending}"), "document", task.Number, task.Origin));
        foreach (var doc in docs.Results.Where(x => x.Unread))
            targets.Add(new(KeyFor($"result/{doc.Number}"), "document", doc.Number, doc.Origin));
        return new { scope, targets };
    }
}
