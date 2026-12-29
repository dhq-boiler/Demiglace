record ReviewCriterion(string Key, string Label);
record ReviewFinding(string Key, string Status, string Evidence);

sealed partial class Store
{
    ReviewCriterion[] ReviewPlan(Guid project,Issue issue)
    {
        var lines=(issue.Fields.Body??"").Split('\n').Select(x=>x.Trim())
            .Where(x=>x.StartsWith("- [ ] ") || x.StartsWith("- [x] ",StringComparison.OrdinalIgnoreCase))
            .Select(x=>x[6..].Trim()).Where(x=>x.Length>0).ToArray();
        if(lines.Length>64) throw new Denied(400);
        if(!ReviewBindings.TryGetValue(project,out var binding))
            return lines.Length==0 ? [new("issue",issue.Fields.Expected is {Length:>0} e ? e : issue.Fields.Title)]
                : lines.Select((x,i)=>new ReviewCriterion($"item-{i+1}",x)).ToArray();
        if(binding.SelfDevelopment)return AutomatedPlan(Catalog(project),issue.Number,lines);
        // Project-local numbers can refer to completely different test suites.
        if(lines.Length==0 || lines.Distinct(StringComparer.Ordinal).Count()!=lines.Length)
            return [new("unmapped","重複のない検証項目を課題に登録してください")];
        return [..lines.Select((label,i)=>new ReviewCriterion($"item-{i+1}",label)),
                new("assessment","独立したAIによる証拠の評価")];
    }

    static ReviewCriterion[] AutomatedPlan(ReviewCatalog catalog,int number,string[] lines)
    {
        ReviewCriterion[] tests=catalog.Items.GetValueOrDefault(number)?.Checks ??
            [new("unmapped","この課題に対応する専用テストの登録")];
        var extra=lines.Where(line=>!tests.Any(t=>t.Label==line))
            .Select((line,i)=>new ReviewCriterion($"unmapped-{i+1}",line));
        return [..tests,..extra,new("assessment","独立したAIによる証拠の評価")];
    }

    static ReviewCriterion[]? LegacyObservations(Guid project,Issue item,ReviewRequest? request)
    {
        if(request is not {Criteria:null,Lease:not null,Response:{Account:"demiglace-justice"} response} ||
            !ReviewBindings.TryGetValue(project,out var binding) || !binding.SelfDevelopment) return null;
        var tests=AutomatedPlan(ReviewCatalog.Bundled,item.Number,[])[..^1];
        if(tests.Length==0 || tests[0].Key is "unmapped" or "offline") return null;
        var line=response.Report.Split('\n').ElementAtOrDefault(1);
        var expected="行。確認項目 "+string.Join(", ",tests.Select(c=>c.Key))+"。終了コード 0。必須検査充足=True";
        return line!=null && line.StartsWith("Docker統合試験 PASS ",StringComparison.Ordinal) &&
            line.EndsWith(expected,StringComparison.Ordinal) ? tests : null;
    }

    static void ValidateFindings(ReviewCriterion[]? plan,ReviewFinding[]? results,string outcome)
    {
        if(plan is not {Length:>0} || results==null)
        {
            if(outcome!="inconclusive" || results!=null) throw new Denied(400);
            return;
        }
        if(results.Length!=plan.Length) throw new Denied(400);
        for(int i=0;i<plan.Length;i++)
        {
            var r=results[i];
            if(r==null || plan[i].Key!=r.Key || r.Status is not ("pass" or "fail" or "inconclusive") ||
                string.IsNullOrWhiteSpace(r.Evidence) || r.Evidence.Length>500 ||
                r.Key.StartsWith("unmapped",StringComparison.Ordinal) && r.Status!="inconclusive") throw new Denied(400);
        }
        var expected=results.Any(r=>r.Status=="inconclusive") ? "inconclusive" :
            results.Any(r=>r.Status=="fail") ? "fail" : "pass";
        if(outcome!=expected) throw new Denied(400);
    }
}
