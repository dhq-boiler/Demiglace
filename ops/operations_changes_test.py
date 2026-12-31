"""A decision alone must never record an application, rollback or operations confirmation."""
import json
import ssl
from urllib.request import Request, urlopen
from uuid import uuid4

from unfinished_test import run_fixture, browser_test
from governance_race_test import race


def uid():
    return str(uuid4())


def exercise(compose, override, url, key, call):
    owner, operator, reader, guest = (key(x) for x in ("owner","responder","reader","visitor"))
    project = call(owner,"","POST",dict(name="Change laboratory"))["id"]
    base = "/"+project
    changes = "/operations/changes"
    tls = ssl.create_default_context(cadata=compose("exec","-T","web","cat","/vault/server.pem"))

    def get(path, who=owner, status=200):
        return call(who,base+path,expect=status)

    def post(path, data, status=200, who=owner):
        return call(who,base+path,"POST",data,status)

    def assign(name, roles, who=None):
        n = get("/members")["revision"]
        call(owner,base+"/members/"+name,"PUT",dict(roles=roles,sensitive=[],revision=n),204)
        if who:
            post("/accept?revision="+str(n+1),None,204,who)

    roles = ["manage","read","write","environment","approve","pm","po"]
    assign("owner",roles)
    assign("responder",["write"],operator)
    assign("reader",["read"],reader)
    me = get(changes)["viewer"]
    assigned = get(changes,operator)["viewer"]
    def issue(title, version=None):
        return post("/issues",dict(fields=dict(title=title,targetVersion=version)))

    item = issue("Change validation threshold","r12")
    other = issue("New indexes")
    target = dict(issue=1,issueRevision=1,service="Checkout",environment="stage",version="r12",
                  owner=assigned,scheduled="2026-02-03T09:30:00+09:00",
                  reason="Prevent duplicate writes",impact="Reject more than twenty entries",
                  verification="Batch of twenty passed",notify="Operations desk",rollbackIf="Timeout twice",
                  rollbackHow="Restore r11",check="Verify saved count")
    def request(plan):
        return dict(requestId=uid(),revision=0,action="request",basis="Release candidate",plan=plan)
    def at(n=1):
        return changes+"/"+str(n)
    def command(action, rev, **fields):
        return dict(requestId=uid(),revision=rev,action=action,basis="Observed "+action,**fields)
    def step(n, action, who=owner, status=200, **fields):
        return post(at(n),command(action,get(at(n))["revision"],**fields),status,who)

    first = request(target)
    post(changes,first,403,reader)
    get(changes,guest,404)
    for invalid,code in [(dict(issue=3),404),(dict(issueRevision=2),409),(dict(owner=uid()),409),
                         (dict(impact="staff@example.org"),422),(dict(build="b"*64),409),
                         (dict(proposal=1,explanation=1),409)]:
        post(changes,request(dict(target,**invalid)),code)
    assert post(changes,first)==dict(number=1,repeated=False)
    assert post(changes,first)==dict(number=1,repeated=True)
    post(changes,dict(first,basis="Changed"),409)
    x = get(at())
    assert x["actions"]==["approve","defer","revise"] and not x["issues"]
    assert x["plan"]["scheduled"].startswith("2026-02-03T00:30")
    assert all(x["plan"][k]==v for k,v in target.items() if k!="scheduled")
    assert not get(at(),reader)["actions"] and not get(changes,reader)["operators"]
    assert get(changes+"/source/1?version=r12")["targetVersion"]=="r12"
    print("PASS G1 plan with target, operator, checks, notification and rollback, isolation and repeat protection")

    incomplete = dict(target,notify=None,check=None,rollbackIf=None,rollbackHow=None,verification=None)
    assert post(changes,request(incomplete))["number"]==2
    assert get(at(2))["issues"]==["verification","notify","rollbackIf","rollbackHow","check"]
    step(2,"approve",status=409)

    agent = get("/issues",reader)["viewer"]
    def provision(scope):
        name = "local-"+scope
        agents = "/issue-agents"
        call(owner,base+agents,"PUT",dict(revision=get(agents)["revision"],owner=agent,name=name,permissions=[scope]))
        return post("/clients",dict(minutes=10,agentName=name,name=name,scopes=[scope]),who=reader)["token"]
    def local(token, endpoint, body=None):
        req = Request(url+"/api/integration/"+endpoint,None if body is None else json.dumps(body).encode(),
                      {"Content-Type":"application/json","Authorization":"Bearer "+token})
        with urlopen(req,context=tls,timeout=8) as response:
            return json.load(response)
    roles_ai = {k:provision(k) for k in ("impact","explain")}
    kinds = ("requirements","basic","detailed")
    def approve_document(n):
        change = post("/documents",dict(latest=n-1,origin="requirements",reason="Review limits",
                      changes=[dict(kind=k,body="Save up to "+str(19+n)+" rows "+k) for k in kinds]))["change"]
        local(roles_ai["impact"],"document-impact",dict(requestId=change["id"],
              impacts=[dict(kind=k,impact="affected",evidence="Limit",recommendation="Test batch") for k in kinds]))
        for role in ("pm","po"):
            post("/documents/decisions",dict(requestId=change["id"],action="approve",role=role))
        return change["id"]

    version = approve_document(1)
    state = get("/documents/explanations?number=1")
    post("/documents/explanations",dict(number=1,version=version,latest=0,directory=state["directory"],
         controlRevision=state["controlRevision"],purpose="Reject twenty-one",importance="normal",
         source="Limit.cs r12",code="if (n > 20) return;\nsave();",test="verify(0);"))
    job = local(roles_ai["explain"],"explanation")
    local(roles_ai["explain"],"explanation",dict(requestId=job["requestId"],summary="Reject oversized batches",
          steps=[dict(line=1,text="Limit twenty"),dict(line=2,text="Save accepted entries")],
          counterexample="A retry may submit a second batch",limits="Storage latency unknown",
          question="Saved count for twenty-one?",answer="Zero",testLine=1))
    annotated = dict(target,proposal=1,explanation=1)
    step(1,"revise",plan=annotated)
    answer = get(at())["explanation"]
    assert answer["agent"]=="local-explain" and answer["source"]=="Limit.cs r12"
    assert [x["line"] for x in answer["steps"]]==[1,2] and answer["testLine"]==1
    assert "save();" not in json.dumps(answer)
    print("PASS G2 five missing checks block approval, linked explainer answer with source, steps, test and limits")

    step(1,"approve",operator,403)
    step(1,"approve")
    step(1,"apply",operator,403,observed="r12")
    step(1,"authorize",operator,403)
    step(1,"authorize")
    assert get(at())["state"]=="authorized" and "confirm" not in get(at())["actions"]
    step(1,"apply",operator,409,observed="r13")
    post(at(),command("apply",2,observed="r12"),409)
    step(1,"apply",operator,observed="r12")
    assert get(at())["state"]=="applied"
    step(1,"confirm",operator,409,observed="r11")
    step(1,"confirm",operator,observed="r12")
    assert get(at())["state"]=="confirmed" and not get(at())["actions"]
    assert [x["action"] for x in get(at())["steps"]]==["request","revise","approve","authorize","apply","confirm"]
    step(2,"revise",plan=target)
    step(2,"approve")
    new = call(owner,base+"/issues/"+item["id"],"PUT",
               dict(fields=dict(item["fields"],targetVersion="r13"),revision=1))
    assert get(at(2))["stale"] and "issueChanged" in get(at(2))["issues"]
    step(2,"authorize",status=409)
    revised = dict(target,issueRevision=new["revision"],version="r13")
    step(2,"revise",plan=revised)
    assert get(at(2))["state"]=="requested" and "authorize" not in get(at(2))["actions"]
    step(2,"approve")
    assign("owner",[s for s in roles if s!="approve"])
    assign("owner",roles)
    assert "lostApproval" in get(at(2))["issues"]
    step(2,"authorize",status=409)
    step(2,"revise",plan=revised)
    step(2,"approve")
    step(2,"authorize")
    step(2,"apply",operator,observed="r13")
    step(2,"rollback",operator,observed="r12")
    assert get(at(2))["state"]=="rolledBack"
    step(2,"confirm",operator,observed="r12")
    assert get(at(2))["state"]=="rollbackConfirmed"
    assert post(changes,request(revised))["number"]==3
    step(3,"defer")
    assert get(at(3))["state"]=="deferred" and not get(at(3))["actions"]
    assert get("/issues/"+item["id"])["item"]==new
    print("PASS G3 approval, go decision, application, operations check, stale source and revoked approval, defer and rollback")

    notice = dict(requestId=uid(), service="Checkout", environment="stage", severity="major",
                  detected="2026-02-03T09:40:00+09:00", scope="Queue", impact="Retry",
                  owner=assigned, basis="Retry failed", version="r13")
    post("/operations/incidents", notice)
    assert get(at(2))["incidents"][0]["number"]==1 and get(at(3))["incidents"]
    assert not get(at(1))["incidents"]
    assert post(changes,request(dict(revised,issue=2,issueRevision=1,version="v3")))["number"]==4
    step(4,"approve")
    step(4,"authorize")
    step(4,"fail",operator,observed="v2")
    step(4,"confirm",operator,observed="v2")
    assert get(at(4))["state"]=="failureConfirmed"
    before = get(at(2))
    compose("restart","web")
    compose("up","--no-build","--no-deps","--wait","web")
    assert get(at(2))==before
    browser_test("operations_changes_ux.cjs",url=url,project=project,key=owner,reader=reader)

    approve_document(2)
    assert "lostExplanation" in get(at())["issues"] and get(at()).get("explanation") is None
    assert get(at())["plan"]["proposal"]==1 and get(at())["state"]=="confirmed"
    published = []
    def observed(*args,**kwargs):
        result=call(*args,**kwargs)
        if len(args)>1 and args[1].endswith("/trace/releases") and isinstance(result,dict) and "id" in result:
            published.append((args[1].split("/trace/")[0],result))
        return result
    race(observed,key,owner,url.rsplit(":",1)[-1],tls,compose)
    parent,release = published[0]
    src = call(owner,parent+"/issues/"+release["issue"])["item"]
    tools = parent+changes
    inputs = tools+"/source/"+str(src["number"])+"?version=v1.0"
    report = call(owner,inputs)
    assert report["release"]=="v1.0" and report["runs"][0]["outcome"]=="fail"
    old = report["runs"][0]["id"]
    plan = dict(target,owner=me,issue=src["number"],issueRevision=src["revision"],version="v1.0",build=old)
    assert call(owner,tools,"POST",request(plan))["number"]==1
    assert "failed" in call(owner,tools+"/1")["issues"]
    call(owner,tools+"/1","POST",command("approve",1),409)
    ci = dict(issue=release["issue"],artifact=release["artifact"],run="latest",commit="a"*40,
              outcome="pass",passed=5,failed=0,logDigest="f"*64)
    run = call(owner,parent+"/trace/ci","POST",ci)
    call(owner,tools+"/1","POST",command("revise",2,plan=dict(plan,build=run["id"])),409)
    call(owner,tools+"/1","POST",command("revise",1,plan=dict(plan,build=run["id"])))
    data = call(owner,tools+"/1")
    assert data["ledger"]["artifact"]==release["artifact"] and data["ci"]["passed"]==5
    assert not data["issues"] and data["state"]=="requested"
    assert get(changes)["items"] and not get(at()).get("ledger")
    print("PASS G4 actual release, failing and passing CI, linked incidents, independent failures and restart")


if __name__ == "__main__":
    run_fixture(exercise)
