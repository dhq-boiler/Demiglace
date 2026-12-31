using System.Text;
using System.Text.RegularExpressions;

// Rank only the supplied project corpus. Neither source documents nor incidents are model instructions.
static class OperationsModel
{
    static readonly Regex Words=new(@"[a-z0-9][a-z0-9_-]+|[\p{IsCJKUnifiedIdeographs}\p{IsHiragana}\p{IsKatakana}]+",
        RegexOptions.CultureInvariant|RegexOptions.NonBacktracking);
    static readonly HashSet<string> Stop=["the","for","with","when","then","from","and","are","this","after",
        "on","if","to","in","of","as","is","or","する","した","して","しま","ます","への","から","され","ない","あり"];
    static readonly (string Topic,string Examples)[] Subjects=[
        ("backup","backup backups snapshot snapshots retention export archive data storage schema migration persistence バックアップ 世代 保管 保存 永続化 スナップショット データベース スキーマ 保持 移行"),
        ("restore","restore recovery import integrity failover downtime schema migration data corruption snapshot 復元 リストア 整合 復旧 移行 破損 障害 データ 形式"),
        ("monitor","monitoring metrics latency errors tracing alarms health threshold timeout failure alert slow 監視 計測 遅延 ログ 警告 しきい値 閾値 エラー タイムアウト 可用性 性能"),
        ("rollback","rollback revert release deploy rollout compatibility migration configuration downgrade 切り戻し ロールバック リリース 戻す 配布 旧版 後方互換 設定 互換性 移行"),
        ("notify","announce communication notice notification users notify changes maintenance downtime migration outage 周知 連絡 通知 利用者 変更告知 停止 影響範囲 お知らせ 休止 メンテナンス")
    ];
    static HashSet<string> Features(string input)
    {
        var result=new HashSet<string>(StringComparer.Ordinal);
        foreach(Match m in Words.Matches(input.Normalize(NormalizationForm.FormKC).ToLowerInvariant()))
        {
            var s=m.Value;
            if(s[0]<128)
            {
                if(s.Length<=80 && !Stop.Contains(s))result.Add(s);
            }
            else for(int i=0;i<s.Length-1;i++)
            {
                var pair=s.Substring(i,2);
                if(!Stop.Contains(pair))result.Add(pair);
            }
        }
        return result;
    }

    // TF-IDF nearest neighbours downweight vocabulary shared by every chapter of a service.
    public static double[] Similarity(string query,string[] corpus)
    {
        var wanted=Features(query);
        var terms=corpus.Select(Features).ToArray();
        var totals=terms.SelectMany(x=>x).GroupBy(x=>x).ToDictionary(g=>g.Key,g=>g.Count());
        double Weight(string term)=>Math.Pow(1+Math.Log((1.0+terms.Length)/(1.0+totals.GetValueOrDefault(term))),2);
        var norm=wanted.Sum(Weight);
        return terms.Select(row=>norm==0 || row.Count==0?0:
            row.Where(wanted.Contains).Sum(Weight)/Math.Sqrt(row.Sum(Weight)*norm)).ToArray();
    }

    public static IEnumerable<object> Impacts(OpsChapter[] chapters,string changes)
    {
        var texts=chapters.Select(c=>c.Title+" "+c.Body).Prepend(changes).ToArray();
        foreach(var (topic,examples) in Subjects)
        {
            var weights=Similarity(examples,texts);
            var terms=examples.Split(' ');
            var triggers=terms.Where(s=>changes.Contains(s,StringComparison.OrdinalIgnoreCase)).ToArray();
            yield return new {topic,related=triggers.Length>0,triggers,
                paths=chapters.Select((c,i)=>new {c.Path,match=weights[i+1],text=texts[i+1]})
                    .Where(x=>x.match>0 && terms.Any(s=>x.text.Contains(s,StringComparison.OrdinalIgnoreCase)))
                    .OrderByDescending(x=>x.match).Select(x=>x.Path).ToArray()};
        }
    }
}

sealed partial class Store
{
    object? ManualImpacts(Guid p,OpsChapter[] approved)
    {
        var head=DocumentIndex(p);
        if(head.Latest==0 || approved.Length==0)return null;
        var change=ChangeAt(p,head.Latest);
        if(change.Status is not ("pending" or "approved"))return null;
        string[] Lines(int n,bool git,string kind)
        {
            if(n==0)return [];
            var text=git?string.Join('\n',ChaptersAt(p,n,kind).Select(v=>v.Body)):SourceAt(p,n,kind);
            return text.Split('\n',StringSplitOptions.TrimEntries|StringSplitOptions.RemoveEmptyEntries);
        }
        var changes=new List<string> {change.Reason};
        foreach(var kind in change.Changed)
        {
            var prior=change.Before.Single(v=>v.Kind==kind);
            var old=Lines(prior.Source,prior.Git,kind);
            var next=Lines(change.Number,change.Git!=null,kind);
            changes.AddRange(next.Except(old));
            changes.AddRange(old.Except(next));
        }
        var diff=string.Join('\n',changes);
        if(UntrustedText.Unsafe(diff) || SecretPattern.IsMatch(diff))return null;
        return new {change.Number,change.Status,change.Origin,change.Changed,
            suggestions=OperationsModel.Impacts(approved,diff).ToArray()};
    }

    static object[] RecoveryAdvice(OperationsIncident item,OpsChapter[] chapters)
    {
        var ranks=OperationsModel.Similarity(item.Scope+" "+item.Impact,chapters.Select(c=>c.Title+" "+c.Body).ToArray());
        return chapters.Select((chapter,i)=>new {chapter.Path,match=ranks[i],priority=chapter.Kind is "recovery" or "incident",
            applicability=item.Version==null || chapter.Versions.Length==0?"unknown":
                chapter.Versions.Contains(item.Version)?"matched":"different",
            quote=chapter.Body.Split('\n',StringSplitOptions.TrimEntries|StringSplitOptions.RemoveEmptyEntries)
                .FirstOrDefault(x=>!x.StartsWith('#')&&!x.StartsWith("Versions:",StringComparison.OrdinalIgnoreCase)&&
                    !x.StartsWith("対象版:")) is {} line?line[..Math.Min(180,line.Length)]:chapter.Title
        }).Where(x=>x.priority || x.match>0).OrderBy(x=>x.applicability switch {"matched"=>0,"unknown"=>1,_=>2})
          .ThenByDescending(x=>x.priority).ThenByDescending(x=>x.match).ToArray();
    }
}
