import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor


def exercise_queue(compose,call,owner,guest,base,one,two,data):
    path=base+"/2/queue"
    def request(count=2):
        return dict(requestId=str(uuid.uuid4()),count=count,digest=two["digest"])
    def post(body,expect=200):
        return call(owner,path,"POST",body,expect)
    def dispatch(action,sequence=0,expect=200,**extra):
        msg=dict(action=action,lease=lease,run=run,sequence=sequence)
        msg.update(extra)
        lines=compose("exec","-T","web","dotnet","Demiglace.dll","dispatch",
                      stdin=json.dumps(msg)).splitlines()
        assert int(lines[0])==expect,(action,lines)
        return json.loads(lines[1]) if len(lines)>1 else None
    def claim():
        nonlocal lease,run
        lease=str(uuid.uuid4())
        job=dispatch("claim")
        run=job["run"]["id"]
        assert dispatch("claim")["run"]["id"]==run
        assert dispatch("claim",lease=str(uuid.uuid4()))["idle"]
        return job["batchId"]
    run=str(uuid.UUID(int=0))
    lease=str(uuid.uuid4())
    call(owner,"/dispatch","POST",dict(action="claim",lease=lease),403)
    call(guest,path,"POST",request(),403)
    call(owner,base+"/1/queue","POST",dict(request(),digest=one["digest"]),400)
    post(request(11),400)
    body=request()
    start=time.monotonic()
    with ThreadPoolExecutor(5) as pool:
        batches=list(pool.map(post,[body]*5))
    elapsed=time.monotonic()-start
    batch=batches[0]
    assert batches==[batch]*5 and call(owner,path)["total"]==1
    assert call(owner,path+"?requestId="+body["requestId"])["batch"]==batch
    post(dict(body,count=1),409)
    post(request(),409)
    assert claim()==batch["id"]
    first=run
    dispatch("played",1,409)
    dispatch("restored",1,403,lease=str(uuid.uuid4()))
    dispatch("restored",1)
    dispatch("restored",1)
    dispatch("failed",1,409)
    dispatch("played",2)
    result=dispatch("diagnosed",3,trial=data)
    assert result["run"]["verdict"]=="reproduced"
    dispatch("collected",4)
    assert dispatch("released",5)["state"]=="waiting"
    previous=lease
    assert claim()==batch["id"] and first!=run
    dispatch("restored",1,409,lease=previous)
    dispatch("failed",1)
    assert dispatch("released",2)["state"]=="failed"
    assert post(body)["runs"][1]["execution"]=="restoreFailed"
    def cancel(b):
        return call(owner,path+"/"+b["id"]+"/cancel","POST")
    assert cancel(post(request()))["state"]=="cancelled"
    active=post(request())
    claim()
    assert cancel(active)["state"]=="stopping"
    assert dispatch("heartbeat")["state"]=="stopping"
    dispatch("restored",1,409)
    dispatch("stopped",1)
    assert dispatch("cleanupFailed",2)["state"]=="blocked"
    post(request(1),409)
    assert dispatch("claim",lease=str(uuid.uuid4()))["idle"]
    assert dispatch("released",3)["state"]=="cancelled"
    waiting=post(request(1))
    assert claim()==waiting["id"]
    print(f"PASS queue 5 concurrent requests in {elapsed:.3f}s, dedup, cancellation, retry, cleanup",flush=True)
    time.sleep(31)
    assert dispatch("status")["state"]=="blocked"
    dispatch("restored",1,409)
    assert dispatch("released",1)["state"]=="failed"
    final=post(request(1))
    assert claim()==final["id"]
    dispatch("restored",1)
    dispatch("played",2)
    dispatch("diagnosed",3,trial=data)
    dispatch("collected",4)
    assert dispatch("released",5)["state"]=="completed"
    assert call(guest,path+"?number=4")["batch"]["runs"][0]["execution"]=="expired"
    history=call(guest,path)
    assert history["total"]==5 and history["batch"]["runs"][0]["verdict"]=="reproduced"
    print("PASS lease expiry and reconciliation",flush=True)
    return lambda: call(owner,path)==history
