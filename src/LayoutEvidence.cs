record LayoutEvidence(Guid Attempt,string Variant,string Image,string Sha256,int StepMs,int DurationMs);

sealed partial class Store
{
    static string LayoutKey(Guid run)=>"layout/"+run;

    void BindLayout(ReplayRun run,Recipe recipe,Dispatch input,Assessment assessment)
    {
        if(!SaveFixture.IsLayout(recipe))
        {
            if(input.Layout!=null) throw new Denied(400);
            return;
        }
        var proof=input.Layout;
        var variant=SaveFixture.KitVariant(recipe);
        if(run.DeviceId==null || variant is not ("OriginalLayout" or "FixedLayout") ||
            assessment.Verdict=="inconclusive" || proof==null || proof.Attempt!=run.Id ||
            proof.Variant+"Layout"!=variant || proof.Image!=SaveFixture.LayoutImage ||
            proof.Sha256 is not {Length:64} || proof.Sha256.Any(c=>!char.IsAsciiHexDigitLower(c)) ||
            proof.StepMs is <280 or >=10000 || proof.StepMs%40!=0 ||
            proof.DurationMs is <1000 or >11000 || proof.DurationMs%40!=0)
            throw new Denied(400);
        // The encoder rounds both endpoints down to 40 ms ticks, then holds the last frame for one second.
        var step=input.Trial!.Observations[0];
        var elapsed=(step.End-step.Start).TotalMilliseconds;
        if(elapsed<=0 || Math.Abs(proof.DurationMs-1000-proof.StepMs-elapsed)>=40)
            throw new Denied(400);
        Save(LayoutKey(run.Id),proof);
    }

    void VerifyLayoutMovie(Guid run,MovieInput movie)
    {
        if(movie.Data==null) return;
        var proof=Load<LayoutEvidence>(LayoutKey(run));
        if(proof==null || proof.Attempt!=run || movie.Reason!=null ||
            movie.StepMs!=proof.StepMs || movie.DurationMs!=proof.DurationMs ||
            Hash(movie.Data).ToLowerInvariant()!=proof.Sha256) throw new Denied(409);
    }
}
