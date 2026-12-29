record DelegationRule(string Operation,string Environment,string Mode);
record DelegationPolicy(int Revision,DelegationRule[] Rules);
record PolicyEdit(int ProjectRevision,int LocalRevision,int Revision,bool Project,DelegationRule Rule);
record PolicyStamp(int Project,int Local,int Membership,int Directory,int Control,int Limit);
record WorkConsent(Guid Order,int Version,int Revision,PolicyStamp Stamp,bool Allow,string Reason);
record DelegationDecision(DateTimeOffset At,Guid Actor,string Action,string Reason,int Revision,Guid? Order);
record DelegationHistory(List<DelegationDecision> Items);

sealed partial class Store
{
    static readonly (string Operation,string Environment,string Label)[] Operations=[
        ("implement","sandbox","隔離環境での実装"),
        ("retry","sandbox","隔離環境での再試行"),
        ("submit","vault","自己テスト付きの成果物提出"),
        ("dispatch","sandbox","担当AIの自動着手"),
        ("verify","sandbox","Git手順による隔離試験"),
        ("release","production","本番への公開"),
        ("purchase","billing","追加課金")
    ];
    static readonly string[] Modes=["auto","ask","deny"];
    static string PolicyPath(Guid project,Guid? issue)=>$"delegation-policy/{project}/{issue?.ToString()??"defaults"}";
    DelegationPolicy Policy(Guid project,Guid? issue)=>Load<DelegationPolicy>(PolicyPath(project,issue))??new(0,[]);
    static int Restriction(DelegationPolicy policy,string op)=>Array.IndexOf(Modes,
        policy.Rules.SingleOrDefault(r=>r.Operation==op)?.Mode??"auto");
    static int Decision(DelegationPolicy project,DelegationPolicy local,string op)=>
        op is "release" or "purchase"?2:Math.Max(Restriction(project,op),Restriction(local,op));
    PolicyStamp CurrentStamp(Project p,Guid issue)=>new(Policy(p.Id,null).Revision,Policy(p.Id,issue).Revision,
        p.Revision,Agents(p.Id).Revision,Control(p.Id).Revision,Limits(p.Id).Revision);
    DelegationHistory Decisions(Guid project,Guid? issue)=>Load<DelegationHistory>(PolicyPath(project,issue)+"/history")??new([]);
    void Remember(Guid project,Guid? issue,Guid actor,string action,string reason,int revision,Guid? order=null)
    {
        var h=Decisions(project,issue);
        h.Items.Add(new(DateTimeOffset.UtcNow,actor,action,reason,revision,order));
        if(h.Items.Count>100)h.Items.RemoveAt(0);
        Save(PolicyPath(project,issue)+"/history",h);
        Log(project,actor,"delegation."+action,issue??project,$"v{revision} {order}");
    }

    static int OrderRestriction(DelegationPolicy defaults,DelegationPolicy local,WorkOrder w)=>
        new[]{"implement","submit",w.Attempts>0?"retry":"implement"}.Max(op=>Decision(defaults,local,op));
    static string ConsentKey(WorkOrder w)=>OrderPath(w.Project,w.Id)+"/consent";
    bool Consented(Project p,WorkOrder w)=>Load<WorkConsent>(ConsentKey(w)) is {Allow:true} consent &&
        consent.Version==w.Version && consent.Revision==w.Revision && consent.Stamp==CurrentStamp(p,w.Issue);

