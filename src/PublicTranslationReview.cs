using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
record PublicationReviewEdit(string Action, [property:JsonRequired] int Revision,
    [property:JsonRequired] int Book, [property:JsonRequired] Guid Version, bool Confirmed);
record PublicationReview(int Revision = 0, Guid? Owner = null, Guid Term = default,
    Guid Publisher = default, Guid PublicTerm = default, int Control = 0);
record ReviewSummary(DateTimeOffset At, int Published, int Held, int Manual, int Book);
record ReviewSummaries(ReviewSummary[] Items);

sealed partial class Store
{
    static string ReviewRuleKey(Guid id, string language) => LocalePath(id, language) + "/auto-review";
    PublicationReview ReviewRule(Guid id, string language) => Load<PublicationReview>(ReviewRuleKey(id, language)) ?? new();

    bool ReviewEnabled(Project p, GuestBook book, PublicationReview rule) =>
        rule.Owner is Guid owner && DocumentReviewer(p, owner, "manage") && IsGuestOwner(p, owner) &&
        rule.Term == TermFor(p.Id, owner, "access-owner") && GuestLive(p, book) &&
        book.Owner == rule.Publisher && book.Term == rule.PublicTerm &&
        Control(p.Id) is { Stopped: false } control && control.Revision == rule.Control;

    void RetirePublicationReviews(Guid id, GuestBook book, bool live)
    {
        foreach (var language in PublicLanguages)
        {
            var rule = ReviewRule(id, language);
            if (rule.Owner == null || live && book.Owner == rule.Publisher && book.Term == rule.PublicTerm) continue;
            Save(ReviewRuleKey(id, language), new PublicationReview(checked(rule.Revision + 1)));
            Log(id, null, "locale.review.revoke", id, $"{language} v{rule.Revision}");
        }
    }

    public object ConfigurePublicationReview(Guid id, Human actor, string language, PublicationReviewEdit edit)
    {
        var path = LocalePath(id, language);
        var p = DocumentPublisher(id, actor);
        var book = ActiveGuestBook(id) ?? throw new Denied(409);
        var rule = ReviewRule(id, language);
        var batch = ReadGuest<LocaleQueue>(path);
        if (!edit.Confirmed || edit.Action is not ("enable" or "disable" or "apply")) throw new Denied(400);
        if (rule.Revision != edit.Revision || edit.Book != book.Revision ||
            edit.Version != (batch?.Version ?? Guid.Empty)) throw new Denied(409);
        if (edit.Action != "disable")
        {
            if (!IsGuestOwner(p, actor.Id)) throw new Denied(403);
            if (Control(id).Stopped || language != "en" || (edit.Action == "enable") == ReviewEnabled(p, book, rule) ||
                batch is { Rows.Length: > 0 } && !ActiveTranslation(p, batch)) throw new Denied(409);
        }
        else if (rule.Owner == null) throw new Denied(409);

        if (edit.Action != "apply")
        {
            rule = edit.Action == "enable"
                ? new(checked(rule.Revision + 1), actor.Id, TermFor(id, actor.Id, "access-owner"),
                      book.Owner, book.Term, Control(id).Revision)
                : new(checked(rule.Revision + 1));
            Save(ReviewRuleKey(id, language), rule);
            // A form opened before automatic approval was enabled promised a human review.
            if (batch != null)
            {
                batch = batch with { Version = Guid.NewGuid() };
                WriteGuest(path, batch);
            }
        }
        Log(id, actor.Id, "locale.review." + edit.Action, id, $"{language} v{rule.Revision} {edit.Version}");
        if (edit.Action != "disable" && batch != null)
            ReviewTranslations(p, book, language, batch, batch.Rows.Select(r => r.Key).ToHashSet());
        return LocaleSettings(id, actor, language);
    }

    static readonly Regex ReviewSyntax = new(
        @"^(?:[ \t]*(?:#{1,6} |[-*+] \[[ xX]\]|[-*+] |[0-9]+[.)] |[>]+|\||~~~))|[|]|\x60{3,}|~~|\*\*|__|\[[ xX]\]",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);
    static readonly Regex ReviewNumbers = new(
        @"[-+−]?\p{Nd}+(?:[.,:/-]\p{Nd}+)*%?",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);
    static readonly Regex ReviewControl = new(@"[\p{Cf}\p{Cc}-[\t\n\r]]",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);
    static readonly Regex ReviewContact = new(
        @"(?:\b(?:\d[ \-().]*){9,}\d\b|(?:^|\s)(?:www\.|[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|dev|io|jp)\b))",
        RegexOptions.CultureInvariant | RegexOptions.IgnoreCase | RegexOptions.NonBacktracking);

    static bool PublicReviewText(string[] parts, bool original)
    {
        try
        {
            foreach (var part in parts)
            {
                CheckGuestText(part);
                var value = part.Normalize(NormalizationForm.FormKC);
                if (TriagePrivate.IsMatch(value) || ActiveTranslationText.IsMatch(value) || ReviewContact.IsMatch(value) ||
                    ReviewControl.IsMatch(value) || TranslationIdentifier.IsMatch(value)) return false;
            }
            // The original has already been made public. Reviewing a translation never sends that text to a model.
            return !UntrustedText.UnsafeForPublication(string.Join("\n", parts), original);
        }
        catch (Denied e) when (e.Status == 422) { return false; }
        catch (ArgumentException) { return false; }
    }

