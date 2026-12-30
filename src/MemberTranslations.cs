sealed partial class Store
{
    // Public numbers can diverge from member numbers. Only the internal ID joins the two records.
    static IEnumerable<(string Language,string[] Parts,bool Automatic)> MemberCopies(
        GuestBook book,Guid id,string title,string? body=null,bool detail=false)
    {
        if(book.Locales==null || book.Items.GetValueOrDefault(id)?.Ticket is not {} ticket ||
           ticket.Title!=title || detail && ticket.Body!=null && ticket.Body!=(body??""))yield break;
        var key=TicketKey(ticket.Number);
        var stamp=TicketStamp(ticket);
        foreach(var language in PublicLanguages)
        {
            if(book.Locales.GetValueOrDefault(language)?.GetValueOrDefault(key) is {} copy &&
               copy.Source==stamp && copy.Parts.Length==(string.IsNullOrWhiteSpace(ticket.Body)?1:2))
                yield return (language,copy.Parts,copy.Automatic);
        }
    }

    Dictionary<int,Dictionary<string,string>> MemberTitles(Project project,GuestBook? book,IEnumerable<IssueRef> rows)
    {
        Dictionary<int,Dictionary<string,string>> titles=[];
        if(book?.Locales==null || !GuestLive(project,book))return titles;
        foreach(var row in rows)
        {
            var copies=MemberCopies(book,row.Id,row.Title).ToDictionary(x=>x.Language,x=>x.Parts[0]);
            if(copies.Count>0)titles[row.Number]=copies;
        }
        return titles;
    }

    public object MemberIssueText(Guid project,Guid actor,Guid issue)
    {
        Require(project,actor,"read");
        var item=GetIssue(project,issue);
        var book=ActiveGuestBook(project);
        var entries=book==null?null:MemberCopies(book,issue,item.Fields.Title,item.Fields.Body,true).ToArray();
        return new {listStamp=ListStamp(project),item.Revision,copies=entries?.ToDictionary(x=>x.Language,x=>x.Parts),
            automaticLanguages=entries?.Where(x=>x.Automatic).Select(x=>x.Language).ToArray()};
    }
}
