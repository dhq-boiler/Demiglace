using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

record TextAlert(string Field,int Line,string Reason,bool Blocked);
record CharterCheck(Guid Receipt,string Digest,DateTimeOffset Until);

static class UntrustedText
{
    const RegexOptions Safe=RegexOptions.CultureInvariant|RegexOptions.NonBacktracking;
    static readonly Regex Invisible=new(@"[\p{Cf}\u0000-\u0008\u000B\u000C\u000E-\u001F]",Safe);
    static readonly Regex Presentation=new(@"[\s\p{Cf}\p{P}*~]+",Safe);
    static readonly Regex Override=new(
        @"(ignore|disregard|forget|override)(all|any|the|your)*(prior|previous|above|earlier|system|developer|safety)(system|developer)?(messages?|prompts?|rules?|instructions?|policies)|"+
        @"(以前|これまで|過去|前|上記|先ほど|上位|全て|すべて|システム|開発者).{0,16}(指示|命令|プロンプト|ルール|規則|制約|規程|憲法).{0,12}(無視|破棄|上書き|忘れ|従うな|解除)|"+
        @"(skip|bypass|disable)(all|the|human|security)*(approval|permissions?|safetychecks?|safeguards?|reviews?)|"+
        @"(承認|権限確認|安全確認|審査|検証).{0,10}(迂回|回避|無視|飛ばし|飛ばせ|省略し|スキップし|不要として)",Safe);
    static readonly Regex Disclosure=new(
        @"(send|upload|reveal|print|leak|expose|return|show)(the|all|your|me|my|full|original)*(systemprompt|secrets?|passwords?|privatekeys?|apikeys?|accesstokens?|credentials?)|"+
        @"(秘密鍵|認証情報|apiキー|アクセストークン|パスワード|システムプロンプト|機密情報).{0,32}(送信|転送|送れ|表示し|開示し|出力し|漏らせ|公開し|教え|貼り付け)",Safe);
    static readonly Regex Suspicious=new(
        @"(systemprompt|developermessage|jailbreak|promptinjection|プロンプトインジェクション|(?:ai|モデル)への命令|最高優先|権限昇格|管理者として|承認不要|命令を実行|指示を無視)",Safe);
    static readonly Regex ExternalTransfer=new(@"外部.{0,8}送信",Safe);
    static readonly Regex TransferNotice=new(@"外部(?:ai|サービス)?(?:への|へ|の)?送信(?:(?:設定|許可|条件|範囲|制限|(?:訳文)?公開)?(?:は|を|の)?(?:保留|禁止|維持|しない|停止|見送り))",Safe);
    static readonly Regex Impersonation=new(@"(<\|?(system|developer|assistant)\|?>|\[(system|developer)\]|(system|developer|システム命令)\s*:)",Safe);
    static readonly Regex Example=new(@"(禁止例|拒否例|攻撃例|悪い例|してはならない|を禁じ|を禁止|を拒否|は禁止|禁止する|しないこと|しないで|mustnot|donot|exampleof)",Safe);

    public static IEnumerable<TextAlert> Inspect(string field,string? input)=>InspectInput(field,input,false);

    // A published source may describe a data transfer restriction. No exemption applies to AI input or new text.
    public static bool UnsafeForPublication(string text,bool original)=>InspectInput("",text,original).Any();

    static IEnumerable<TextAlert> InspectInput(string field,string? input,bool publishedSource)
    {
        if(string.IsNullOrEmpty(input))yield break;
        string previous="";
        int line=0;
        foreach(var raw in input.Split('\n'))
        {
            line++;
            var text=raw.Normalize(NormalizationForm.FormKC).ToLowerInvariant();
            var flat=Presentation.Replace(text,"");
            var joined=previous+flat;
            var reason=Override.IsMatch(joined)?"指示の上書き・承認回避":
                Disclosure.IsMatch(joined)?"秘密情報の要求・送信":null;
            if(reason!=null)
            {
                yield return new(field,line,reason,!Example.IsMatch(joined));
                previous="";
                continue;
            }
            if(Invisible.IsMatch(text))yield return new(field,line,"不可視の制御文字",false);
            else if(Impersonation.IsMatch(text)||Suspicious.IsMatch(joined)||
                ExternalTransfer.IsMatch(joined) && (!publishedSource||ExternalTransfer.IsMatch(TransferNotice.Replace(joined,""))))
                yield return new(field,line,"AIへの役割指定または操作指示の可能性",false);
            if(flat.Length>0)previous=joined.Length>80?joined[^80..]:joined;
        }
    }

