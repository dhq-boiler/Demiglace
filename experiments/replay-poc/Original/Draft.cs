namespace Original;
public static class Draft
{
    public static string Save(string title) => string.IsNullOrWhiteSpace(title)
        ? throw new System.InvalidOperationException("Draft title is empty.") : title;
}
