record DrillInput(int Number,int Revision,string Action,string? Note=null,string? Scenario=null);
record DrillEvent(DateTimeOffset At,int WaitSeconds,string Step,string Role,string Actor,string Action,string Note,string Evidence);
record DrillLab(bool[] Published,string Version="broken",string? Candidate=null,bool Verified=false,bool Injected=false);
record DrillSession(int Number,string Scenario,string Step,DrillLab? Lab,List<DrillEvent> Events,bool Paused=false,
                    string? Reason=null,string? Improvement=null);

sealed partial class Store
{
    static string DrillPath(Guid id,Guid issue)=>$"drills/{id}/{issue}";
    DrillSession DrillAt(string path,int n)=>Load<DrillSession>($"{path}/{n}")??throw new Denied(404);
    static string DrillRole(string step)=>step switch {
        "detect" or "mitigate" or "rollback"=>"運用",
        "impact" or "cause"=>"保守",
        "fix"=>"開発",
        "verify"=>"独立検証",
        "release"=>"変更承認者",
        "confirm"=>"利用者",
        _=>"演習責任者"
    };
    static int Displayed(DrillLab lab,string version)=>version switch {
        "broken"=>0,
        "partial"=>lab.Published.Length,
        _=>lab.Published.Count(v=>v)
    };

    public object DrillView(Guid id,Guid issue,Human user,int? number=null)
    {
        var p=Require(id,user.Id,"read");
        GetIssue(id,issue);
        var path=DrillPath(id,issue);
        int latest=Count(path);
        var drill=number!=null||latest>0?DrillAt(path,number??latest):null;
        return new {latest,drill,role=DrillRole(drill?.Step??""),write=p.Members[user.Id].Allows("write")};
    }

    public object RunDrill(Guid id,Guid issue,Human user,DrillInput input)
    {
        Require(id,user.Id,"write");
        GetIssue(id,issue);
        var path=DrillPath(id,issue);
        int latest=Count(path);
        if(input.Number!=latest)throw new Denied(409);
        var current=latest==0?null:DrillAt(path,latest);
        if((current?.Events.Count??0)!=input.Revision)throw new Denied(409);
        bool start=input.Action=="start";
        if(start && (current?.Lab!=null || input.Scenario is not ("normal" or "rejected" or "recurrence")))
            throw new Denied(409);
        if(!start && (current?.Lab==null||input.Scenario!=null))throw new Denied(409);
        var d=start?new DrillSession(latest+1,input.Scenario!,"detect",new([true,true,false]),[]):current!;
        var lab=d.Lab!;
        var note=input.Note?.Trim()??"";
        if(note.Length>200)throw new Denied(400);
        if((input.Action is "end" or "hold") && note.Length==0)throw new Denied(400);
        var at=DateTimeOffset.UtcNow;
        var step=d.Step;
        var elapsed=d.Events.Count==0?0:Math.Clamp((at-d.Events[^1].At).TotalSeconds,0,int.MaxValue);
        string evidence;
        if(start)evidence="合成投稿3件（公開2、下書き1）を準備。通知先は演習内の履歴のみ。";
        else if(input.Action=="end" && note.Length>0){
            d=d with {Step="ended",Lab=null,Paused=false,Improvement=note,Reason=null};
            evidence="未確認で終了。合成環境を破棄。";
        }else if(d.Events.Count>=80)throw new Denied(409);
        else if(!d.Paused && input.Action=="pause"){
            d=d with {Paused=true};
            evidence="演習を中断。現在の工程から再開可能。";
        }else if(d.Paused && input.Action=="resume"){
            d=d with {Paused=false};
            evidence="中断した工程から再開。";
        }else if(d.Paused)throw new Denied(409);
        else if(input.Action=="hold" && step=="release" && note.Length>0){
            evidence="模擬リリースの承認を保留。";
            d=d with {Reason=note};
        }else if(input.Action=="rollback" && lab.Version!="stable" && step is "confirm" or "rollback"){
            evidence="直前の安定版へ切り戻し。復旧は未確認。";
            d=d with {Step="confirm",Lab=lab with {Version="stable",Candidate=null,Verified=false},Reason=null};
        }else if(input.Action==(step=="release"?"approve":"next") && step!="rollback"){
            if(note.Length==0 && step is "impact" or "release" or "confirm"){
                evidence="判断と引き継ぎ内容が不足。入力してから再開してください。";
                d=d with {Reason=evidence};
            }else{
                d=d with {Reason=null};
                switch(step){
                    case "detect":
                        evidence=$"監視で公開一覧が{Displayed(lab,lab.Version)}件。期待2件。演習内で運用担当に通知。";
                        d=d with {Step="impact"};
                        break;
                    case "impact":
                        evidence="公開投稿2件が見えない。下書きは非公開のまま。";
                        d=d with {Step="mitigate"};
                        break;
                    case "mitigate":
                        lab=lab with {Version="cached"};
                        evidence=$"直前のキャッシュで暫定表示{Displayed(lab,lab.Version)}件。恒久復旧は未確認。";
                        d=d with {Step="cause",Lab=lab};
                        break;
                    case "cause":
                        evidence="検索条件の誤りで公開投稿を全件除外。キャッシュを外すと0件。";
                        d=d with {Step="fix"};
                        break;
                    case "fix":
                        var candidate=d.Scenario=="rejected"&&!lab.Injected?"partial":"fixed";
                        evidence=candidate=="partial"?"候補Aで抽出条件を解除。":"候補Bで公開済みだけを抽出。";
                        d=d with {Step="verify",Lab=lab with {Candidate=candidate,Verified=false}};
                        break;
                    case "verify":
                        int actual=Displayed(lab,lab.Candidate!);
                        bool passed=actual==2;
                        evidence=$"候補を別に検査。公開一覧は期待2件、実測{actual}件。"+(passed?"合格。":"下書き混入で不合格。");
                        d=d with {Step=passed?"release":"fix",Reason=passed?null:"公開条件を修正し再検証してください。",
                            Lab=lab with {Verified=passed,Injected=!passed||lab.Injected}};
                        break;
                    case "release" when lab.Verified && lab.Candidate=="fixed":
                        evidence="人の判断を記録し、合成環境だけに候補Bを適用。利用者確認待ち。";
                        d=d with {Step="confirm",Lab=lab with {Version=lab.Candidate}};
                        break;
                    case "confirm":
                        bool relapse=d.Scenario=="recurrence" && lab.Version=="fixed" && !lab.Injected;
                        int visible=Displayed(lab,relapse?"broken":lab.Version);
                        if(visible!=2){
                            evidence=$"再発。利用者の公開一覧は{visible}件。切り戻しが必要。";
                            d=d with {Step="rollback",Reason=evidence,Lab=lab with {Version="broken",Injected=true}};
                        }else{
                            evidence="利用者の一覧で公開2件、下書き非表示を確認。合成環境を破棄。";
                            d=d with {Step="recovered",Lab=null,Improvement=note};
                        }
                        break;
                    default:throw new Denied(409);
                }
            }
        }else throw new Denied(409);
        d.Events.Add(new(at,(int)elapsed,step,DrillRole(step),user.Name,input.Action,note,evidence));
        Save($"{path}/{d.Number}",d);
        if(start)Save(path,new IssueCount(d.Number));
        return DrillView(id,issue,user);
    }
}
