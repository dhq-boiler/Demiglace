"""Real Windows A02/A06/A13/A14 test. Run from the project root with the isolated Compose test stack."""
from pathlib import Path
import hashlib
import json
import os
import ssl
import subprocess as sp
import sys
import uuid
from urllib.request import Request,urlopen
from urllib.error import HTTPError

sys.path.insert(0,'runner')
from device import Runner
from investigation import register
from visual_studio import run_once,ORIGINAL,FIXED,RECURRENCE


def compose(*args):
    return sp.check_output(["docker","compose","-p",project,*args],env=dict(os.environ,DEMIGLACE_PORT=str(port))).decode().strip()


def api(path,body=None,method=None,status=200,*,token=None,integration=False):
    request=Request(server+("/api/integration" if integration else "/api/projects")+path,None if body is None else json.dumps(body).encode(),
        {"Authorization":"Bearer "+(key if token is None else token),"Content-Type":"application/json"},method=method)
    try:
        response=urlopen(request,context=tls,timeout=12)
    except HTTPError as e:
        response=e
    with response:
        assert response.status==status,(path,response.status,status)
        data=response.read()
        if data:return json.loads(data) if response.headers.get_content_type()=="application/json" else data


def publish(build,recording=True):
    recipe=api(base+"/fixture")
    recipe["safeRepeat"]=True
    recipe["environment"].update(buildHash=build,recording=recording)
    book=api(base)
    draft=api(base+"/draft",dict(generation=book["generation"],recipe=recipe),"PUT")
    return api(base+"/publish",dict(generation=draft["generation"]))


def queue(v):
    return base+f"/{v}/queue"


def enqueue(v,**options):
    body=dict(requestId=str(uuid.uuid4()),count=1,digest=api(base+"/"+str(v))["digest"],
              deviceId=state["device"])
    body.update(options)
    batch=api(queue(v),body)
    assert api(queue(v),body)["id"]==batch["id"]
    return batch


def execute(v,verdict):
    run_once(client,state,3)
    result=api(queue(v))
    batch=result["batch"]
    print("v",v,batch["id"],batch["state"],result["movies"],flush=True)
    assert batch["state"]=="completed"
    for run in batch["runs"]:
        assert run["verdict"]==verdict and run["cleanup"]=="released"
    return batch["runs"][-1]


def setup(title="空のタイトルで保存すると例外", *, desktop=True):
    global key,tls,root,issue,base,client,state,agent
    cert.write_text(compose("exec","-T","web","cat","/vault/server.pem"),encoding="ascii")
    tls=ssl.create_default_context(cafile=str(cert))
    key=compose("exec","-T","web","dotnet","Demiglace.dll","user","create-admin","u"+uuid.uuid4().hex[:16])
    root="/"+api("",dict(name="受入試験"))["id"]
    issue=root+"/issues/"+api(root+"/issues",dict(fields=dict(title=title)))["id"]
    base=issue+"/recipes"
    if not desktop:
        return
    publish(ORIGINAL)
    client=Runner(server,str(cert))
    state=client.enroll("VS Exp",api(root+"/devices/code",{})["code"])
    waiting=enqueue(1)
    assert api(queue(1))["waitingFor"]=="offline"
    api(queue(1)+"/"+waiting["id"]+"/cancel",{})
    agent=register(client,state,"qwen3.5:2b")
    print("PASS offline, cancellation and dedup",agent["model"],flush=True)


def ai_run():
    browser("enqueue")
    r=execute(1,"reproduced")
    assert not api(queue(1))["movies"][0]["available"]
    assert r["trace"]["line"]==28 and r["trace"]["frames"][0].endswith(".SaveDraft")
    print("AI result",r["report"]["status"])
    assert r["report"]["status"]=="reported" and api(queue(1))["total"]==2
    member=api(root+"/members")
    me=next(iter(member["members"].values()))
    api(root+"/members/"+me["name"],dict(roles=me["roles"],sensitive=["video"],revision=member["revision"]),"PUT",204)


def before():
    enqueue(1)
    return execute(1,"reproduced")


def fixed():
    publish(FIXED)
    enqueue(2,baseline=1)
    return execute(2,"notReproduced")


def approve():
    for i,action in enumerate(["start","review"]):
        api(issue+"/transition",dict(revision=i+1,action=action))
    reviews=base+"/comparisons"
    def choice(v):
        return api(reviews+f"/choices?version={v}")["items"][0]["pick"]
    pair=dict(before=choice(1),after=choice(2))
    preview=api(reviews+"/preview",pair)
    assert not preview["blocks"],preview["blocks"]
    api(reviews,dict(pair=pair,revision=3,action="approve",reason="修正版で保存済みを確認"))
    api(base+"/regressions/1",{})
    target=api(base+"/regressions/1/builds",dict(buildHash=RECURRENCE))
    assert target["version"]==3


def recurrence():
    enqueue(3,count=2)
    r=execute(3,"reproduced")
    results=api(base+"/regressions")
    assert results["candidate"]["trial"]["id"]==r["id"]
    assert api(issue)["item"]["state"]=="done"
    notices=api(root+"/notifications")["items"]
    assert sum(n["notice"]["action"]=="regression" for n in notices)==1
    print("PASS same step, approved fixed version, two recurrences, one notice, remains closed")



def browser(mode):
    env=dict(os.environ)
    env.setdefault("NODE_PATH",str(Path("artifacts/ui/node_modules").resolve()))
    sp.run(["node","ops/flow_playback.cjs",server,str(cert),mode],input=key.encode(),check=True,env=env)


