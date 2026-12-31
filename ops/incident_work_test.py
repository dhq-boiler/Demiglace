"""One investigation can cover several incidents without clearing a fix or publishing a log."""
import json
from hashlib import sha256
from secrets import token_hex
from uuid import uuid4
from unfinished_test import browser_test, run_fixture


def uid():
    return str(uuid4())


def exercise(compose, override, url, key, call):
    owner, reader, stranger = (key(n) for n in ("owner", "observer", "outsider"))
    project = call(owner, "", "POST", dict(name="Work bench"))["id"]
    base = "/" + project

    def get(path, token=owner, status=200):
        return call(token, base+path, expect=status)

    def post(path, data, status=200, token=owner):
        return call(token, base+path, "POST", data, status)

    call(owner, base+"/members/owner", "PUT", dict(roles=["manage","po","write","approve","read"],
         sensitive=["log"], revision=get("/members")["revision"]), 204)
    rev = get("/members")["revision"]
    call(owner, base+"/members/observer", "PUT", dict(roles=["read"], sensitive=[], revision=rev), 204)
    call(reader, base+"/accept?revision="+str(rev+1), "POST", expect=204)
    me = get("/issues")["viewer"]
    path = "/operations/incidents"
    a, b = path+"/1", path+"/2"
    evidence = post("/attachments",dict(kind="log",data="Y2FzZQ=="))["id"]
    for name in ("Basket", "Billing"):
        post(path, dict(requestId=uid(), service=name, environment="staging", severity="critical",
             detected="2026-02-02T08:00:00Z", owner=me, scope="Redacted checkout", impact="Retry",
             basis="Server reset", version="v2.2", evidence=evidence))
    def change(which, action, status=200):
        return post(which, dict(revision=get(which)["item"]["revision"], requestId=uid(),
                                action=action, basis="Observation "+action), status)

    def build(which, action, role="correct", **fields):
        return dict(requestId=uid(), revision=get(which)["item"]["revision"], role=role,
                    action=action, reason="Separate recovery and repair", **fields)

    work = a+"/work"
    second = b+"/work"
    change(a, "respond")
    create = build(a, "create", "investigate", title="Diagnose timeouts", conditions="Parallel saves",
                   audience="project", targetVersion="v2.3")
    post(work, dict(create, audience=None), 400)
    post(work, dict(create, audience="public"), 403)
    post(work, dict(create, reason="sample@example.org"), 422)
    assert post(work, create) == dict(number=1, repeated=False)
    assert post(work, create) == dict(number=1, repeated=True)
    post(work, dict(create, title="Different"), 409)
    case = get(work+"?lookup=1")
    assert case == get(work)["items"][0]["work"]
    case_id = case["id"]
    assert case["title"]=="Diagnose timeouts" and case["targetVersion"]=="v2.3"
    lookup = "/operations/issues/"+case_id
    common = build(b, "link", "investigate", issue=case_id, issueRevision=1, conditions="Parallel saves elsewhere")
    post(second, common)
    post(second, dict(common, requestId=uid()), 409)
    post(second, dict(common, requestId=uid(), revision=2), 409)
    fix = post("/issues",dict(fields=dict(title="Retry writes", body="- [ ] Retry once after reconnect", assignee=me, targetVersion="v2.4",
                                         remainingHours=3, estimateHours=5)))
    link = build(a,"link", issue=fix["id"],issueRevision=fix["revision"],conditions="Reconnect")
    post(work, dict(link,issueRevision=2),409)
    post(work, link)
    post(work, build(a,"create",title="Serial queue",audience="project",targetVersion="v2.5"))
    assert [x["role"] for x in get(work)["items"]] == ["investigate","correct","correct"]
    assert [x["number"] for x in get(lookup)["items"]] == [1,2]
    print("PASS G1 creation and linking, shared cause, two fixes, idempotency, stale and duplicate links")

    detail = "/issues/"+fix["id"]
    rev_flow = get("/issue-flow")["revision"]
    def move(item, *actions):
        for action in actions:
            item = post("/issues/"+item["id"]+"/transition", dict(action=action,revision=item["revision"],
                        reason="Verified in staging", flowRevision=rev_flow))
        return item

    assert "hasIncidents" not in get(detail)
    assert get(detail+"?withMinutes=true")["hasIncidents"] and evidence not in json.dumps(get(detail))
    backwards = get(lookup)
    assert [(x["version"],x["conditions"]) for x in backwards["items"]] == [
        ("v2.2","Parallel saves"),("v2.2","Parallel saves elsewhere")]
    assert get(a)["steps"][0]["file"]==evidence and evidence not in json.dumps(get(a,reader))
    assert get(a,reader)["steps"][1]["basis"]=="Observation respond"
    point = get(work)["items"][1]["work"]
    assert point["remainingHours"]==3 and point["estimateHours"]==5 and point["assignee"] and point["targetVersion"]=="v2.4"
    trial = move(fix, "start", "review")
    token = "dj1."+token_hex(32)
    binding = dict(project=project, actor=uid(), digest=sha256(token.encode()).hexdigest())
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(
        DG_PUBLIC_DOGFOODING_PROJECT=project, DG_JUDGE_PROJECTS=json.dumps([binding])))))),encoding="utf8")
    compose("up","--no-build","--no-deps","--wait","web")
    state = get("/guest")
    rows = [dict(id=x["id"],revision=x["revision"],listed=x["id"]==fix["id"],body=False,history=False,
                 comments=[],ai=x["id"]==fix["id"]) for x in state["items"]]
    preview = post("/guest/preview",dict(revision=state["revision"],publishers=[me],items=rows))
    post("/guest/publish",dict(revision=state["revision"],preview=preview["id"]))
    assert "Retry writes" in preview["html"] and "Parallel saves" not in preview["html"] and "Server reset" not in preview["html"]
    post(detail+"/rechecks",dict(action="request",revision=trial["revision"],sequence=0,entries=0))
    assert get(work)["items"][1]["work"]["review"]=="pending"
    job = post("/review-runner",dict(action="claim"),token=token)
    assert job["issue"]==fix["id"] and "Server reset" not in json.dumps(job)
    post("/review-runner",dict(action="answer",issue=fix["id"],requestId=job["requestId"],artifact="a"*64,
         outcome="pass",report="Synthetic service check",findings=[dict(key=x["key"],status="pass",
         evidence="Synthetic retry check") for x in job["criteria"]]),token=token)
    point = get(work)["items"][1]["work"]
    assert (point["review"],point["outcome"],point["verifiedRevision"]) == ("answered","pass",3)
    print("PASS G2 version, conditions, authorized log, progress and verified revision visible without public or runner leakage")
    change(a,"mitigate")
    assert not get(work)["items"][1]["work"]["end"]
    done = move(trial,"complete")
    assert get(work)["items"][1]["work"]["end"] and get(a)["item"]["state"]=="mitigated"
    assert get(work)["items"][1]["work"]["review"]=="outdated"
    change(a,"confirm")
    assert get(a)["item"]["followUp"] and "settle" not in get(a)["actions"]
    change(a,"settle",409)
    others = [x["work"] for x in get(work)["items"] if not x["work"]["end"]]
    for pending in others:
        move(pending,"start","review","complete")
    assert not change(a,"settle")["item"]["followUp"]
    reopened = move(done,"reopen")
    assert get(a)["item"]["followUp"] and get(path)["items"][-1]["followUp"]
    assert get(a)["item"]["state"]=="restored" and "settle" not in get(a)["actions"]
    print("PASS G3 confirmed recovery, pending work and remedy progress independent, issue reopen restores follow-up")
    drop = build(a,"remove",issue=fix["id"],issueRevision=reopened["revision"])
    post(work,drop,403,reader)
    get(lookup,stranger,404)
    get(work,stranger,404)
    assert get(work,reader)["canEdit"] is False
    unrelated = "/"+call(owner, "", "POST",dict(name="Other team"))["id"]
    foreign = call(owner,unrelated+"/issues","POST",dict(fields=dict(title="Separate issue")))
    post(work,dict(drop,issue=foreign["id"]),404)
    call(owner,unrelated+lookup,expect=404)
    post(work,drop)
    reverse = "/operations/issues/"+fix["id"]
    assert get(reverse)["items"]==[] and [x["action"] for x in get(reverse)["history"]]==["link","remove"]
    post(work,build(a,"link",issue=fix["id"],issueRevision=reopened["revision"],conditions="Offline submit"))
    graph = get("/trace/issue/"+fix["id"]+"?direction=in&depth=1")
    assert sum(x["type"]=="incident" for x in graph["nodes"])==1
    accepted = build(b,"create",title="Public correction",audience="public",guestRevision=get("/guest")["revision"],
                     conditions="Internal symptom")
    post(second,dict(accepted,guestRevision=0),409)
    post(second,accepted)
    previous = get(reverse)
    assert [x["action"] for x in previous["history"]]==["link","remove","link"]
    assert all(x["reason"]=="Separate recovery and repair" and x["author"] and x["at"] for x in previous["history"])
    compose("restart","web")
    compose("up","--no-build","--no-deps","--wait","web")
    assert previous==get(reverse)
    print("PASS G4 link removal and reconnection persisted, separate project and role guards, guest preview revision checked")
    browser_test("incident_work_ux.cjs",url=url,key=owner,reader=reader,project=project)


if __name__ == "__main__":
    run_fixture(exercise)
