from inspections_test import screen


def exercise_drill(call,key,owner,port):
    base="/"+call(owner,"","POST",dict(name="演習"))["id"]
    reader=key("drill_reader")
    rev=call(owner,base+"/members")["revision"]
    call(owner,base+"/members/drill_reader","PUT",dict(roles=["read"],sensitive=[],revision=rev),204)
    call(reader,base+"/accept?revision="+str(rev+1),"POST",expect=204)
    def issue():
        return base+"/issues/"+call(owner,base+"/issues","POST",dict(fields=dict(title="一覧の復旧")))["id"]
    path=issue()
    issue()
    url=path+"/drills"
    original=call(owner,path)
    receipt=call(owner,path+"/rechecks")
    notifications=call(owner,base+"/notifications")
    data=call(owner,url)
    def go(action="next",note="引き継ぎ",scenario=None,code=200,who=owner,stale=False):
        nonlocal data
        d=data["drill"]
        n=len(d["events"]) if d else 0
        result=call(who,url,"POST",dict(action=action,number=data["latest"],revision=n-int(stale),
                        note=note,scenario=scenario),code)
        if code==200:
            data=result
        return data["drill"]
    go("start",scenario="normal",code=403,who=reader)
    go("start",scenario="normal")
    go("approve",code=409)
    go("next",code=409,stale=True)
    assert go()["step"]=="impact"
    assert go(note="")["reason"]
    assert go("pause")["paused"]
    go(code=409)
    assert not go("resume")["paused"]
    for step in ("mitigate","cause","fix","verify","release"):
        assert go()["step"]==step
    assert go("hold","検証結果を確認する")["step"]=="release"
    go(code=409)
    assert go("approve","合成データに限り許可")["step"]=="confirm"
    assert go(note="")["step"]=="confirm"
    normal=go(note="手順の初めに対象件数を記載する")
    assert normal["step"]=="recovered" and not normal["lab"] and normal["improvement"]
    print("PASS S1 eight steps to user confirmation, no approval bypass or premature recovery")
    events=normal["events"]
    assert [r["at"] for r in events]==sorted(r["at"] for r in events)
    assert all(r["waitSeconds"]>=0 and r["role"] and r["evidence"] and r["actor"] for r in events)
    assert {r["role"] for r in events}>={"独立検証","開発","運用","保守","変更承認者","利用者"}
    print("PASS S2 roles, recorded waits, missing context, pause and resume, human decision history")
    for case in ("rejected","recurrence"):
        go("start",scenario=case)
        for _ in range(6):d=go()
        if case=="rejected":
            assert d["step"]=="fix" and not d["lab"]["verified"] and "不合格" in d["events"][-1]["evidence"]
            go("approve",code=409)
            go()
            assert go()["step"]=="release"
        go("approve")
        if case=="recurrence":
            assert go()["step"]=="rollback"
            go(code=409)
            assert go("rollback")["step"]=="confirm"
        assert go()["step"]=="recovered"
    print("PASS S3 verification failure, rework, approval hold, relapse, rollback and user recheck")
    screen(port,base,2,owner,"drill")
    go("start",scenario="normal")
    assert go("end","観測を改善")["lab"] is None
    assert call(owner,path)==original and call(owner,base+"/notifications")==notifications
    current=call(owner,path+"/rechecks")
    assert current["total"]==receipt["total"]==0
    go("start",scenario="normal")
    go("pause")
    def saved():
        assert call(reader,url)["drill"]["paused"]
        assert go("resume")["step"]=="detect"
        assert go("end","視点の見直し")["step"]=="ended"
        assert call(reader,url+"?number=1")["drill"]==normal
        assert all(call(owner,url+"?number="+str(i))["drill"]["lab"] is None for i in range(1,6))
        print("PASS S4 no real issue, notification or acceptance change, separate session cleanup after restart")
    return saved
