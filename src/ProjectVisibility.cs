sealed partial class Store
{
    static GuestBook PrivateBook()=>new(0,Guid.Empty,Guid.Empty,"",0,0,[],[]);

    static bool GuestCommentEligible(Entry entry)=>!entry.ProjectOnly && entry.Kind==null &&
        entry.Unavailable==null && entry.RunId==null;

    static bool CanPublishText(string? text)
    {
        try{CheckGuestText(text);return true;}
        catch(Denied error) when(error.Status==422){return false;}
    }

    // Suggestions never grant access. Preview and confirmation validate the submitted choices again.
    object GuestDefaults(Guid project,Issue item,GuestRecord? row,bool live)
    {
        var path=$"entries/{project}/{item.Id}";
        var eligible=new List<Guid>();
        var excluded=0;
        var count=Count(path);
        for(int i=1;i<=count;i++)
        {
            var entry=Load<Entry>($"{path}/{i}")??throw new Denied(409);
            if(GuestCommentEligible(entry) && CanPublishText(entry.Text))eligible.Add(entry.Id);
            else if(entry.Kind==null)excluded++;
        }
        var titleSafe=CanPublishText(item.Fields.Title);
        var bodySafe=CanPublishText(item.Fields.Body);
        var first=!live && row==null;
        var listed=titleSafe && (first || row?.Ticket!=null || row?.ResumeBody!=null);
        var body=bodySafe && (first || row?.Ticket?.Body!=null || row?.ResumeBody==true);
        return new {item.Fields.Parent,titleSafe,bodySafe,listed,body,history=first || row?.History==true,
            eligible,excluded,comments=first?eligible.ToArray():eligible.Intersect(row?.Comments??[]).ToArray()};
    }

    public object RestrictGuestIssue(Guid id,Human actor,Guid issue,GuestConfirm input)
    {
        var p=Require(id,actor.Id,"po");
        if(id!=DogfoodingProject || !IsGuestOwner(p,actor.Id))throw new Denied(403);
        var book=GuestAt(id)??PrivateBook();
        if(input.Revision!=book.Revision)throw new Denied(409);
        GetIssue(id,issue);
        var children=GuestRefs(id).Select(x=>GetIssue(id,x.Id))
            .Where(x=>x.Fields.Parent.HasValue).ToLookup(x=>x.Fields.Parent!.Value,x=>x.Id);
        var pending=new Stack<Guid>();
        var hidden=new HashSet<Guid>();
        pending.Push(issue);
        while(pending.TryPop(out var key))
        {
            if(!hidden.Add(key))continue;
            var row=book.Items.GetValueOrDefault(key);
            book.Items[key]=new(row?.Number??0,null,false,[],null);
            foreach(var child in children[key])pending.Push(child);
        }
        SaveGuestChange(p,book,actor.Id,issue,"guest.restrict");
        return new {hidden=hidden.Count};
    }
}
