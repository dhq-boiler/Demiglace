namespace Regression;
public static class Draft
{
    public static string Save(string title)
    {
        var normalized = title.Trim();
        if (normalized.Length == 0) throw new System.InvalidOperationException("Draft title is empty.");
        return normalized;
    }
}
