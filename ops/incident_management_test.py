"""Operations staff can share recovery history without publishing restricted evidence."""
import json
import ssl
from uuid import uuid4

from governance_race_test import race
from unfinished_test import run_fixture, browser_test


def uid():
    return str(uuid4())


def exercise(compose, override, url, key, call):
    owner, worker, reader, stranger = (key(x) for x in ("owner", "responder", "observer", "outside"))
    project = call(owner, "", "POST", dict(name="Operations laboratory"))["id"]
    base = "/" + project
    path = "/operations/incidents"

    def api(route="", data=None, status=200, who=owner):
        return call(who, base + path + route, "POST" if data else "GET", data, status)

    for handle, token, roles in (("responder", worker, ["write"]), ("observer", reader, ["read"])):
        rev = call(owner, base+"/members")["revision"]
        call(owner, base+"/members/"+handle, "PUT", dict(roles=roles, sensitive=[], revision=rev), 204)
        call(token, base+"/accept?revision="+str(rev+1), "POST", expect=204)

    call(owner, base+"/members/owner", "PUT",
         dict(roles=["read","write","manage"], sensitive=["log"], revision=call(owner,base+"/members")["revision"]), 204)
    me = api()["viewer"]
    responder = api(who=worker)["viewer"]
    assert len(api()["operators"]) == 2 and api(who=reader)["operators"] == []
    notice = dict(requestId=uid(), service="Checkout", environment="production", severity="major",
                  detected="2026-02-03T09:10:00+09:00", scope="Checkout forms", impact="Unable to save",
                  owner=responder, basis="3 failed checks", version="v1.0")
    for invalid in (dict(detected="2099-01-01T00:00:00Z"), dict(occurred="2026-02-03T01:30:00Z"),
                    dict(severity="ok"), dict(impact="   "), dict(requestId="00000000-0000-0000-0000-000000000000")):
        api("", dict(notice, **invalid), 400)
    api("", dict(notice, owner=api(who=reader)["viewer"]), 409)
    api("", dict(notice, scope="case@example.org"), 422)
    api("", notice, 403, reader)
    opened = api("", notice)
    item = opened["item"]
    assert item["number"] == 1 and item["revision"] == 1 and item["state"] == "reported"
    assert item.get("occurred") is None and item["detected"].startswith("2026-02-03T00:10")
    assert all(item[k] == notice[k] for k in ("owner","service","environment","severity","scope","impact","version"))
    assert opened.get("published") is None and opened == api("", notice)
    api("", dict(notice, service="Other"), 409)
    assert api("/1", who=reader)["actions"] == []
    print("PASS G1 manual record, known or unknown start, time zones, impact, eligibility and duplicate detection")

    def change(action, revision, **fields):
        return dict(requestId=uid(), action=action, revision=revision, basis="checked "+action, **fields)

    api("/1", change("settle", 1), 409)
    api("/1", change("respond", 1), 403, reader)
    initial = change("respond", 1)
    active = api("/1", initial, who=worker)
    assert active["item"]["state"] == "active" and api("/1", initial, who=worker) == active
    api("/1", dict(initial, basis="other"), 409, worker)
    api("/1", change("confirm", 1), 409)
    file = call(owner, base+"/attachments","POST",dict(kind="log",data="Y2FzZQ=="))["id"]
    api("/1", change("mitigate", 2, evidence=file), 404, worker)
    assert api("/1", change("mitigate", 2, evidence=file))["item"]["state"] == "mitigated"
    assert api("/1")["steps"][-1]["file"] == file
    assert file not in json.dumps(api("/1", who=reader)) and file not in json.dumps(api("/1", who=worker))
    assert api("/1", change("assign", 3, owner=me), who=worker)["item"]["owner"] == me
    api("/1", change("confirm", 4), 403, worker)
    assert api("/1", change("confirm", 4))["item"]["state"] == "restored"
    assert api("/1", change("relapse", 5))["item"]["state"] == "active"
    saved = api("/1", change("confirm", 6))
    steps = saved["steps"]
    assert [x["action"] for x in steps] == ["detect","respond","mitigate","assign","confirm","relapse","confirm"]
    assert [x["revision"] for x in steps] == list(range(1,8))
    assert all(x["author"] and x["basis"] for x in steps) and steps[1]["author"] == "responder"
    assert [x["at"] for x in steps] == sorted(x["at"] for x in steps)
    print("PASS G2 detection, response, mitigation, handover, recovery, recurrence, evidence and stale update refused")

    assert api()["items"][0]["followUp"] and saved["item"]["followUp"]
    assert not api("/1", change("settle", 7))["item"]["followUp"]
    assert api("/1", change("relapse", 8))["item"]["followUp"]
    api("/1", change("confirm", 9))
    second = api("", dict(notice, service="Catalog", owner=me, requestId=uid(), severity="critical",
                         occurred="2026-02-02T23:50:00Z"))
    assert second["item"]["occurred"].startswith("2026-02-02T23:50")
    assert [(x["number"],x["state"],x["followUp"]) for x in api()["items"]] == [(2,"reported",True),(1,"restored",True)]
    api(status=404, who=stranger)
    api("/1", status=404, who=stranger)
    other = "/" + call(owner, "", "POST", dict(name="Isolated area"))["id"]
    call(owner, other+path+"/1", expect=404)
    call(owner, other+path, "POST", dict(notice, owner=me, evidence=file), 404)
    assert call(owner, other+path)["items"] == []
    before = api("/1")
    compose("restart","web")
    compose("up","--no-build","--no-deps","--wait","web")
    assert before == api("/1")
    print("PASS G3 recovery keeps work open, explicit finish and recurrence, project and file access, restart history")

    live = []
    def observed(*args, **kwargs):
        result = call(*args, **kwargs)
        if len(args)>1 and args[1].endswith("/trace/releases") and isinstance(result,dict) and "id" in result:
            live.append((args[1].split("/trace/")[0],result))
        return result

    tls = ssl.create_default_context(cadata=compose("exec","-T","web","cat","/vault/server.pem"))
    race(observed, key, owner, url.rsplit(":", 1)[-1], tls, compose)
    assert live
    publisher, release = live[0]
    assert release["tag"] == "v1.0"
    ticket = publisher+"/issues/"+release["issue"]
    prior = call(owner, ticket)["item"]
    linked = call(owner, publisher+path,"POST",dict(notice, requestId=uid(), owner=me))
    assert linked["item"]["release"] == release["id"] and linked["published"]["issue"] == prior["number"]
    for ix, action in enumerate(["respond","confirm"],1):
        call(owner,publisher+path+"/1","POST",change(action,ix))
    assert prior == call(owner,ticket)["item"]
    graph = call(owner,publisher+"/trace/release/"+release["id"]+"?direction=out&depth=1")
    assert any(x["type"]=="incident" and x["id"]==linked["item"]["id"] for x in graph["nodes"])
    assert api("/1")["item"].get("release") is None
    print("PASS G4 real release and incident edge, identical version in a different project isolated, task unchanged")
    browser_test("incident_management_ux.cjs",url=url,key=owner,reader=reader,project=project)


if __name__ == "__main__":
    run_fixture(exercise)
