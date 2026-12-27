using Demiglace.Cloud;

static class TrialChecks
{
    public static void Run(Action<bool,string> check)
    {
        var now = new DateTimeOffset(2026,12,10,0,0,0,TimeSpan.Zero);
        var budget = new Budget(TrialPolicy.Month(now),2000,400,100,0);
        foreach (var provider in new[] { Provider.Aws, Provider.Azure, Provider.Google })
        {
            var scope = new Scope(provider,"demiglace-trial","overseas-test","zone");
            var key = new Attempt(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),scope);
            var plan = new Plan(key,"sku",Purchase.OnDemand,"image","recipe","app","pdb","policy",
                "quote",now.AddMinutes(10),now.AddMinutes(30));
            var request = new TrialRequest(plan,Payload.SyntheticFixture|Payload.Binary|Payload.Symbols,
                Payload.TargetVideo|Payload.SanitizedLog,500m,"verified-test-account");
            var approved = new Approval(request,"test-admin","project-owner","os-review",request.AccountId,
                "region-review",now,now.AddHours(1));
            void Expect(Block reason,TrialRequest input,Budget? funds,Approval? approval) =>
                check(TrialPolicy.Check(input,approval,funds,now)==reason,$"{provider}: {reason}");
            void Changed(TrialRequest input,Block reason) =>
                Expect(reason,input,budget,approved with { Request=input });
            var quote = new Estimate("quote",scope,"sku","image",Purchase.OnDemand,now,plan.QuoteExpires,
                "JPY-test",50,600,60,60,true,0,0,0,0,0,0);
            var eligible = new Eligibility(true,true,true,true,true,false,false,false);
            void Preflight(Estimate q, Eligibility e, Block expected) =>
                check(TrialPolicy.Preflight(request,approved,budget,new(q,e),now,"JPY-test",true)==expected,
                    $"preflight {provider} {expected}");
            Preflight(quote,eligible,Block.None);
            Preflight(quote with { Storage=0.01m },eligible,Block.Quote);
            Preflight(quote with { Scope=scope with { Region="other" } },eligible,Block.Quote);
            Preflight(quote with { AsOf=now.AddMinutes(-6) },eligible,Block.Quote);
            Preflight(quote,eligible with { Capacity=false },Block.Quote);
            Preflight(quote,eligible with { Allowed=false },Block.Quote);
            var late = new DateTimeOffset(2026,12,31,14,55,0,TimeSpan.Zero);
            var crossing = request with { Plan=plan with { Deadline=late.AddMinutes(30), QuoteExpires=late.AddMinutes(10) } };
            check(TrialPolicy.Check(crossing,approved with { Request=crossing,ValidUntil=late.AddHours(1) },
                budget,late)==Block.Deadline,"cross-month trial");
            Expect(Block.None,request,budget,approved);
            Expect(Block.NotApproved,request,budget,null);
            Expect(Block.NotApproved,request,budget,approved with { ValidUntil=now });
            Expect(Block.NotApproved,request with { Plan=plan with { ImageId="other" } },budget,approved);
            Expect(Block.Cleanup,request,budget,approved with { CleanupOwnerRef="" });
            Expect(Block.License,request,budget,approved with { WindowsLicenseRef="" });
            Expect(Block.ScopeMismatch,request,budget,approved with { RegionClearanceRef="" });
            Expect(Block.ScopeMismatch,request,budget,approved with { AccountId="other" });
            Changed(request with { Plan=plan with { Key=key with { Scope=scope with { AccountRef="default" } } } },Block.ScopeMismatch);
            Changed(request with { Plan=plan with { Purchase=Purchase.Spot } },Block.ScopeMismatch);
            Changed(request with { Retry=1 },Block.ScopeMismatch);
            Changed(request with { Plan=plan with { Deadline=now.AddMinutes(30).AddTicks(1) } },Block.Deadline);
            Changed(request with { Plan=plan with { QuoteExpires=now } },Block.Quote);
            Changed(request with { Plan=plan with { Sku="" } },Block.InvalidPlan);
            Changed(request with { Upload=request.Upload|Payload.Source },Block.Transfer);
            Changed(request with { Upload=request.Upload|Payload.TargetImage },Block.Transfer);
            Changed(request with { Return=Payload.Audio },Block.Transfer);
            Changed(request with { ReserveYen=500.01m },Block.TrialCap);
            Changed(request with { ReserveYen=0 },Block.TrialCap);
            Expect(Block.BudgetUnknown,request,null,approved);
            Expect(Block.BudgetUnknown,request,budget with { PendingYen=-1 },approved);
            Expect(Block.BudgetUnknown,request,budget with { Month=budget.Month.AddMonths(-1) },approved);
            Expect(Block.MonthlyCap,request,budget with { PendingYen=400.01m },approved);
            Expect(Block.MonthlyCap,request,budget with { ReservedYen=decimal.MaxValue },approved);
            Expect(Block.Busy,request,budget with { Active=1 },approved);
            Expect(Block.Cleanup,request,budget with { UnresolvedResources=true },approved);
        }

