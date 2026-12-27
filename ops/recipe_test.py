import time
import uuid
from queue_test import exercise_queue
from device_test import exercise_devices

def exercise_recipes(compose,call, owner, guest, a, b):
    root = a+"/issues"
    assignee=next(m["id"] for m in call(owner,root)["candidates"] if m["name"]=="guest")
    issue = call(owner,root,"POST",dict(fields=dict(title="手順の試験",assignee=assignee)))
    path = root+"/"+issue["id"]
    evidence = call(owner,path+"/attachments","POST",dict(name="test.txt",kind="normal",data="YWJj"))["id"]
    base = path+"/recipes"
    env = dict(buildHash="a"*40,configuration="Debug x64",fixtureHash="b"*64,
               os="Windows 11",language="ja-JP",dpi=96,devices="none",tools=".NET 10.0",
               ai="none",machine="sandbox",process="Kudaki.exe",window="test",recording=True)
    first = dict(action="open_fixture",selector="name",target="文書",ready="準備完了",
                 expected="表示",timeoutSeconds=10,evidenceRequired=False)
    second = dict(first,action="reject_preview",selector="automationId",target="Reject",
                  expected="一致",symptom="差分あり",evidenceRequired=True)
    recipe = dict(environment=env,restore="fixture-v1",capabilities="interactive-desktop",
                  timeoutSeconds=60,minTrials=3,maxReproductions=0,steps=[first,second])
    def draft(data, gen=0, expect=200):
        return call(owner,base+"/draft","PUT",dict(generation=gen,recipe=data),expect)
    draft(dict(recipe,secretRef="raw-value"),expect=400)
    draft(dict(recipe,environment=dict(env,buildHash="main")),expect=400)
    draft(dict(recipe,steps=[dict(second,symptom="一致")]),expect=400)
    draft(dict(recipe,steps=[dict(second,selector="xy")]),expect=400)
    draft(dict(recipe,steps=[dict(second,action="shell")]),expect=400)
    call(guest,base+"/draft","PUT",dict(generation=0,recipe=recipe),403)
    assert draft(recipe)["generation"]==1
    draft(recipe,expect=409)
    call(guest,base+"/publish","POST",dict(generation=1),403)
    call(owner,base+"/1",expect=404)
    published=call(owner,base+"/publish","POST",dict(generation=1))
    call(owner,base+"/publish","POST",dict(generation=1),409)
    assert published["version"]==1 and published["approvedBy"]=="owner"
    draft(dict(recipe,safeRepeat=True,steps=[first,dict(second,expected="変更なし")]),gen=2)
    two=call(owner,base+"/publish","POST",dict(generation=3))
    assert two["version"]==2 and published["digest"]!=two["digest"]
    assert call(guest,base+"/1")==published
    call(owner,base.replace(a,b)+"/1",expect=404)
    assert len(call(owner,path+"/export/json")["publishedRecipes"])==2

    obs1=dict(step=1,start="2026-01-01T00:00:00Z",end="2026-01-01T00:00:01Z",actual="表示",matches=1,ready=True)
    obs2=dict(obs1,step=2,start=obs1["end"],end="2026-01-01T00:00:03Z",actual="差分あり",evidence=evidence)
    data=dict(status="completed",restored=True,environment=env,observations=[obs1,obs2])
    url=base+"/1/manual"
    call(guest,url,"POST",data,403)
    call(owner,url,"POST",dict(data,observations=[obs1,dict(obs2,evidence=issue["id"])]),404)
    def assess(trial, verdict="inconclusive"):
        result=call(owner,url,"POST",trial)["result"]
        assert result["verdict"]==verdict and bool(result["reasons"])==(verdict=="inconclusive"),result
        return result
    assess(data,"reproduced")
    assess(dict(data,observations=[obs1,dict(obs2,actual="一致")]),"notReproduced")
    for diff in [dict(actual="別異常"),dict(matches=2),dict(ready=False),dict(step=1),
                 dict(evidence=None),dict(actual=None),dict(end="2026-01-01T00:00:33Z")]:
        assess(dict(data,observations=[obs1,dict(obs2,**diff)]))
    assess(dict(data,observations=[dict(obs1,actual="予期しない例外"),obs2]))
    assess(dict(data,observations=[obs1]))
    assess(dict(data,restored=False))
    for status in ["cancelled","environment","failed"]:
        assess(dict(data,status=status))
    for key,value in [("dpi",120),("buildHash","c"*40),("tools","other"),("recording",False),
                      ("fixtureHash","f"*64),("process","Other.exe")]:
        assert len(assess(dict(data,environment=dict(env,**{key:value})))["differences"])==1
    history=call(guest,url)
    assert history["total"]==21 and call(guest,base+"/2/manual")["total"]==0
    assert call(owner,path)["item"]["state"]=="open"
    timeline=call(guest,path+"/timeline")["items"]
    assert sum(e["kind"]=="manual" for e in timeline)==21
    assert sum(e["kind"]=="published" for e in timeline)==2
    print("PASS immutable recipes, evidence scope, revisions, 21 manual trials and condition differences",flush=True)

    first=call(guest,base+"/1/queue/history?manual=true")
    rest=call(guest,base+f"/1/queue/history?manual=true&before={first['before']}")
    rows=first["rows"]+rest["rows"]
    assert len({row["pick"]["id"] for row in rows})==21 and not rest["before"]
    assert {"reproduced","notReproduced","environment","cancelled","inconclusive"}=={r["result"] for r in rows}
    exercise_devices(call,owner,guest,a,base+"/1/queue",published)
    queue_saved=exercise_queue(compose,call,owner,guest,base,published,two,data)
    call(owner,base+"/2/queue","POST",dict(requestId=str(uuid.uuid4()),count=1,digest=two["digest"],baseline=1),400)
    variant=dict(two["recipe"],environment=dict(env,buildHash="c"*40))
    draft(variant,gen=4)
    three=call(owner,base+"/publish","POST",dict(generation=5))
    assert call(owner,base+"/playback?version=3&baseline=2")["compatible"]
    assert not call(owner,base+"/playback?version=3&baseline=1")["compatible"]
    body=dict(requestId=str(uuid.uuid4()),count=1,digest=three["digest"],baseline=2)
    queue=base+"/3/queue"
    call(owner,queue,"POST",dict(body,baseline=3),400)
    call(owner,queue,"POST",dict(body,baseline=1),400)
    batch=call(owner,queue,"POST",body)
    assert call(owner,queue+"?focus=true")["batch"]["request"]["baseline"]==2
    call(owner,queue+"/"+batch["id"]+"/cancel","POST")
    print("PASS pinned preflight and build-only verification",flush=True)
    reviews=base+"/comparisons"
    def move(action,revision):
        call(owner,path+"/transition","POST",dict(action=action,revision=revision))
    move("start",1)
    move("review",2)
    def record(v,trial):
        row=call(owner,base+f"/{v}/manual","POST",trial)
        pick=call(owner,reviews+f"/choices?version={v}")["items"][0]["pick"]
        assert pick["id"]==row["id"]
        return pick
    before=record(2,data)
    valid=dict(data,environment=variant["environment"],observations=[obs1,dict(obs2,actual="変更なし")])
    after=record(3,valid)
    pair=dict(before=before,after=after)
    def preview(pair):
        return call(owner,reviews+"/preview","POST",pair)
    auto=next(x["pick"] for x in call(owner,reviews+"/choices?version=2")["items"] if x["pick"]["automated"])
    assert preview(dict(pair,before=auto))["before"]["observations"][1]["actual"]=="差分あり"
    call(owner,reviews+"/preview","POST",dict(pair,before=dict(before,id=after["id"])),404)
    action=dict(pair=pair,reason="保存を照合",revision=3,action="approve")
    assert preview(pair)["blocks"]
    call(owner,reviews,"POST",action,409)
    call(guest,reviews,"POST",dict(action,action="return"),403)
    call(owner,reviews,"POST",dict(action,action="return",reason=" "),400)
    call(owner,reviews,"POST",dict(action,action="return"))
    assert call(owner,path)["item"]["state"]=="working"
    move("review",4)
    record(3,dict(valid,observations=[obs1,dict(obs2,actual="変更なし",evidence=None)]))
    pair["after"]=record(3,valid)
    assert preview(pair)["excluded"]==1
    record(3,valid)
    stale=dict(pair)
    pair["after"]=record(3,valid)
    assert preview(stale)["blocks"]
    previewed=preview(pair)
    assert not previewed["blocks"] and previewed["passed"]==3
    call(owner,reviews,"POST",action,409)
    action["revision"]=5
    result=call(owner,reviews,"POST",action)
    assert result["pair"]==pair and result["passed"]==3
    call(owner,reviews,"POST",action,409)
    assert call(owner,path)["item"]["resolution"]=="verified"
    assert call(guest,reviews+"?number=1")["record"]["action"]=="return"
    cases=base+"/regressions"
    call(guest,cases+"/2","POST",expect=403)
    call(owner,cases+"/1","POST",expect=409)
    pin=call(owner,cases+"/2","POST")
    assert pin["digest"]==three["digest"] and pin["approvedRun"]==pair["after"]["id"]
    assert pin==call(owner,cases+"/2","POST")
    assert call(guest,cases)["cases"]==[pin]
    call(owner,cases.replace(a,b)+"/2","POST",expect=404)
    target=cases+"/2/builds"
    call(guest,target,"POST",dict(buildHash="d"*40),403)
    call(owner,target,"POST",dict(buildHash="main"),400)
    call(owner,target,"POST",dict(buildHash="C"*40),400)
    new=call(owner,target,"POST",dict(buildHash="d"*40))
    assert new["version"]==4 and new==call(owner,target,"POST",dict(buildHash="D"*40))
    testenv=dict(env,buildHash="d"*40)
    assert call(owner,base+"/4")["recipe"]==dict(variant,environment=testenv)
    feed=a+"/notifications"
    prior=call(guest,feed)["total"]
    record(4,dict(valid,environment=testenv))
    record(4,data)
    record(4,dict(data,environment=testenv,observations=[obs1,dict(obs2,evidence=None)]))
    assert not call(guest,cases).get("candidate") and call(guest,feed)["total"]==prior
    recurring=record(4,dict(data,environment=testenv))
    snapshot=call(guest,cases+"?version=4")
    assert snapshot["candidate"]["trial"]==recurring and snapshot["target"]==new
    assert [r["outcome"] for r in snapshot["results"]]==["reproduced","inconclusive","environment","notReproduced"]
    traced=call(guest,a+"/trace/regression/"+issue["id"]+".2?depth=2&direction=out")
    assert traced["nodes"][0]["version"]==pin["digest"]
    outcomes={x["id"]:x["label"] for x in traced["nodes"] if x["type"]=="regression_result"}
    assert outcomes[recurring["id"]]=="reproduced" and len(outcomes)==4
    assert any(x["type"]=="replay_run" and x["id"]==recurring["id"] for x in traced["nodes"])
    version_id=issue["id"]+".4"
    graph=call(guest,a+"/trace/recipe_version/"+version_id+"?depth=1&direction=out")
    original=call(owner,base+"/4")
    assert graph["nodes"][0]["version"]==original["digest"] and graph["nodes"][0]["label"]==testenv["buildHash"]
    assert {edge["to"]["id"] for edge in graph["links"] if edge["relation"]=="executed_as"}=={
        result["trial"]["id"] for result in snapshot["results"]}
    inverse=call(guest,a+"/trace/replay_run/"+recurring["id"]+"?depth=1&direction=in")
    assert any(link["from"]==dict(type="recipe_version",id=version_id) for link in inverse["links"])
    call(owner,b+"/trace/recipe_version/"+version_id,expect=404)
    print("PASS A18 version-pinned recipe and run lookup in both directions, project isolation",flush=True)
    print("PASS G06 pinned regression and next-build outcome trace",flush=True)
    inbox=call(guest,feed)
    assert inbox["total"]==prior+1 and inbox["items"][0]["notice"]["run"]==recurring["id"]
    assert inbox["items"][0]["notice"]["action"]=="regression"
    assert call(owner,path)["item"]["state"]=="done"
    draft(variant,gen=8)
    call(owner,target,"POST",dict(buildHash="e"*40),409)
    assert call(owner,base)["draft"]["recipe"]==variant
    print("PASS pinned approval, build isolation, recurrence, evidence, draft safety and assignee notification",flush=True)
    move("reopen",6)
    move("review",7)
    call(owner,a+"/protection/"+evidence,"POST",dict(reason="削除後の再確認"),204)
    hidden=call(guest,reviews+"/preview","POST",pair)
    assert hidden["blocks"] and hidden["after"]["observations"][1]["missing"]
    assert not hidden["after"]["observations"][1]["evidence"]
    call(owner,reviews,"POST",dict(action,revision=8),409)
    assert call(owner,path)["item"]["state"]=="review"
    # The retention test needs a stable starting size after asynchronous deletion.
    for _ in range(20):
        inventory=call(owner,a+"/protection")
        if next(entry for entry in inventory["files"] if entry["file"]==evidence)["deletedAt"]:
            break
        time.sleep(1)
    else:
        raise AssertionError("review evidence still pending deletion")
    print("PASS comparison, evidence, sample size, wrong ID, approval, return and stale review",flush=True)
    def persisted():
        assert call(owner,cases+"?version=4")==snapshot
        assert call(owner,reviews)["record"]==result
        assert queue_saved()
        assert call(owner,base+"/1")==published
        assert call(owner,url)==history
        assert call(owner,url+"?number=1")["trial"]["result"]["verdict"]=="reproduced"
        print("PASS recipe history after restart",flush=True)
    return persisted
