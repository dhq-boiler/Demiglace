from inspections_test import screen


def exercise_effort(call,key,owner,port):
    project,other=["/"+call(owner,"","POST",dict(name=n))["id"] for n in ("作業時間","別の実績")]
    member=key("time_writer")
    rev=call(owner,project+"/members")["revision"]
    call(owner,project+"/members/time_writer","PUT",dict(roles=["write"],sensitive=[],revision=rev),204)
    call(member,project+"/accept?revision="+str(rev+1),"POST",expect=204)
    def create(p=project,kind="bug"):
        item=call(owner,p+"/issues","POST",dict(fields=dict(title="合成実績",type=kind,estimateHours=3)))
        return p+"/issues/"+item["id"]+"/effort"
    a,b,c,d,x=create(),create(),create(),create(kind="feature"),create(other)
    def log(phase,start,length,url=a,who=owner,**extras):
        payload=dict(number=0,revision=0,phase=phase,start="2025-02-01T"+start+":00Z",minutes=length,reason="合成の理由",events=[])
        return call(who,url,"POST",dict(payload,**extras))
    one=log("research","09:00",20)["mine"][0]
    updated=dict(one,minutes=30,improve="準備を自動化",next="検索改善",events=["returned","recurrence","falsePass"])
    assert call(owner,a,"POST",updated)["mine"][0]["revision"]==2
    call(owner,a,"POST",updated,409)
    call(member,a,"POST",updated,404)
    call(owner,b,"POST",updated,404)
    call(owner,a,"POST",dict(updated,minutes=-1),400)
    log("review","09:15",30)
    log("setup","09:30",0)
    log("rework","09:35",5,events=["returned"])
    log("handover","09:40",5)
    log("ai","09:10",50)
    now=log("waiting","09:25",45)
    assert now["totals"]==dict(human=45,ai=50,waiting=45,elapsed=70)
    assert call(owner,a.removesuffix("/effort"))["item"]["revision"]==1
    print("PASS H1 manual stages, reason, edits, conflict and actor isolation, estimate unchanged")
    assert call(owner,b)["totals"]==dict(human=None,ai=None,waiting=None,elapsed=None)
    log("research","09:00",0,b)
    log("research","09:00",20,d)
    log("research","09:00",120,x)
    assert call(owner,b)["totals"]["human"]==0
    assert log("research","09:10",10,a,member)["totals"]["human"]==55
    print("PASS H2 distinct human AI and waiting, overlap, multiple actors, zero and missing")
    view=call(owner,a+"?type=bug")["report"]
    phase=view["phases"][0]
    assert phase==dict(phase="research",median=20,samples=2,missing=1),phase
    assert (view["issues"],view["missing"],view["returned"],view["recurrence"],view["falsePass"])==(3,1,1,1,1)
    narrow=call(owner,a+"?from=2025-02-01T09:15:00Z&until=2025-02-01T09:30:00Z&type=bug")
    assert narrow["totals"]==dict(human=20,ai=15,waiting=5,elapsed=15)
    assert narrow["report"]["phases"][1]["median"] is None
    assert narrow["report"]["missing"]==2
    assert call(member,a)["report"] is None
    call(member,a+"?type=bug",expect=403)
    call(member,x,expect=404)
    print("PASS H3 type and period bounds, median, missing count and 3 outcome counts, restricted summary")
    screen(port,project,1,owner,"effort")
    def saved():
        saved=call(owner,a)
        assert saved["mine"][0]["improve"]=="準備を自動化" and saved["mine"][0]["next"]=="検索改善"
        assert saved["report"]["issues"]==4 and "actor" not in str(saved["report"])
        print("PASS H4 improvement and next work persisted, no person ranking or foreign rows")
    return saved