def mixed():
    for recording in [True,False]:
        version=publish(ORIGINAL,recording)
        v=version["version"]
        results=["other","cancelled"]
        if recording:
            results=["System.InvalidOperationException"]*2+["saved"]*6+results
        for value in results:
            obs=dict(step=1,actual=value,start="2026-01-01T00:00:00Z",end="2026-01-01T00:00:01Z",matches=1,ready=True)
            api(base+f"/{v}/manual",dict(status="cancelled" if value=="cancelled" else "completed",
                restored=True,environment=version["recipe"]["environment"],observations=[obs]))


def movies():
    videos={}
    for v,n in [(1,2),(1,3),(2,1),(3,1)]:
        result=api(queue(v)+f"?number={n}")
        batch=result["batch"]
        for m in result["movies"]:
            assert m["available"] and 0<m["stepMs"]<m["durationMs"]
            url=queue(v)+"/"+batch["id"]+"/runs/"+m["id"]+"/video"
            data=api(url)
            streams=json.loads(sp.check_output(["ffprobe","-v","error","-show_streams","-of","json","pipe:0"],input=data))["streams"]
            assert len(streams)==1 and streams[0]["codec_name"]=="h264"
            pixels=sp.check_output(["ffmpeg","-v","error","-xerror","-i","pipe:0","-pix_fmt","gray","-f","rawvideo","-"],input=data)
            size=360*180
            assert len(pixels)>=size*2 and len(pixels)%size==0
            assert all(max(pixels[i:i+360*30])<16 for i in range(0,len(pixels),size))
            assert max(pixels)>128
            videos[m["id"]]=(m["file"],m["stepMs"],m["durationMs"],m["reason"],hashlib.sha256(data).hexdigest())
    assert len(videos)==len({m[0] for m in videos.values()})==5
    return videos


def trace_recordings(recorded):
    issue_id=issue.split("/")[-1]
    def graph(kind,node,direction):
        return api(f"{root}/trace/{kind}/{node}?depth=1&direction={direction}")
    def adjacent(doc,relation,kind,node,side):
        return any(edge["relation"]==relation and edge[side]==dict(type=kind,id=node)
                   for edge in doc["links"])
    sources={}
    for v,build in enumerate([ORIGINAL,FIXED,RECURRENCE],1):
        source=f"{issue_id}.{v}"
        digest=api(f"{base}/{v}")["digest"]
        forward=graph("recipe_version",source,"out")
        recipe,=[n for n in forward["nodes"] if n["type"]=="recipe_version"]
        assert recipe["version"]==digest and recipe["label"]==build
        runs={edge["to"]["id"] for edge in forward["links"] if edge["relation"]=="executed_as"}
        assert len(runs)==[2,1,2][v-1]
        for run in runs:
            assert run not in sources
            sources[run]=(source,digest,build)
            file,*_,sha=recorded[run]
            assert adjacent(graph("replay_run",run,"in"),"executed_as","recipe_version",source,"from")
            videos=graph("replay_run",run,"out")
            assert adjacent(videos,"captures","video",file,"to")
            video,=[n for n in videos["nodes"] if n["type"]=="video"]
            assert video["availability"]=="available" and video["version"].lower()==sha
            assert adjacent(graph("video",file,"in"),"captures","replay_run",run,"from")
    assert set(sources)==set(recorded)
    cases=api(base+"/regressions")
    pin,=cases["cases"]
    assert sources[pin["approvedRun"]][1:]==(pin["digest"],FIXED)
    assert len(cases["results"])==2
    for result in cases["results"]:
        run=result["trial"]["id"]
        assert sources[run][2]==result["buildHash"]==RECURRENCE
        assert adjacent(graph("replay_run",run,"in"),"observes","regression_result",run,"from")
    return sources


def playback():
    recorded=movies()
    sources=trace_recordings(recorded)
    history=[api(queue(v)+"/history") for v in [1,2,3]]
    compose("down")
    compose("up","--no-build","--wait","--wait-timeout","90")
    assert movies()==recorded
    assert trace_recordings(recorded)==sources
    print("PASS A18 real device recipe digests, builds, five MP4 round trips and pinned regression after restart",flush=True)
    browser("play")
    assert history==[api(queue(v)+"/history") for v in [1,2,3]]
    assert [api(queue(v))["total"] for v in [1,2,3]]==[3,1,1]
    print("PASS restart, masked frames, immutable MP4 and no new runs",json.dumps(recorded))


if __name__=="__main__":
    import tempfile
    assert sys.platform=="win32"
    if not __debug__:
        raise RuntimeError("Assertions required")
    if sys.argv[1:] not in ([],["--governed"],["--kata"]):
        raise SystemExit("usage: flow_test.py [--governed | --kata]")
    project="dgflow"+uuid.uuid4().hex
    port=0
    try:
        compose("up","--build","--wait","--wait-timeout","90")
        port=int(compose("port","silverhamu","8443").rsplit(":",1)[1])
        server=f"https://127.0.0.1:{port}"
        with tempfile.TemporaryDirectory() as folder:
            cert=Path(folder)/"server.pem"
            if sys.argv[1:]==["--kata"]:
                from kata_cycle_test import exercise
                setup("Kata 読み取り専用の検査を追加", desktop=False)
                exercise(sys.modules[__name__])
            elif sys.argv[1:]==["--governed"]:
                setup()
                from governed_flow import exercise
                exercise(sys.modules[__name__])
            else:
                setup()
                ai_run()
                before()
                fixed()
                approve()
                recurrence()
                mixed()
                playback()
    finally:
        compose("down","-v","--rmi","local")
