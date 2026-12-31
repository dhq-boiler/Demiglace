"""Service records preserve as-of evidence without executing a maintenance task."""
from base64 import b64encode
from datetime import datetime, timezone, timedelta
import json
from uuid import uuid4

from unfinished_test import run_fixture, browser_test


def uid():
    return str(uuid4())


def exercise(compose, override, url, key, call):
    owner, peer, reader, outsider = (key(x) for x in ("owner","responder","viewer","outsider"))
    project = call(owner,"","POST",dict(name="Service desk"))["id"]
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
    grant("owner",roles,["file"])
    grant("viewer",["read"],token=reader)
    grant("responder",["write"],token=peer)
    me = get(root)["viewer"]

    directory = "/operations/services"
    second = "/"+call(owner,"","POST",dict(name="Separate team"))["id"]
    staff = get(root)["operators"]
    responder = next(x["id"] for x in staff if x["id"]!=me)
    clock = lambda: datetime.now(timezone.utc)
    target = dict(responseSeconds=1,restoreSeconds=3600,startHour=0,endHour=24,weekdays=False)

    def settings(service="Billing",environment="prod",team="Data",version="v2",edges=None,goal=None):
        return dict(service=service,environment=environment,team=team,version=version,
                    components=[dict(name="Store",version=version),dict(name="Worker",version="v1")],
                    register="https://cmdb.example.org/services/"+service+"-"+environment,
                    dependencies=edges or [],target=goal or target)

    def proposal(data,rev=0):
        return dict(requestId=uid(),revision=rev,settings=data,reason="Inventory check")

    def update(action="succeeded",rev=1,**kwargs):
        return dict(requestId=uid(),revision=rev,action=action,result="Routine result "+action,**kwargs)

    setup = proposal(settings())
    assert post(directory,setup)["number"]==1 and post(directory,setup)["repeated"]
    service = directory+"/1"
    jobs = service+"/routines"
    plan = dict(requestId=uid(),serviceRevision=1,name="Backup",procedure="Compare retained rows with source",
                everyHours=24,firstDue=(clock()-timedelta(hours=25)).isoformat(),owner=responder)
    assert post(jobs,plan)["number"]==1 and post(jobs,plan)["repeated"]
    post(jobs,dict(plan,requestId=uid()),409)
    post(jobs,dict(plan,requestId=uid(),name="Invalid",everyHours=0),400)
    job = jobs+"/1"
    def current():
        return next(x for x in get(service)["jobs"] if x["job"]["number"]==1)
    assert current()["state"]=="overdue" and current()["late"]==2
    post(job,update(),400,peer)
    skip = update("missed")
    assert post(job,skip,token=peer)["revision"]==2 and post(job,skip,token=peer)["repeated"]
    post(job,update(),409)
    assert current()["late"]==1 and current()["job"]["lastResult"]=="missed"
    post(job,update(rev=2,proof="Verified 32 rows"),token=peer)
    assert current()["late"]==0 and current()["state"]=="pending"
    post(job,update("missed",3),409)
    post(job,update("assign",3,owner=me),403,peer)
    post(job,update("assign",3,owner=me))
    file = post("/attachments",dict(kind="file",data=b64encode(b"Artificial receipt 900").decode()))["id"]
    post(job,update("failed",4,file=file,proof="Synthetic run 900"),403,peer)
    post(job,update("failed",4,file=file,proof="Synthetic run 900"))
    record = current()
    assert record["state"]=="future" and record["job"]["cycle"]==3 and record["job"]["assignee"]=="owner"
    assert record["events"][-1]["file"]==file and record["events"][-2]["action"]=="assign"
    assert record["events"][2]["late"] and record["events"][2]["proof"]=="Verified 32 rows"
    assert datetime.fromisoformat(record["due"])-datetime.fromisoformat(plan["firstDue"])==timedelta(hours=72)
    post(job,update("succeeded",5,proof="Too early"),409)
    post(jobs,dict(plan,requestId=uid(),name="Restore",everyHours=168,firstDue=clock().isoformat(),owner=me))
    post(jobs,dict(plan,requestId=uid(),name="Validation",firstDue=(clock()+timedelta(hours=1)).isoformat(),owner=me))
    print("PASS G1 assigned cadence, two missed deadlines, skipped and late outcomes, dated proof, early and duplicate reports")

    for goal in [dict(target,startHour=24),dict(target,endHour=0),dict(target,responseSeconds=0),
                 dict(target,restoreSeconds=-1),dict(target,excludeFrom=origin.isoformat())]:
        post(directory,proposal(settings("Wrong",goal=goal)),400)
    excluded = dict(target,excludeFrom=origin.isoformat(),excludeTo=(clock()+timedelta(hours=2)).isoformat(),
                    reason="Scheduled maintenance")
    post(directory,proposal(settings("Checkout",team="Storefront",edges=[1],goal=excluded)))
    post(directory,proposal(settings("Web",team="Storefront",edges=[2])))
    post(directory,proposal(settings(environment="stage",team="Test")))
    def detect(name,version="v2",when=None,occurred=None,environment="prod"):
        item = post(root,dict(requestId=uid(),service=name,environment=environment,severity="major",
                    version=version,scope="Synthetic checkout",impact="Processing paused",owner=me,
                    detected=(when or clock()).isoformat(),occurred=occurred and occurred.isoformat(),basis="Synthetic signal"))
        return root+"/"+str(item["item"]["number"])

    # Pick a UTC hour safely outside the upcoming test interval.
    off = (clock().hour+12)%24
    window = dict(target,startHour=off,endHour=off+1,weekdays=True)
    post(directory,proposal(settings("Reports",team="DataOps",goal=window)))
    event = detect("Billing")
    maintenance = detect("Checkout")
    imported = detect("Billing",when=origin)
    earlier = detect("Billing",occurred=origin)
    unrelated = detect("Billing",environment="stage")
    none = detect("External")
    closed_window = detect("Reports")
    def snapshot(path):
        return get(path+"/services")
    assert snapshot(event)["measured"]["restore"]["state"]=="pending"
    before = snapshot(event)
    assert before["entry"]["revision"]==1 and before["byDetection"]
    compose("restart","web")
    compose("up","--no-build","--no-deps","--wait","web")
    assert snapshot(event)["measured"]["response"]["state"]=="overdue"
    for path in [event,maintenance,closed_window]:
        for r,action in enumerate(["respond","confirm"],1):
            post(path,dict(requestId=uid(),revision=r,action=action,basis="Operator verified"))
    metrics = snapshot(event)["measured"]
    assert metrics["response"]["state"]=="breach" and metrics["response"]["seconds"]>1
    assert metrics["restore"]["state"]=="met" and metrics["restore"]["seconds"]>=metrics["response"]["seconds"]
    for key in ["response","restore"]:
        assert snapshot(maintenance)["measured"][key]["seconds"]==0
        assert snapshot(closed_window)["measured"][key]["seconds"]==0
        assert snapshot(closed_window)["measured"][key]["state"]=="met"
        for item in [imported,earlier,none]:
            assert snapshot(item)["measured"][key]["state"]=="unknown" and not snapshot(item).get("entry")
    assert not snapshot(earlier)["byDetection"]
    print("PASS G2 measured detection to response and recovery, breach, active pending and overdue, maintenance exclusion, unknown")

    assert [(x["service"]["number"],x["via"],x["distance"]) for x in before["impact"]]==[(2,1,1),(3,2,2)]
    assert not snapshot(unrelated)["impact"]
    assert snapshot(maintenance)["dependencies"][0]["number"]==1
    post(service,proposal(settings(version="v3",edges=[2],goal=dict(target,responseSeconds=120)),1))
    assert len(get(service)["impact"])==2
    post(directory+"/2",proposal(settings("Checkout",team="Storefront",version="v4",goal=excluded),1))
    after = snapshot(event)
    assert after["impact"]==before["impact"] and after["entry"]==before["entry"]
    assert after["measured"]==metrics and after["entry"]["settings"]["components"][0]["version"]=="v2"
    assert after["entry"]["settings"]["register"]=="https://cmdb.example.org/services/Billing-prod"
    live = get(service)
    assert live["service"]["revision"]==2 and not live["impact"] and live["history"][0]==before["entry"]
    assert live["incidents"][0]==metrics and live["history"][1]["settings"]["version"]=="v3"
    assert not snapshot(detect("Billing","v3"))["impact"]
    post(service,proposal(settings(),1),409)
    post(service,proposal(settings("Other"),2),409)
    for edges in [[1],[42]]:
        post(service,proposal(settings(edges=edges),2),409)
    post(directory,proposal(settings()),409)
    print("PASS G3 versioned inventory, cycle-safe transitive impact at detection or occurrence, other environment, CMDB pointer")

    for bad in ["http://inventory.example.org/db","https://secret@example.org/db",
                "https://inventory.example.org/db?key=test","https://localhost/db"]:
        post(service,proposal(dict(settings(),register=bad),2),400)
    post(service,proposal(dict(settings(),team="password=private-example"),2),422)
    credential = [dict(name="api_key",version="synthetic-example")]
    post(service,proposal(dict(settings(),components=credential),2),422)
    post(directory,proposal(settings("New")),403,peer)
    post(job,update("retire",5),403,peer)
    post(jobs,dict(plan,requestId=uid(),name="Other",serviceRevision=2),403,reader)
    get(directory,outsider,404)
    get(event+"/services",outsider,404)
    assert not call(owner,second+directory)["summaries"]
    call(owner,second+service,expect=404)
    call(owner,second+event+"/services",expect=404)
    public = get(service,reader)
    assert not public["operators"] and not public["manage"] and not any(x["mayReport"] for x in public["jobs"])
    assert file not in json.dumps(public) and "Synthetic run 900" not in json.dumps(public)
    assert next(x for x in public["jobs"] if x["job"]["number"]==1)["events"][-1]["restricted"]
    view = get(directory)
    assert {x["label"]["team"] for x in view["summaries"]}=={"Data","Storefront","Test","DataOps"}
    first = view["summaries"][0]
    assert first["problems"]>=2 and first["active"]>=2
    assert any(x["late"] and x["mine"] for x in first["tasks"])
    assert not get("/issues")["items"]
    assert current()==record and snapshot(event)==after
    expired = jobs+"/3"
    post(expired,update("retire",1))
    post(expired,update("succeeded",2,proof="Inactive"),409)
    assert next(x for x in get(service)["jobs"] if x["job"]["number"]==3)["state"]=="retired"
    print("PASS G4 team and assigned work, permissions, private proof, invalid links and secrets, immutable incident view")
    browser_test("service_management_ux.cjs",url=url,project=project,key=owner,reader=reader)
    assert len(get(directory)["summaries"])==6
    added = get(directory+"/6")
    assert added["service"]["settings"]["dependencies"]==[1]
    assert [x["settings"]["version"] for x in added["history"]]==["v9","v10"]


if __name__ == "__main__":
    run_fixture(exercise)
