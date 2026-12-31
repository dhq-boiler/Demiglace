using System.Text.Json;

record FixtureTrace(int Line,string[] Frames,bool EmptyTitle,
    [property:System.Text.Json.Serialization.JsonIgnore(Condition=System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    string? SymbolDigest=null);
static class SaveFixture
{
    public static readonly Recipe Kit=new(
        new Conditions("ce758d5e54cfe2da31e2fe69c5819e161ed8369f0a68a0df0d9f1f71b532b6b7","Release",
            "e1c317586b073c0b6169fa1571dfe3920e0bfb7cf7630ba5727ddc3cdfebbd96","Windows","ja-JP",
            96,"none",".NET 10 DesktopHelper WGC","none","Windows x64","Fixture.exe","Demiglace  /  Replay",true),
        "ResetFixture / Original","Windows Kit",180,1,0,
        [new("invoke","automationId","SaveFixture","enabled",30,"保存完了  ·  無題","保存失敗  ·  Draft title is empty.",false)],
        SafeRepeat:true);
    public static Recipe KitFor(string variant)=>variant switch {
        "Original"=>Kit,
        "Fixed" or "Exit"=>Kit with {Restore="ResetFixture / "+variant,SafeRepeat=variant!="Exit"},
        "OriginalLayout" or "FixedLayout"=>Kit with {
            Restore=variant=="OriginalLayout"?Kit.Restore:"ResetFixture / Fixed",
            Environment=Kit.Environment with { BuildHash=GuestBuild,FixtureHash=GuestPackage,
                Process="dotnet.exe",Window="WPF 画面外描画",Tools=LayoutTools }
        },
        "OriginalTrace" or "FixedTrace"=>Kit with {
            Restore=variant=="OriginalTrace"?Kit.Restore:"ResetFixture / Fixed",
            Environment=Kit.Environment with { BuildHash=GuestBuild,FixtureHash=GuestPackage,
                Tools=".NET 10 DesktopHelper WGC / Portable PDB" }
        },
        _=>throw new Denied(400)
    };
    public static string? KitVariant(Recipe recipe)
    {
        if(recipe.Capabilities!=Kit.Capabilities) return null;
        var variant=recipe.Restore switch {
            "ResetFixture / Original"=>"Original","ResetFixture / Fixed"=>"Fixed","ResetFixture / Exit"=>"Exit",_=>null
        };
        if(recipe.Environment.BuildHash==GuestBuild)
            variant=variant is "Original" or "Fixed"?variant+(IsLayout(recipe)?"Layout":"Trace"):null;
        return variant!=null && JsonSerializer.Serialize(recipe)==JsonSerializer.Serialize(KitFor(variant))?variant:null;
    }
    public static bool SupportsDiagnostics(Dispatch request)=>
        request.WindowsKit && request.SupportsVariants && request.KitSymbols==GuestSymbols;
    public const string LayoutImage="fceb7302ef10f1406cbecb52c8de29ccf522098c0247e0f71ffd13676e251032";
    const string LayoutTools=".NET 10 WPF Offscreen / Portable PDB";
    public static bool IsLayout(Recipe recipe)=>recipe.Capabilities==Kit.Capabilities && recipe.Environment.Tools==LayoutTools;
    public static readonly Dispatch LayoutRegistration=new("registerLayout",Guid.Empty,WindowsKit:true,
        SupportsVariants:true,KitSymbols:GuestSymbols,LayoutImage:LayoutImage);
    public static bool CanClaimKit(Recipe recipe,Dispatch request)=>KitVariant(recipe) switch {
        "OriginalLayout" or "FixedLayout"=>SupportsDiagnostics(request) && request.LayoutImage==LayoutImage,
        _ when request.LayoutImage!=null=>false,
        "Original"=>true,
        "Fixed" or "Exit"=>request.SupportsVariants,
        "OriginalTrace" or "FixedTrace"=>SupportsDiagnostics(request),
        _=>false
    };
    public static readonly Recipe Template=new(
        new Conditions("cf0db4ff4db9d9c057f35d92754c98f4594c0ece91bad1f6f9b1a402a85b8296","Debug",
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","Windows","ja-JP",
            96,"none","VS 2026 Community / .NET 10","none","VS Exp","Fixture.exe","Demiglace · 保存テスト",true),
        "空のタイトルで新規起動","vs-mcp",180,1,0,
        [new("invoke","automationId","SaveFixture","enabled",30,"saved","System.InvalidOperationException",false)]);
    public const string Fixed="f4885cd9d113c9c9079b2f0c4b412f5bd21ac906db6fa7e8f1b651d22865f98a";
    public const string Recurrence="8e83de89246b8e89c5c31ecf4c1ff58fdfb5e988d24893f80721539e7be38450";
    public static bool Matches(Recipe recipe,bool variants=true)
    {
        var env=recipe.Environment;
        if(env.BuildHash!=Template.Environment.BuildHash && !(variants && env.BuildHash is Fixed or Recurrence))
            return false;
        var standard=recipe with {SafeRepeat=false,Environment=env with {Recording=true,BuildHash=Template.Environment.BuildHash}};
        return JsonSerializer.Serialize(standard)==JsonSerializer.Serialize(Template);
    }
    public static bool SupportsAgent(Recipe recipe)=>Matches(recipe,false);
    const string GuestBuild="7d5a210e34d40b948ee30e0921bf41e0761dafef0795b89bbc8a095e261b59a1";
    const string GuestPackage="26a9db94d07d8fbff6eacaaa3257bf88f1ce61bdf6a70f4bdca912d85b86eb2b";
    const string GuestSymbols="ef28b38450b9920ae787adeef03096665e8f35820397578053f541ebbffdbf03";
    static void ValidateGuest(Dispatch input,Recipe recipe)
    {
        if(recipe.Environment.BuildHash!=GuestBuild)
        {
            if(input.Trace?.SymbolDigest!=null) throw new Denied(400);
            return;
        }
        if(recipe.Environment.FixtureHash!=GuestPackage || input.Trial?.Observations is not [{Evidence:null} step])
            throw new Denied(400);
        if(recipe.Restore=="ResetFixture / Fixed" && input.Trace==null && step.Actual==Kit.Steps[0].Expected) return;
        if(recipe.Restore!="ResetFixture / Original" || step.Actual!=Kit.Steps[0].Symptom ||
            input.Trace is not {Line:4,EmptyTitle:true,Frames:["Original.Draft.Save"],SymbolDigest:GuestSymbols})
            throw new Denied(400);
    }
    public static void Validate(Dispatch input,Recipe recipe,bool device=true)
    {
        if(input.Action!="diagnosed") return;
        ValidateGuest(input,recipe);
        if(!device || recipe.Environment.BuildHash==GuestBuild) return;
        if(KitVariant(recipe) is string variant)
        {
            var step=Kit.Steps[0];
            if(variant=="Exit" || input.Trace!=null || input.Trial?.Observations is not [{Evidence:null} observed] ||
                observed.Actual!=(variant=="Fixed"?step.Expected:step.Symptom))
                throw new Denied(400);
            return;
        }
        if(recipe.Environment.BuildHash==Fixed)
        {
            if(input.Trace!=null || input.Trial?.Observations is not [{Evidence:null,Actual:"saved"}])
                throw new Denied(400);
            return;
        }
        if(input.Trace is not {Line:28,EmptyTitle:true,Frames.Length:>0 and <=3} t ||
            t.Frames[0]!="Demiglace.Fixture.Program.SaveDraft" ||
            t.Frames.Any(f=>f is not ("Demiglace.Fixture.Program.SaveDraft" or
                "Demiglace.Fixture.Program.Main.AnonymousMethod__0_0" or "Demiglace.Fixture.Program.Main")) ||
            input.Trial?.Observations is not [{Evidence:null,Actual:"System.InvalidOperationException"}])
            throw new Denied(400);
    }
}
