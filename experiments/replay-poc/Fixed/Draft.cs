namespace Fixed;
public static class Draft
{
    public static string Save(string title) => string.IsNullOrWhiteSpace(title) ? "無題" : title;
}