        var rollover = new DateTimeOffset(2026,12,31,15,0,0,TimeSpan.Zero);
        check(TrialPolicy.Month(rollover.AddTicks(-1))==new DateOnly(2026,12,1) &&
              TrialPolicy.Month(rollover)==new DateOnly(2027,1,1),"JST rollover");
        var fit = new Eligibility(true,true,true,true,true,false,false,false);
        Candidate Offer(string id,Provider provider,decimal rate,int seconds) =>
            new(new Estimate(id,new(provider,"demiglace-trial","mock","zone"),"sku","windows",Purchase.OnDemand,
                now,now.AddMinutes(10),"JPY-test",rate,seconds,60,60,true,0,0,0,0,0,1),fit);
        var x = Offer("X",Provider.Aws,2,600);
        var y = Offer("Y",Provider.Azure,3,300);
        var z = Offer("Z",Provider.Google,1,60) with { Fit=fit with { Gpu=false } };
        Comparison Compare(params Candidate[] rows) =>
            Prices.Compare(rows,now,"JPY-test",now.AddMinutes(30),true);
        void Scenario(string label, Candidate[] rows, string? winner, decimal? yen)
        {
            var result = Compare(rows);
            check(result.Best?.Price.Id==winner && result.Best?.Total==yen,label);
            Console.WriteLine($"{label}: {string.Join(", ",result.Rows.Select(r =>
                r.Price.Id+"="+(r.Excluded ?? r.Total+" JPY")))} -> {result.Best?.Price.Id ?? "hold"}");
        }
        Scenario("A08 base",[x,y,z],"Y",15);
        Scenario("A08 extra",[x,y with { Price=y.Price with { Storage=8 } },z],"X",20);
        Scenario("A08 expired",new[] {x,y,z}.Select(c => c with { Price=c.Price with { Expires=now } }).ToArray(),null,null);
        check(Compare(z).Rows.Single().Excluded=="gpu","gpu");
        check(Compare(x,y with { Price=y.Price with { YenPerMinute=null } }) is
            { Incomplete:true, Best.Price.Id:"X" },"partial");
        check(Compare(x with { Price=x.Price with { Seconds=61,Windows=5 } }).Best?.Total==4,"billing step");
        check(Compare(x with { Price=x.Price with { Seconds=1,MinimumSeconds=120 } }).Best?.Total==4,"minimum");
        check(Compare(x with { Price=x.Price with { WindowsIncluded=false,Windows=5 } }).Best?.Total==25,"windows");
        check(Compare(x with { Price=x.Price with { WindowsIncluded=false,Windows=null } }).Best==null,"unknown OS");
        check(Compare(x with { Price=x.Price with { Basis="other" } }).Best==null,"basis");
        foreach(var approved in new[]{false,true})
        foreach(var safe in new[]{false,true})
        {
            var spot=x with { Price=x.Price with { Purchase=Purchase.Spot },
                Fit=fit with { SpotApproved=approved,SafeRepeat=safe } };
            var price=Compare(spot);
            check(approved && safe ? price.Best?.Total==20 : price.Best==null &&
                price.Rows.Single().Excluded=="purchase",$"spot approved={approved} safe={safe}");
        }
        check(Compare(x with { Fit=fit with { LocalOnly=true } }).Best==null,"local only");
        check(Compare(x with { Fit=fit with { Capacity=false } }).Best==null,"capacity");
        check(Compare(x with { Price=x.Price with { Seconds=1801 } }).Best==null,"deadline");
        check(Compare(x,y with { Price=y.Price with { Storage=5 } }).Best?.Price.Id=="Y","faster");
        check(Compare(x,x with { Price=x.Price with { Id="ZZ",Priority=0 } }).Best?.Price.Id=="ZZ","priority");
    }
}
