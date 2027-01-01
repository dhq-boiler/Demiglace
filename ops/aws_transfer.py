"""Controller side of the synthetic replay transfer. No Docker credentials in the guest."""
import base64
from datetime import datetime,timedelta
import hashlib
import json


def fetch(client, base, attempt):
    def read(name, mime, limit):
        url = f"{base}/attempts/{attempt}/evidence/{name}"
        with client.get(url, timeout=5, stream=True, allow_redirects=False) as r:
            if r.status_code!=200 or r.headers.get("Content-Type")!=mime:
                raise ValueError("Evidence unavailable")
            size = int(r.headers.get("Content-Length","0"))
            if not 0<size<=limit:
                raise ValueError("Evidence size")
            data = r.raw.read(limit+1)
            if len(data)!=size:
                raise ValueError("Incomplete transfer")
            return data
    return json.loads(read("steps.json","application/json",16384)),read("capture.mp4","video/mp4",1048576)


def validate(info, clip, attempt, variant, hashes):
    expected = {"Original":"保存失敗  ·  Draft title is empty.", "Fixed":"保存完了  ·  無題", "Exit":None}
    code = 73 if variant=="Exit" else 0
    agent = info["agent"]
    if (not attempt.int or info["attempt"]!=str(attempt) or agent["attempt"]!=str(attempt)
            or agent["transport"]!="named-pipe" or info["variant"]!=variant or info["hashes"]!=hashes
            or agent["actions"]!=["ResetFixture","SaveFixture"] or type(agent["exitCode"]) is not int
            or agent["exitCode"]!=code or type(info["exitCode"]) is not int
            or info["exitCode"]!=code or info["outcome"]!=expected[variant]
            or not 0<len(clip)<=1048576 or hashlib.sha256(clip).hexdigest()!=info["sha256"]):
        raise ValueError("Evidence binding mismatch")
    if "decoded" in info and (type(info["decoded"]) is not int or info["decoded"]<1):
        raise ValueError("Invalid decoded frame count")
    if "Fixture.pdb" in hashes:
        import guest_fixture
        if hashes!=guest_fixture.FILES or "exception" not in info:
            raise ValueError("Wrong guest release")
        guest_fixture.validate_trace(info["exception"],attempt,variant)
    elif "exception" in info:
        raise ValueError("Unrequested guest diagnostics")
    timing = [info[k] for k in ("firstFrameMs","invokeMs","observedMs","endMs","durationMs")]
    first,step,observed,end,duration = timing
    if (any(type(t) is not int for t in timing) or not 0<=first<8000 or
            not 0<=step<=observed<=end<=30000 or not step<duration<=30000 or abs(duration-end)>150):
        raise ValueError("Invalid timing")
    origin = datetime.fromisoformat(info["epoch"])
    if origin.utcoffset()!=timedelta(0):
        raise ValueError("Invalid epoch")
    return dict(data=base64.b64encode(clip).decode("ascii"),durationMs=duration,stepMs=step,
                reason="interrupted" if code else None)


def collect(send, info, clip, attempt, variant, hashes, environment, verify, *, collect_partial=False):
    movie = validate(info,clip,attempt,variant,hashes)
    if "Fixture.pdb" in hashes:
        import guest_fixture
        if environment["fixtureHash"]!=guest_fixture.ARTIFACT or environment["buildHash"]!=hashes["Fixture.dll"]:
            raise ValueError("Guest recipe mismatch")
    interrupted = movie["reason"]=="interrupted"
    index = 2
    if not interrupted:
        start = datetime.fromisoformat(info["epoch"])+timedelta(milliseconds=info["firstFrameMs"])
        observation = dict(step=1,actual=info["outcome"],matches=1,ready=True,
                           start=(start+timedelta(milliseconds=info["invokeMs"])).isoformat(),
                           end=(start+timedelta(milliseconds=info["observedMs"])).isoformat())
        trial = dict(status="completed",environment=environment,restored=True,observations=[observation])
        send("played",2)
        fields = {}
        if info.get("exception"):
            fault = info["exception"]
            fields["trace"] = dict(line=fault["line"],frames=[fault["method"]],emptyTitle=True,
                                   symbolDigest=fault["symbols"])
        send("diagnosed",3,trial=trial,**fields)
        index = 4
    send("recording",index,movie=movie)
    # A successful dispatch can still mean the storage quota rejected the file.
    verify(movie,info["sha256"])
    send("failed" if interrupted and not collect_partial else "collected",index+1)
    return index+2
