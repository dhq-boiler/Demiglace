import base64
from datetime import datetime,timezone,timedelta
import subprocess
import uuid
import time

from device_test import enroll
from kit_receipt_test import exercise_kit_receipts


def exercise_movies(call,owner,guest,compose):
    project="/"+call(owner,"","POST",dict(name="録画試験"))["id"]
    path=project+"/members/"
    roles=call(owner,project+"/members")["members"]
    own=next(iter(roles.values()))
    call(owner,path+"owner","PUT",dict(roles=own["roles"],sensitive=["video"],revision=1),204)
    call(owner,path+"movieguest","PUT",dict(roles=["read"],sensitive=[],revision=2),204)
    call(guest,project+"/accept?revision=3","POST",expect=204)
    issue=call(owner,project+"/issues","POST",dict(fields=dict(title="録画試験")))
    base=project+"/issues/"+issue["id"]+"/recipes"
    recipe=call(owner,base+"/fixture")
    assert recipe["environment"]["recording"]
    call(owner,base+"/draft","PUT",dict(generation=0,recipe=recipe))
    published=call(owner,base+"/publish","POST",dict(generation=1))
    queue=base+"/1/queue"
    device,signed=enroll(call,owner,project)
    clip=subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=s=360x180:r=8",
        "-t","1","-an","-c:v","libx264","-bf","0","-movflags","frag_keyframe+empty_moov+default_base_moof",
        "-f","mp4","pipe:1"])
    movie=dict(data=base64.b64encode(clip).decode(),durationMs=1000,stepMs=125)
    def send(action,n=0,expect=200,**args):
        command=dict(action=action,lease=lease,sequence=n,run=run,**args)
        return call(None,"/runner/probe","POST",signed("fixture",command=command),expect)
    def start():
        nonlocal lease,run
        lease=str(uuid.uuid4())
        run=str(uuid.UUID(int=0))
        batch=call(owner,queue,"POST",dict(requestId=str(uuid.uuid4()),count=1,digest=published["digest"]))
        job=send("claim")
        run=job["run"]["id"]
        send("restored",1)
        return queue+"/"+batch["id"]+"/runs/"+run+"/video"
    def diagnose():
        send("played",2)
        trial=dict(status="completed",restored=True,environment=recipe["environment"],observations=[
            dict(step=1,start="2026-01-01T00:00:00Z",end="2026-01-01T00:00:01Z",
                 actual="System.InvalidOperationException",matches=1,ready=True)])
        send("diagnosed",3,trial=trial,trace=dict(line=28,emptyTitle=True,frames=["Demiglace.Fixture.Program.SaveDraft"]))
    def quota(size):
        rule=call(owner,project+"/protection")["policy"]
        call(owner,project+"/protection","PUT",dict(rule,quotaBytes=size))
    lease=run=None
    quota(1)
    start()
    diagnose()
    send("recording",4,movie=movie)
    send("collected",5)
    assert send("released",6)["run"]["verdict"]=="reproduced"
    assert call(owner,queue)["movies"][0]["reason"]=="quota"
    quota(1048576)
    check_kit=exercise_kit_receipts(call,compose,owner,guest,project,device,signed,clip,movie)
    partial=start()
    send("recording",2,movie=dict(movie,reason="interrupted"))
    send("failed",3)
    send("released",4)
    prev=call(owner,queue)["movies"][0]
    assert prev["reason"]=="interrupted" and call(owner,partial)==clip
    agent=dict(id=str(uuid.uuid4()),model="local:test",digest="a"*64)
    send("registerAI",expect=400,agent=dict(agent,model="host:cloud"))
    send("registerAI",agent=agent)
    assert call(owner,queue+"/agents")[0]["agent"]==agent
    call(guest,queue+"/agents",expect=403)
    other,other_signed=enroll(call,owner,project)
    for status in ("reported","timeout","cancel","emergency"):
        lease=str(uuid.uuid4())
        run=str(uuid.UUID(int=0))
        body=dict(requestId=str(uuid.uuid4()),count=1,digest=published["digest"],agentId=agent["id"],deviceId=device)
        call(owner,queue,"POST",dict(body,deviceId=other),409)
        batch=call(owner,queue,"POST",body)
        assert call(owner,queue,"POST",body)["id"]==batch["id"]
        call(owner,queue,"POST",dict(body,agentId=None),409)
        assert send("claim")["idle"]
        assert call(None,"/runner/probe","POST",other_signed("fixture",command=dict(
            action="claim",lease=str(uuid.uuid4()),supportsAI=True)))["idle"]
        job=send("claim",supportsAI=True)
        assert job["agent"]==agent
        run=job["run"]["id"]
        send("restored",1)
        send("investigating",2,409)
        diagnose()
        send("collected",4,409)
        send("investigating",4)
        if status=="emergency":
            switch=project+"/automation"
            call(owner,switch,"POST",dict(action="stop",revision=0))
            assert send("heartbeat")["state"]=="stopping"
            call(owner,queue,"POST",dict(body,requestId=str(uuid.uuid4())),409)
            call(owner,switch,"POST",dict(action="resume",revision=1))
            assert send("heartbeat")["state"]=="stopping"
            send("investigated",5,409,report=dict(status="timeout"))
            send("stopped",5)
            final=send("released",6)
            assert final["state"]=="cancelled" and not final["run"].get("report")
            print("PASS emergency stop survives immediate resume during AI diagnosis and allows cleanup")
            continue
        if status=="cancel":
            call(owner,queue+"/"+batch["id"]+"/cancel","POST")
            send("investigated",5,409,report=dict(status="timeout"))
            send("stopped",5)
            send("released",6)
            continue
        send("investigated",5,400,report=dict(status="reported",hypothesis="unsupported"))
        report=dict(status=status)
        if status=="reported":
            report.update(hypothesis="空タイトルの影響",unknown="他の入力",nextCheck="文字ありで比較")
        send("investigated",5,report=report)
        send("investigated",5,report=report)
        send("investigating",6,409)
        send("collected",6)
        assert send("released",7)["run"]["verdict"]=="reproduced"
        actual=call(owner,queue)["batch"]["runs"][0]["report"]
        assert all(actual[k]==v for k,v in report.items())
    send("registerAI")
    assert not call(owner,queue+"/agents")
    call(owner,queue,"POST",dict(body,requestId=str(uuid.uuid4())),409)
    print("PASS AI selection, scope, reports, timeout, cancellation and revocation",flush=True)
    url=start()
    diagnose()
    send("investigating",4,409)
    send("recording",4,400,movie=dict(movie,data="AAAA"))
    send("recording",4,400,movie=dict(movie,stepMs=1001))
    send("recording",4,movie=movie)
    send("recording",4,movie=movie)
    send("recording",5,409,movie=movie)
    send("collected",5)
    send("released",6)
    info=call(owner,queue)["movies"][0]
    assert info["file"]!=prev["file"] and info["stepMs"]==125
    assert not call(guest,queue)["movies"][0]["available"]
    call(guest,url,expect=403)
    assert call(owner,url,partial=True,expect=206)==clip[1:3]
    call(owner,project+"/protection/"+prev["file"],"POST",dict(reason="削除試験"),204)
    call(owner,partial,expect=410)
    assert call(owner,queue+"?number=2")["movies"][0]["deleted"]
    until=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()
    call(owner,project+"/protection/"+info["file"],"POST",dict(until=until),204)
    call(owner,project+"/protection/"+info["file"],"POST",dict(reason="拒否"),409)
    print("PASS signed MP4, partial, quota, range, grants, dedup, deletion and protection",flush=True)
    overview=call(owner,queue+"/history")
    assert any(row["result"]=="cancelled" for row in overview["rows"])
    assert any(row["result"]=="inconclusive" for row in overview["rows"])
    selected=overview["rows"][0]["pick"]
    details=call(guest,queue+"/inspect","POST",selected)
    assert not details["movie"]["available"] and not details["movie"].get("file")
    assert details["observations"][0]["actual"]=="System.InvalidOperationException"
    assert call(owner,queue+"/inspect","POST",selected)["movie"]["file"]==info["file"]
    call(owner,queue+"/inspect","POST",dict(selected,version=2),404)
    assert call(owner,queue+"/history")==overview
    recipe["safeRepeat"]=True
    call(owner,base+"/draft","PUT",dict(generation=2,recipe=recipe))
    version=call(owner,base+"/publish","POST",dict(generation=3))
    again=base+"/2/queue"
    batch=call(owner,again,"POST",dict(requestId=str(uuid.uuid4()),count=2,digest=version["digest"]))
    lease=str(uuid.uuid4())
    run=send("claim")["run"]["id"]
    send("restored",1)
    diagnose()
    send("collected",4)
    assert send("released",5)["state"]=="waiting"
    assert call(None,"/runner/probe","POST",other_signed("fixture",command=dict(
        action="claim",lease=str(uuid.uuid4()),continueBatch=batch["id"])))["idle"]
    lease=str(uuid.uuid4())
    assert send("claim",continueBatch=str(uuid.uuid4()))["idle"]
    call(owner,again+"/"+batch["id"]+"/cancel","POST")
    assert send("claim",continueBatch=batch["id"])["idle"]
    assert len(call(owner,again+"/history")["rows"])==1
    assert call(owner,queue+"/history")==overview
    print("PASS history, playback permissions, pinned continuation and cancellation",flush=True)
    policy=call(owner,project+"/protection")["policy"]
    call(owner,project+"/protection","PUT",dict(policy,retentionSeconds=60))
    recipe["environment"]["buildHash"]="f4885cd9d113c9c9079b2f0c4b412f5bd21ac906db6fa7e8f1b651d22865f98a"
    call(owner,base+"/draft","PUT",dict(generation=4,recipe=recipe))
    fixed=call(owner,base+"/publish","POST",dict(generation=5))
    fixed_queue=base+"/3/queue"
    request=dict(requestId=str(uuid.uuid4()),count=1,digest=fixed["digest"])
    call(owner,fixed_queue,"POST",dict(request,agentId=agent["id"]),400)
    batch=call(owner,fixed_queue,"POST",request)
    lease=str(uuid.uuid4())
    run=str(uuid.UUID(int=0))
    assert send("claim")["idle"]
    run=send("claim",supportsVariants=True)["run"]["id"]
    send("restored",1)
    send("played",2)
    obs=dict(step=1,start="2026-01-01T00:00:00Z",end="2026-01-01T00:00:01Z",actual="saved",matches=1,ready=True)
    trial=dict(status="completed",restored=True,environment=recipe["environment"],observations=[obs])
    send("diagnosed",3,400,trial=trial,trace=dict(line=28,emptyTitle=True,frames=["Demiglace.Fixture.Program.SaveDraft"]))
    assert send("diagnosed",3,trial=trial)["run"]["verdict"]=="notReproduced"
    send("recording",4,movie=movie)
    expires=time.monotonic()+61
    send("collected",5)
    send("released",6)
    expiring=fixed_queue+"/"+batch["id"]+"/runs/"+run+"/video"
    assert call(owner,expiring)==clip
    print("PASS variant capability, fixed result without exception trace",flush=True)
    def persisted():
        check_kit()
        time.sleep(max(0,expires-time.monotonic()))
        call(owner,expiring,expect=410)
        assert call(owner,fixed_queue)["movies"][0]["expired"]
        print("PASS expired video cannot be replayed",flush=True)
        assert call(owner,queue+"/history")==overview
        assert call(owner,url)==clip
        assert call(owner,queue)["movies"][0]["protectUntil"]
        print("PASS movie after crash recovery",flush=True)
    return persisted