    public object DelegationView(Guid id,Guid issue,Human user)
    {
        var p=Require(id,user.Id,"read");
        var item=GetIssue(id,issue);
        var global=Policy(id,null);
        var local=Policy(id,issue);
        var stamp=CurrentStamp(p,issue);
        var stopped=Control(id).Stopped;
        bool manage=p.Members[user.Id].Allows("manage");
        var roles=Governance(id,issue);
        bool ready=false;
        if(roles!=null && !stopped)
        {
            try{
                ResolveRoles(p,issue,new(item.Revision,roles.Builder.Session,roles.Supervisor.Session,roles.Judge.Session));
                ready=true;
            }catch(Denied){}
        }
        var rules=Operations.Select(x=>{
            var op=x.Operation;
            int a=Restriction(global,op), b=Restriction(local,op), mode=Decision(global,local,op);
            bool locked=op is "release" or "purchase";
            var reason=stopped?"緊急停止中":locked?"委託対象外。別途人の判断が必要":
                op is "implement" or "submit" or "retry" && !ready?"有効な三権の割り当てが必要":
                b>a?"課題で制限":a>0?"プロジェクトで制限":"既存の権限・承認・上限が前提";
            return new {x.Operation,x.Environment,x.Label,locked,project=Modes[a],local=Modes[b],
                mode=Modes[mode],reason};
        }).ToArray();
        var w=manage?LatestOrder(id,issue):null;
        bool pending=ready && w is {State:"waiting"} && w.Revision==item.Revision &&
            item.State=="working" && InvalidWork(p,w)==null && OrderRestriction(global,local,w)==1 && !Consented(p,w);
        return new {stamp,item.Revision,manage,stopped,rules,pending,
            responsible=roles==null?null:p.Members.GetValueOrDefault(roles.Supervisor.Owner)?.Caption(),
            mayApprove=pending && p.Members[user.Id].Allows("approve"),order=w?.View(),
            history=manage?Decisions(id,null).Items.Concat(Decisions(id,issue).Items).OrderBy(x=>x.At)
                .Select(x=>new {x.At,x.Action,x.Reason,x.Revision,x.Order,by=p.Members.GetValueOrDefault(x.Actor)?.Caption()}).ToArray():null};
    }

    public object ChangeDelegation(Guid id,Guid issue,Human actor,PolicyEdit edit)
    {
        Require(id,actor.Id,"manage");
        var item=GetIssue(id,issue);
        var a=Policy(id,null);
        var b=Policy(id,issue);
        if(item.Revision!=edit.Revision || a.Revision!=edit.ProjectRevision || b.Revision!=edit.LocalRevision)
            throw new Denied(409);
        var r=edit.Rule;
        if(r==null || !Modes.Contains(r.Mode) || r.Operation is "purchase" or "release" ||
            !Operations.Any(x=>x.Operation==r.Operation && x.Environment==r.Environment))throw new Denied(400);
        if(!edit.Project && Array.IndexOf(Modes,r.Mode)<Restriction(a,r.Operation))throw new Denied(403);
        var current=edit.Project?a:b;
        if(current.Rules.Contains(r))throw new Denied(409);
        Guid? target=edit.Project?null:issue;
        var next=new DelegationPolicy(checked(current.Revision+1),
            [..current.Rules.Where(x=>x.Operation!=r.Operation),r]);
        Save(PolicyPath(id,target),next);
        Remember(id,target,actor.Id,edit.Project?"project":"issue",$"{r.Operation} / {r.Environment} / {r.Mode}",next.Revision);
        return DelegationView(id,issue,actor);
    }

    public object DecideWork(Guid id,Guid issue,Human actor,WorkConsent input)
    {
        var p=Require(id,actor.Id,"manage");
        Require(id,actor.Id,"approve");
        var item=GetIssue(id,issue);
        if(!Filled(input.Reason,500))throw new Denied(400);
        if(Control(id).Stopped || item.Revision!=input.Revision || item.State!="working" ||
            LatestOrder(id,issue) is not {State:"waiting"} w || w.Id!=input.Order || w.Version!=input.Version ||
            w.Revision!=input.Revision || InvalidWork(p,w)!=null || input.Stamp!=CurrentStamp(p,issue) ||
            OrderRestriction(Policy(id,null),Policy(id,issue),w)!=1 || Consented(p,w))throw new Denied(409);
        if(input.Allow)Save(ConsentKey(w),input);
        else CancelWork(w,actor.Id,input.Reason);
        Remember(id,issue,actor.Id,input.Allow?"approve":"reject",input.Reason,w.Revision,w.Id);
        return DelegationView(id,issue,actor);
    }

    object? CheckClaim(Project p,WorkOrder w,Guid actor)
    {
        var mode=OrderRestriction(Policy(p.Id,null),Policy(p.Id,w.Issue),w);
        if(mode==2 || (mode==1 && !Consented(p,w))){
            Remember(p.Id,w.Issue,actor,mode==2?"deny":"hold",mode==2?"委任範囲外":"今回の試行に承認が必要",w.Revision,w.Id);
            return new WorkRefusal(w.Id,mode==2?403:409);
        }
        Remember(p.Id,w.Issue,actor,mode==1?"resume":"allow",$"試行 {w.Attempts+1}",w.Revision,w.Id);
        return null;
    }
}
