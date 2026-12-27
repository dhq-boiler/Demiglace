using System.Text.Json;

record InvoiceInput(int Revision,string Candidate,int Count,decimal? BilledYen,decimal? OtherYen,string Digest);
record InvoiceComparison(int Revision,Guid Actor,DateTimeOffset Recorded,InvoiceInput Input,
    decimal TotalYen,decimal EstimateYen,decimal DifferenceYen,decimal UpperYen);

sealed partial class Store
{
    static string InvoiceKey(Guid project,Guid quote)=>QuoteKey(project,quote)+"/billing";

    static string InvoiceOutcome(InvoiceComparison row)=>
        $"{row.Revision} {Hash(JsonSerializer.SerializeToUtf8Bytes(row,JsonSerializerOptions.Web))}";

    static int InvoiceVersion(JournalEvent entry)
    {
        if(entry.Outcome is not string text || text.IndexOf(' ') is not (>=1 and <=10) ||
            !int.TryParse(text.AsSpan(0,text.IndexOf(' ')),out var version) || version<1)
            throw new Denied(409);
        return version;
    }

    void VerifyInvoiceEvent(JournalEvent entry)
    {
        int version=InvoiceVersion(entry);
        var row=Load<InvoiceComparison>($"{InvoiceKey(entry.Project,entry.Target)}/{version}");
        if(row==null || row.Revision!=version || row.Input?.Revision!=version-1 ||
            row.Actor!=entry.Actor || InvoiceOutcome(row)!=entry.Outcome) throw new Denied(409);
    }

    void VerifyInvoiceHistory(Guid project,IEnumerable<JournalRow> rows,Guid? target=null)
    {
        var pending=new Dictionary<Guid,int>();
        var expected=new HashSet<string>();
        int summaries=target.HasValue?0:Count($"cloud/history/{project}");
        bool found=false;
        foreach(var row in rows)
        {
            var entry=row.Entry;
            var id=entry.Target;
            if(entry.Action=="cloud.billing.compare")
            {
                var key=InvoiceKey(project,id);
                if(expected.Add(key)) pending.Add(id,Count(key));
                int version=InvoiceVersion(entry);
                if(!pending.TryGetValue(id,out var last) || last!=version) throw new Denied(409);
                pending[id]=version-1;
                expected.Add($"{key}/{version}");
            }
            else if(entry.Action=="cloud.simulate")
            {
                if(!target.HasValue)
                {
                    if(summaries<=0 || pending.Remove(id,out var left) && left!=0)throw new Denied(409);
                    VerifySummary(project,summaries--,entry);
                    continue;
                }
                if(target!=id)continue;
                pending.Remove(id,out var remaining);
                found=true;
                var quote=Load<CloudQuote>(QuoteKey(project,id));
                if(remaining!=0 || quote?.Id!=id ||
                    Hash(JsonSerializer.SerializeToUtf8Bytes(quote,JsonSerializerOptions.Web))!=entry.Outcome)
                    throw new Denied(409);
            }
        }
        var prefix=target is Guid selected?QuoteKey(project,selected):$"cloud/quote/{project}";
        if(summaries!=0 || (target.HasValue && !found) || pending.Count!=0 ||
            !expected.SetEquals(Keys(prefix).Where(k=>k.Split('/').ElementAtOrDefault(4)=="billing")))
            throw new Denied(409);
    }

    CloudQuote CheckedQuote(Guid project,Guid actor,Guid id)
    {
        try
        {
            var quote=ReadQuote(project,actor,id);
            if(quote.PublicBasis!=null || Load<IssueCount>(InvoiceKey(project,id))!=null)
            {
                var head=Head(project);
                VerifyInvoiceHistory(project,VerifiedJournal(project,head,head.Sequence,id),id);
            }
            return quote;
        }
        catch(JsonException) { throw new Denied(409); }
    }

    InvoiceComparison? ReadInvoice(Guid project,Guid quote,int? revision=null)
    {
        var key=InvoiceKey(project,quote);
        int last=Count(key);
        if(revision==null && last==0)return null;
        int version=revision??last;
        if(version<1 || version>last)throw new Denied(404);
        return Load<InvoiceComparison>($"{key}/{version}")??throw new Denied(503);
    }

    public InvoiceComparison InvoiceRevision(Guid project,Guid actor,Guid quote,int revision)
    {
        CheckedQuote(project,actor,quote);
        return ReadInvoice(project,quote,revision)??throw new Denied(404);
    }

    public InvoiceComparison CompareInvoice(Guid project,Guid actor,Guid id,InvoiceInput input)
    {
        Require(project,actor,"manage");
        var quote=CheckedQuote(project,actor,id);
        if(quote.PublicBasis==null || quote.Selected==null || input.Candidate!=quote.Selected ||
            quote.Input.Demand.Count!=input.Count)throw new Denied(409);
        static bool Valid(decimal? amount)=>amount is >=0 and <=1_000_000_000 &&
            decimal.Round(amount.Value,8)==amount.Value;
        if(input.Revision<0 || !Valid(input.BilledYen) || !Valid(input.OtherYen) ||
            input.Digest is not {Length:64} || !input.Digest.All(char.IsAsciiHexDigitLower))
            throw new Denied(400);
        var prior=ReadInvoice(project,id);
        if(prior!=null && prior.Actor==actor && prior.Input==input)return prior;
        if(input.Revision!=(prior?.Revision??0))throw new Denied(409);
        var row=quote.Rows.Single(r=>r.Id==quote.Selected);
        if(row.TotalYen is not decimal estimate || row.UpperYen is not decimal upper)throw new Denied(409);
        var total=input.BilledYen!.Value+input.OtherYen!.Value;
        var next=new InvoiceComparison(checked(input.Revision+1),actor,DateTimeOffset.UtcNow,input,
            total,estimate,total-estimate,upper);
        var key=InvoiceKey(project,id);
        Save($"{key}/{next.Revision}",next);
        Save(key,new IssueCount(next.Revision));
        Log(project,actor,"cloud.billing.compare",id,InvoiceOutcome(next));
        return next;
    }
}