    static bool PreservesStructure(string original, string translation)
    {
        var before = original.ReplaceLineEndings("\n").Split('\n');
        var after = translation.ReplaceLineEndings("\n").Split('\n');
        if (before.Length != after.Length) return false;
        string? fence = null;
        for (var n = 0; n < before.Length; n++)
        {
            var source = before[n];
            var result = after[n];
            if (string.IsNullOrWhiteSpace(source) != string.IsNullOrWhiteSpace(result)) return false;
            if (fence != null)
            {
                if (source != result) return false;
                var end = source.Trim();
                if (end.Length >= fence.Length && end.All(c => c == fence[0])) fence = null;
                continue;
            }
            var start = source.TrimStart();
            if (start.StartsWith("\x60\x60\x60", StringComparison.Ordinal) || start.StartsWith("~~~", StringComparison.Ordinal))
            {
                if (source != result) return false;
                fence = new string(start[0], start.TakeWhile(c => c == start[0]).Count());
                continue;
            }
            static IEnumerable<string> Markers(string line) => ReviewSyntax.Matches(line).Select(m => m.Value);
            static IEnumerable<string> Numbers(string line) =>
                ReviewNumbers.Matches(line.Normalize(NormalizationForm.FormKC)).Select(m => m.Value);
            if (!Markers(source).SequenceEqual(Markers(result)) || !Numbers(source).SequenceEqual(Numbers(result)) ||
                !TranslationLineLiterals(source, result)) return false;
        }
        return fence == null;
    }

    static string? ReviewProblem(LocaleRow row, LocaleSource? source)
    {
        if (row.AutoHold == "withdrawn") return "withdrawn";
        if (row.Status != "review" || row.Answer is not {} answer || source == null ||
            !MatchesTranslation(row, source) || !row.Local && row.Client == null) return "changed";
        if (!PublicReviewText(source.Parts, true)) return "source";
        if (!PublicReviewText(answer, false)) return "answer";
        var singleLineTitle = source.Revision == null && source.CommentAt == null;
        if (!TranslationShape(source.Parts, answer, singleLineTitle)) return "structure";
        for (int n = 0; n < answer.Length; n++)
            if (!PreservesStructure(source.Parts[n], answer[n])) return "structure";
        return null;
    }

    object ReviewOverview(Project p, Guid viewer, string language, GuestBook book, PublicationReview rule,
        Dictionary<string, string?> checks)
    {
        var recent = Load<ReviewSummaries>(ReviewRuleKey(p.Id, language) + "/history");
        return new {
            rule.Revision, enabled = ReviewEnabled(p, book, rule), registered = rule.Owner != null,
            canEnable = IsGuestOwner(p, viewer) && language == "en",
            eligible = checks.Count(kv => kv.Value == null), held = checks.Count(kv => kv.Value != null),
            history = recent?.Items ?? []
        };
    }

    void ReviewTranslations(Project p, GuestBook book, string language, LocaleQueue batch, HashSet<string> keys)
    {
        var id = p.Id;
        var rule = ReviewRule(id, language);
        if (!ReviewEnabled(p, book, rule) || !ActiveTranslation(p, batch)) return;
        var candidates = batch.Rows.Where(r => r.Status == "review" && keys.Contains(r.Key)).ToArray();
        if (candidates.Length == 0) return;
        var sources = LocaleSources(id, book);
        var problems = candidates.ToDictionary(r => r.Key, r => ReviewProblem(r, sources.GetValueOrDefault(r.Key)));
        var copies = CurrentCopies(book, Flow(id)) ?? [];
        if (!copies.TryGetValue(language, out var published)) copies[language] = published = [];
        foreach (var row in candidates.Where(r => problems[r.Key] == null))
            published[row.Key] = new(row.Stamp, row.Answer!, Reviewed: true);
        var next = book with { Locales = copies, Revision = checked(book.Revision + 1) };
        string? json = null;
        if (problems.Values.Any(reason => reason == null))
        {
            try
            {
                if (JsonSerializer.SerializeToUtf8Bytes(next).Length > GuestPartBytes * GuestPartLimit) throw new Denied(413);
                json = GuestJson(id, Flow(id), next);
            }
            catch (Denied e) when (e.Status == 413)
            {
                foreach (var key in problems.Keys.ToArray()) problems[key] ??= "capacity";
            }
        }
        if (!ReviewEnabled(p, book, rule) || !ActiveTranslation(p, batch)) return;
        var accepted = problems.Where(pair => pair.Value == null).Select(pair => pair.Key).ToHashSet();
        var retained = batch.Rows.Where(r => !accepted.Contains(r.Key)).Select(r =>
            problems.TryGetValue(r.Key, out var reason) ? r with { AutoHold = reason } : r).ToArray();
        WriteGuest(LocalePath(id, language), batch with { Version = Guid.NewGuid(), Rows = retained });
        if (accepted.Count > 0)
        {
            PreferManualTranslation(id, language, accepted.ToArray(), null);
            SaveBook(id, next, json!);
        }
        var historyPath = ReviewRuleKey(id, language) + "/history";
        var history = Load<ReviewSummaries>(historyPath)?.Items ?? [];
        var revision = accepted.Count == 0 ? book.Revision : next.Revision;
        var summary = new ReviewSummary(DateTimeOffset.UtcNow, accepted.Count, candidates.Length - accepted.Count,
            candidates.Count(r => r.Local), revision);
        Save(historyPath, new ReviewSummaries(history.TakeLast(19).Append(summary).ToArray()));
        foreach (var row in candidates)
        {
            var action = accepted.Contains(row.Key) ? "approve" : "hold";
            Log(id, null, "locale.review." + action, id,
                $"{language} {row.Key} {row.Id} {(row.Local ? "manual" : "translator")} rule={rule.Revision} book={revision} {problems[row.Key]}");
        }
    }
}
