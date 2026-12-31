"""Correlate synthetic events without fetching a monitor or acknowledging recovery."""
from concurrent.futures import ThreadPoolExecutor
import ssl
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from datetime import datetime, timezone, timedelta
import json
from uuid import uuid4

from unfinished_test import run_fixture, browser_test


def uid():
    return str(uuid4())


def exercise(compose, override, url, key, call):
    owner, peer, reader, outsider = (key(x) for x in ("owner","responder","viewer","outsider"))
    project = call(owner,"","POST",dict(name="Alerts"))["id"]
    base = "/"+project
    root = "/operations/incidents"
    origin = datetime.now(timezone.utc)-timedelta(days=1)

    def get(path, token=owner, status=200):
        return call(token, base+path,expect=status)

    def post(path, data, status=200, token=owner):
        return call(token,base+path,"POST",data,status)

    def grant(name,roles,sensitive=None,token=None):
        rev = get("/members")["revision"]
        call(owner,base+"/members/"+name,"PUT",dict(roles=roles,sensitive=sensitive or [],revision=rev),204)
        if token:
            post("/accept?revision="+str(rev+1),None,204,token)

    roles = ["read","write","manage","approve","environment"]
    grant("owner",roles)
    grant("viewer",["read"],token=reader)
    grant("responder",["write"],token=peer)
    me = get(root)["viewer"]

    alerts = "/operations/alerts"
    other = "/"+call(owner,"","POST",dict(name="Different project"))["id"]
    prefix = "https://alerts.example.org/events/"

    def connect(env="production",name="QueueWatch",person=me):
        return dict(requestId=uid(),owner=person,name=name,service="Relay",environment=env,prefix=prefix)

    def event(event_id,when=origin,env="production",kind="firing",signal="latency"):
        return dict(service="Relay",environment=env,detected=when.isoformat(),severity="major",kind=kind,
                    reference=prefix+event_id,signal=signal,eventId=event_id)

    def push(row,code=200,token=None,number=1):
        return post(alerts+"/"+str(number)+"/events",row,code,token or secret)

    get(alerts,outsider,404)
    post(alerts,connect(),403,peer)
    post(alerts,connect(),403,reader)
    for invalid in ("http://alerts.example.org/", "https://viewer:example@alerts.example.org/",
                    prefix+"?token=sample", "https://127.0.0.1/", prefix+"../"):
        post(alerts,dict(connect(),prefix=invalid),400)
    settings = connect()
    source = post(alerts,settings)
    secret = source["token"]
    assert source["revision"]==1 and source["number"]==1
    post(alerts,settings,409)
    stage = post(alerts,connect("stage"))
    first = event("evt-10")
    tls = ssl.create_default_context(cadata=compose("exec","-T","web","cat","/vault/server.pem"))
    endpoint = url+"/api/projects"+base+alerts+"/1/events"
    for headers,padding,expected in [({"Origin":url},0,401),({"Cookie":"fixture=demo"},0,401),
                                     ({"Session":"browser"},0,401),({},4096,413)]:
        request = Request(endpoint,b" "*padding+json.dumps(first).encode(),
                          {"Content-Type":"application/json","Authorization":"Bearer "+secret,**headers})
        try:
            with urlopen(request,context=tls,timeout=5):
                raise AssertionError("accepted browser credentials or oversized payload")
        except HTTPError as error:
            assert error.code==expected, (error.code,expected)
    push_invalid = alerts+"/1/events?unexpected=1"
    post(push_invalid,first,401,secret)
    for invalid in (owner,peer,secret[:-1],stage["token"]):
        push(first,401,invalid)
    call(secret,other+alerts+"/1/events","POST",first,401)
    call(secret,base+root,expect=401)
    for attrs in [dict(service="Archive"),dict(environment="stage"),dict(body="not accepted"),dict(kind="confirm"),
                  dict(eventId="../bad"),dict(reference="https://example.org/injected"),
                  dict(reference=prefix+"other?secret=hidden"),dict(reference=prefix+"sub/link"),
                  dict(reference=prefix+"../unsafe"),dict(reference=prefix+"evt-10#fragment"),
                  dict(eventId="0"*64),dict(detected=(datetime.now(timezone.utc)+timedelta(hours=3)).isoformat())]:
        push(dict(first,**attrs),400)
    assert not get(root)["items"]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(push,[first,first]))
    assert sorted(x["duplicate"] for x in results)==[False,True]
    assert all(x["action"]=="opened" and x["incident"]==1 and x["delayed"] for x in results)
    incident = root+"/1"
    one = get(incident)["item"]
    assert one["state"]=="reported" and one["owner"]==me and one["service"]=="Relay"
    assert one["environment"]=="production" and one["severity"]=="major"
    feed = get(alerts+"?incident=1")
    assert feed["entries"][0]["author"]=="monitor-1"
    saved = feed["entries"][0]["event"]
    assert all(saved[k]==v for k,v in first.items() if k!="detected")
    assert datetime.fromisoformat(saved["detected"])==origin
    print("PASS G1 restricted authenticated endpoint, immutable reference, required facts, no logs or credentials")

    push(dict(first,severity="minor"),409)
    assert push(event("evt-11",origin+timedelta(minutes=5)))["action"]=="grouped"
    assert push(event("evt-10",env="stage"),token=stage["token"],number=2)["incident"]==2
    assert push(event("evt-12",origin+timedelta(minutes=11),signal="disk"))["incident"]==3
    assert push(event("evt-13",origin+timedelta(minutes=17),signal="disk"))["incident"]==4
    assert len(get(root)["items"])==4
    assert len(get(alerts+"?incident=1")["entries"])==2
    assert push(first)["duplicate"]
    print("PASS G2 concurrent replay, conflicting event identity, five-minute grouping, other signal and environment")

    fail = push(event("gap",origin+timedelta(minutes=6),kind="unavailable"))
    assert fail["action"]=="unavailable" and fail["incident"]==1 and fail["delayed"]
    delayed = push(event("late",origin+timedelta(minutes=4)))
    assert delayed["action"]=="historical" and delayed["reordered"] and delayed["delayed"]
    assert push(event("up",origin+timedelta(minutes=7),kind="recovered"))["action"]=="recovered"
    assert get(incident)["item"]==one
    for rev,action in enumerate(["respond","confirm"],1):
        post(incident,dict(requestId=uid(),revision=rev,action=action,basis="Confirmed with service owner"))
    resolved = get(incident)
    assert resolved["item"]["state"]=="restored" and resolved["item"]["followUp"]
    assert push(event("old",origin+timedelta(minutes=8)))["action"]=="historical"
    recent = event("again",datetime.now(timezone.utc))
    again = push(recent)
    assert again["action"]=="recurrence" and again["incident"]==5 and not again["delayed"]
    prior = push(event("old-after-recurrence",origin+timedelta(minutes=9)))
    assert prior["reordered"] and not prior.get("incident")
    assert len(get(alerts+"?incident=5")["entries"])==1
    assert get(incident)==resolved and len(get(root)["items"])==5
    print("PASS G3 delayed and reversed, acquisition failure, human recovery only and new incident after confirmation")

    path = alerts+"/1"
    post(path,dict(revision=1,action="pause"),403,peer)
    post(path,dict(revision=1,action="pause"))
    push(recent,403)
    post(path,dict(revision=1,action="resume"),409)
    post(path,dict(revision=2,action="resume"))
    assert push(recent)["duplicate"]
    rotated = post(path,dict(revision=3,action="rotate",owner=me))["token"]
    push(first,401)
    assert push(first,token=rotated)["duplicate"]
    grant("responder",roles)
    temp = post(alerts,connect(env="test"),token=peer)["token"]
    grant("responder",["write"])
    grant("responder",roles)
    push(event("retired",env="test"),403,temp,3)
    grant("responder",["write"])
    data = get(alerts,reader)
    assert not data["manage"] and not data["operators"] and not data["sources"][2]["valid"]
    assert [x["action"] for x in data["entries"]][-4:]==["pause","resume","rotate","register"]
    assert all(value not in json.dumps(data) for value in [secret,temp,rotated,"digest","token"])
    assert not call(owner,other+alerts)["entries"]
    assert not get("/issues")["items"]
    compose("restart","web")
    compose("up","--no-build","--no-deps","--wait","web")
    assert push(first,token=rotated)["duplicate"] and get(alerts,reader)==data
    print("PASS G4 pause and resume, rotate, invalid issuer after restore, member-only history survives restart")
    browser_test("monitoring_ux.cjs",url=url,project=project,key=owner,reader=reader)
    baseline = get(alerts)["entries"]
    for i in range(42):
        assert push(event("gap-"+str(i),origin+timedelta(seconds=i),kind="unavailable",signal="db"),
                    token=rotated)["action"]=="unavailable"
    late_page = get(alerts)
    earlier_page = get(alerts+"?before="+str(late_page["before"]))
    assert not earlier_page.get("before") and len(late_page["entries"])==40
    combined = earlier_page["entries"]+late_page["entries"]
    assert combined[:len(baseline)]==baseline
    assert [x["event"]["eventId"] for x in combined[len(baseline):]]==["gap-"+str(i) for i in range(42)]
    assert len(get(root)["items"])==5


if __name__ == "__main__":
    run_fixture(exercise)
