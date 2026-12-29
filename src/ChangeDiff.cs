using System.Text.RegularExpressions;

sealed partial class Store
{
    static bool PrSha(string? value)=>value?.Length==40 && value.All(char.IsAsciiHexDigit) &&
        value.ToLowerInvariant()==value && value.Any(c=>c!='0');

    static bool PrPath(string? path)=>path is {Length:>0 and <=512} &&
        !path.Any(char.IsControl) && !path.Split('/').Any(part=>part is "." or ".." or "");

    static PrPosition PrLine(PrDiff? diff,PrPosition? pin)
    {
        if(diff==null || pin==null || pin.Side is not ("left" or "right") || pin.Line<=0)throw new Denied(400);
        var file=diff.Files.SingleOrDefault(x=>x.Path==pin.Path);
        if(file==null || file.Binary || !PrLines(file).Contains(pin))throw new Denied(400);
        return pin;
    }

    static IEnumerable<PrPosition> PrLines(PrFile file)
    {
        int left=0,right=0,l=0,r=0;
        bool header=false;
        foreach(string line in file.Patch.Split('\n'))
        {
            if(line.StartsWith("@@",StringComparison.Ordinal))
            {
                var m=Regex.Match(line,@"\A@@ -([0-9]{1,8})(?:,([0-9]{1,8}))? \+([0-9]{1,8})(?:,([0-9]{1,8}))? @@");
                if(!m.Success || l!=0 || r!=0)throw new Denied(400);
                int Num(int i)=>m.Groups[i].Success?int.Parse(m.Groups[i].Value):1;
                if(Num(1)<left || Num(3)<right)throw new Denied(400);
                (left,l,right,r)=(Num(1),Num(2),Num(3),Num(4));
                header=true;
                continue;
            }
            if(line is "" or @"\ No newline at end of file")continue;
            if(!header || line[0] is not (' ' or '-' or '+'))throw new Denied(400);
            if(line[0]!='+')
            {
                if(--l<0 || left<=0)throw new Denied(400);
                yield return new(file.Path,"left",left++);
            }
            if(line[0]!='-')
            {
                if(--r<0 || right<=0)throw new Denied(400);
                yield return new(file.Path,"right",right++);
            }
        }
        if(l!=0 || r!=0)throw new Denied(400);
    }

    static void PrValidateDiff(PrDiff diff)
    {
        if(!PrSha(diff.Base) || !PrSha(diff.Head) || (diff.Conflict?diff.Tree!=null:!PrSha(diff.Tree)) ||
           diff.Commits is not {Length:<=200} || diff.Files is not {Length:<=100})throw new Denied(400);
        HashSet<string> seen=[];
        foreach(var commit in diff.Commits)
        {
            if(commit==null || !PrSha(commit.Sha) || !seen.Add(commit.Sha))throw new Denied(400);
            PrText(commit.Subject,512,true);
            PrText(commit.Author,160,true);
        }
        if(diff.Commits.Length>0 && diff.Commits[^1].Sha!=diff.Head)throw new Denied(400);
        seen.Clear();
        foreach(var file in diff.Files)
        {
            if(file==null || !PrPath(file.Path) || !seen.Add(file.Path) || file.Status is not ("added" or "removed" or "modified") ||
                file.Patch==null || file.Binary && file.Patch!="")throw new Denied(400);
            _=PrLines(file).Count();
        }
    }

    static void PrValidateOrigin(PrOrigin value)
    {
        if(value.Number<1 || !PrBranch(value.Source) || value.State is not ("open" or "merged" or "closed" or "draft") ||
           value.Checks is not ("pass" or "fail" or "pending" or "none" or "unknown") ||
           (value.State=="merged"?!PrSha(value.Merged):value.Merged!=null) ||
           value.Remarks is not {Length:<=300})throw new Denied(400);
        PrText(value.Id,120);
        PrText(value.Author,100);
        PrTitle(value.Title);
        PrText(value.Body,12000,true);
        HashSet<string> ids=[];
        foreach(var r in value.Remarks)
        {
            if(r==null || !ids.Add(PrText(r.Id,120)) ||
               r.Kind is not ("approve" or "changes" or "dismissed" or "comment" or "inline") ||
               r.Head!=null && !PrSha(r.Head) ||
               r.Position is {} pos && (!PrPath(pos.Path) || pos.Line<1 || pos.Side is not ("left" or "right")))
                throw new Denied(400);
            PrText(r.Author,100);
            PrText(r.Text,8000,true);
        }
    }
}