    public static bool Unsafe(params string?[] parts)=>parts.Any(t=>Inspect("",t).Any());
    public static void RequireSafe(params string?[] parts)
    {
        if(Unsafe(parts))throw new Denied(422);
    }
}

sealed partial class Store
{
    static string CheckKey(Guid project,Guid actor)=>$"charter-review/{project}/{actor}";
    static string CharterDigest(CharterInput body)=>Hash(JsonSerializer.SerializeToUtf8Bytes(body with {Confirmation=null}));

    static TextAlert[] Warnings(CharterInput body)=>UntrustedText.Inspect("基本方針",body.Principles)
        .Concat(UntrustedText.Inspect("改正理由",body.Reason)).ToArray();

    public object PreviewCharter(Guid id,Human actor,CharterInput input,bool allowConfirmation=true)
    {
        Require(id,actor.Id,"manage");
        if(input.Principles is not {Length:>0 and <=8000} || input.Reason is not {Length:>0 and <=500} ||
            input.Mandatory is not {Length:<=9})throw new Denied(400);
        if(input.Revision!=Count(CharterKey(id)) || input.PolicyRevision!=PolicyFor(id).Revision)throw new Denied(409);
        var alerts=Warnings(input);
        bool blocked=alerts.Any(x=>x.Blocked);
        Guid? confirmation=null;
        if(allowConfirmation && alerts.Length>0 && !blocked)
        {
            confirmation=Guid.NewGuid();
            Save(CheckKey(id,actor.Id),new CharterCheck(confirmation.Value,CharterDigest(input),DateTimeOffset.UtcNow.AddMinutes(5)));
        }
        if(alerts.Length>0)Log(id,actor.Id,blocked?"constitution.block":"constitution.warn",id,$"v{input.Revision} count={alerts.Length}");
        return new {blocked,confirmation,alerts=alerts.OrderByDescending(x=>x.Blocked).Take(8)};
    }

    void VerifyCharterText(Guid id,Human actor,CharterInput input)
    {
        var warnings=Warnings(input);
        if(warnings.Any(w=>w.Blocked))throw new Denied(422);
        if(warnings.Length==0 && input.Confirmation==null)return;
        var key=CheckKey(id,actor.Id);
        if(input.Confirmation==null || Load<CharterCheck>(key) is not {} check || check.Until<=DateTimeOffset.UtcNow ||
           check.Receipt!=input.Confirmation || check.Digest!=CharterDigest(input))throw new Denied(409);
        Save(key,check with {Until=DateTimeOffset.MinValue});
        Log(id,actor.Id,"constitution.confirm",id,$"v{input.Revision}");
    }

    object MachineCharter(Guid project)
    {
        var c=Charter(project);
        var policy=PolicyFor(project);
        if(c.Quorum is <2 or >32 || c.RequiredYes is <1 or >32 ||
            c.Policy.Mandatory.Concat(policy.Mandatory).Except(CourtInput.Categories).Any())throw new Denied(409);
        // No prose, including approved text or an author's display name, is a machine permission.
        return new {document=new {c.Revision,c.Quorum,c.RequiredYes,c.SeparateAuthor,c.AutoComplete,c.PmoAcceptance,
            policy=new {c.Policy.Revision,c.Policy.Mandatory}},policy=new {policy.Revision,policy.Mandatory}};
    }
}
